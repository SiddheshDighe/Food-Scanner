# Laptop side - runs the AI ON YOUR LAPTOP (no Gemini, no API key, no quota, no "busy" errors)
# webcam -> CLIP model -> closest of the 927 foods in food_details.csv -> Firebase -> ESP32
# Healthy/unhealthy, origin, ingredients and contents all come from the CSV.
# Needs: pip install opencv-python requests torch transformers pillow
# Controls: SPACE = scan, Q = quit
import csv
import os
import time
import cv2
import requests
import torch
from PIL import Image
from transformers import CLIPModel, CLIPProcessor

# ---------------- EDIT THESE ----------------
DB_URL = "https://foodscanner-13eb5-default-rtdb.asia-southeast1.firebasedatabase.app".rstrip("/")
MODEL_NAME = "openai/clip-vit-base-patch16"   # ~600 MB, fast. More accurate: "openai/clip-vit-large-patch14" (~1.7 GB)
CSV_FILE = "food_details.csv"                  # keep it in the same folder as this script
BOX_FRACTION = 0.7                            # size of the green scan box
MIN_TOP_PROB = 0.03                           # below this the scan says "not sure"
# --------------------------------------------

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = ["a photo of {}.", "a close-up photo of {}, food."]
NON_FOOD = ["an empty table with no food", "a person's face", "a hand with nothing in it",
            "a blank wall"]


# ---------- load the food database from the CSV ----------
def load_foods():
    path = CSV_FILE if os.path.isabs(CSV_FILE) else os.path.join(HERE, CSV_FILE)
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {r["food"].strip(): r for r in csv.DictReader(f)}


FOODS = load_foods()
NAMES = list(FOODS)
CATS = [FOODS[n]["category"].strip().lower() for n in NAMES]
LABELS = NAMES + NON_FOOD
N_FOOD = len(NAMES)
print(f"Loaded {N_FOOD} foods from {CSV_FILE} "
      f"({CATS.count('healthy')} healthy, {CATS.count('unhealthy')} unhealthy)")


def short(label):
    """'raisins (dried grapes)' -> 'Raisins'"""
    return label.split(" (")[0].strip().title()


def ascii_only(text):
    return text.encode("ascii", "ignore").decode()


# ---------- load the AI model ----------
device = "cuda" if torch.cuda.is_available() else "cpu"
print(f"Loading {MODEL_NAME} on {device} (first run downloads the model, needs internet once)...")
model = CLIPModel.from_pretrained(MODEL_NAME).to(device).eval()
processor = CLIPProcessor.from_pretrained(MODEL_NAME)
LOGIT_SCALE = model.logit_scale.exp().item()

# CLIP's forward pass needs some text; this tiny dummy text is used when embedding images.
_dummy = processor(text=["a photo"], return_tensors="pt", padding=True)
DUMMY_IDS = _dummy["input_ids"].to(device)
DUMMY_MASK = _dummy["attention_mask"].to(device)
DUMMY_PIXELS = processor(images=Image.new("RGB", (224, 224)),
                         return_tensors="pt")["pixel_values"].to(device)


@torch.no_grad()
def embed_texts(prompts, batch=64):
    outs = []
    for i in range(0, len(prompts), batch):
        t = processor(text=prompts[i:i + batch], return_tensors="pt", padding=True)
        o = model(input_ids=t["input_ids"].to(device),
                  attention_mask=t["attention_mask"].to(device),
                  pixel_values=DUMMY_PIXELS)
        outs.append(o.text_embeds)
        print(f"  preparing food labels... {min(i + batch, len(prompts))}/{len(prompts)}", end="\r")
    print()
    return torch.cat(outs)


def build_text_embeddings():
    """Embeds every food name once and caches it, so later start-ups are instant."""
    cache = os.path.join(HERE, "food_text_embeddings.pt")
    key = {"model": MODEL_NAME, "labels": LABELS, "templates": TEMPLATES}
    if os.path.exists(cache):
        try:
            data = torch.load(cache, map_location=device)
            if data.get("key") == key:
                print("Loaded cached food label embeddings.")
                return data["emb"].to(device)
        except Exception:
            pass
    print("Preparing food labels (one time only, about 1-3 minutes on a CPU)...")
    prompts = [t.format(label) for label in LABELS for t in TEMPLATES]
    emb = embed_texts(prompts).view(len(LABELS), len(TEMPLATES), -1).mean(dim=1)
    emb = emb / emb.norm(dim=-1, keepdim=True)
    try:
        torch.save({"key": key, "emb": emb.cpu()}, cache)
    except Exception as e:
        print("Could not save cache (not a problem):", e)
    return emb


TEXT_EMB = build_text_embeddings()


@torch.no_grad()
def classify(pil_img):
    """Probability for every label (original + mirrored view averaged)."""
    views = [pil_img, pil_img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)]
    px = processor(images=views, return_tensors="pt")["pixel_values"].to(device)
    o = model(input_ids=DUMMY_IDS, attention_mask=DUMMY_MASK, pixel_values=px)
    img = o.image_embeds.mean(dim=0, keepdim=True)
    img = img / img.norm(dim=-1, keepdim=True)
    probs = (LOGIT_SCALE * img @ TEXT_EMB.T).softmax(dim=-1)[0]
    return probs.cpu().tolist()


def make_record(probs):
    """Turn the AI result into the record sent to the ESP32. Returns (record or None, message)."""
    ranked = sorted(range(len(LABELS)), key=lambda i: probs[i], reverse=True)
    print("Top guesses:", ", ".join(
        f"{short(LABELS[i])} {probs[i] * 100:.0f}%" for i in ranked[:3]))
    top = ranked[0]
    if top >= N_FOOD:
        return None, "No food detected"
    if probs[top] < MIN_TOP_PROB:
        return None, "Not sure - move closer"

    row = FOODS[NAMES[top]]
    cat = CATS[top]
    food_mass = sum(probs[:N_FOOD])
    cat_mass = sum(probs[i] for i in range(N_FOOD) if CATS[i] == cat)
    conf = int(round(100 * cat_mass / food_mass))
    return {
        "status": "H" if cat == "healthy" else "U",
        "name": short(NAMES[top]),
        "conf": conf,
        "origin": ascii_only(row["origin"]),
        "ingr": ascii_only(row["ingredients"]),
        "contents": ascii_only(row["contents"]),
    }, ""


# ---------- main loop ----------
cam = cv2.VideoCapture(0)
print("Ready. Hold food inside the green box. SPACE = scan, Q = quit")
overlay = ""

while True:
    ok, frame = cam.read()
    if not ok:
        break
    h, w = frame.shape[:2]
    side = int(min(h, w) * BOX_FRACTION)
    x1, y1 = (w - side) // 2, (h - side) // 2
    x2, y2 = x1 + side, y1 + side

    display = frame.copy()
    cv2.rectangle(display, (x1, y1), (x2, y2), (0, 255, 0), 2)
    cv2.putText(display, "SPACE: scan  Q: quit", (10, 25),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
    if overlay:
        cv2.putText(display, overlay, (10, h - 15),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 0), 2)
    cv2.imshow("Food Scanner", display)
    key = cv2.waitKey(1) & 0xFF

    if key == ord(" "):
        crop = frame[y1:y2, x1:x2]
        img = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
        try:
            record, message = make_record(classify(img))
        except Exception as e:
            overlay = "AI error - see terminal"
            print("AI error:", repr(e))
            continue

        if record is None:
            overlay = message
            print(message)
            continue

        record["ts"] = str(time.time())
        verdict = "HEALTHY" if record["status"] == "H" else "UNHEALTHY"
        overlay = f"{record['name']}: {verdict} ({record['conf']}%)"
        print(f"{record['name']} -> {verdict} | origin: {record['origin']} | "
              f"ingredients: {record['ingr']} | contents: {record['contents']}")
        try:
            r = requests.put(f"{DB_URL}/scan.json", json=record, timeout=10)
            print("Sent to Firebase" if r.ok else f"Firebase error {r.status_code}: {r.text}")
        except requests.RequestException as e:
            print("Network error:", e)
    elif key == ord("q"):
        break

cam.release()
cv2.destroyAllWindows()
