// ESP32 Food Scanner over WiFi (Firebase Realtime Database, REST polling)
// LCD 16x4:  row0 = food name, row1 = HEALTHY/UNHEALTHY + confidence,
//            rows 2-3 = origin / contents / ingredients, paged every few seconds.
// Libraries: "LiquidCrystal I2C" (Frank de Brabander), "ArduinoJson" (Benoit Blanchon, v7+)
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// ---------- EDIT THESE ----------
const char* WIFI_SSID = "YOUR_WIFI_NAME";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const char* DB_URL    = "https://foodscanner-13eb5-default-rtdb.asia-southeast1.firebasedatabase.app";
// --------------------------------

LiquidCrystal_I2C lcd(0x27, 16, 4);   // try 0x3F if blank
const int GREEN_LED = 27;
const int RED_LED   = 33;
const int BUZZER    = 32;             // active buzzer

const unsigned long POLL_MS = 1500;   // how often to check Firebase
const unsigned long PAGE_MS = 2800;   // how long each 2-line detail page stays
const int MAX_LINES = 40;

String lastTs = "";
unsigned long lastPoll = 0, lastPage = 0;
String detailLines[MAX_LINES];
int nLines = 0, page = 0;

void beep(int times, int ms) {
  for (int i = 0; i < times; i++) {
    digitalWrite(BUZZER, HIGH); delay(ms);
    digitalWrite(BUZZER, LOW);  delay(ms);
  }
}

void printRow(int row, String s) {    // pads to 16 chars so old text is erased
  s = s.substring(0, 16);
  while (s.length() < 16) s += ' ';
  lcd.setCursor(0, row);
  lcd.print(s);
}

void showText(String a, String b, String c, String d) {
  printRow(0, a); printRow(1, b); printRow(2, c); printRow(3, d);
}

// Word-wrap text into 16-character lines stored in detailLines[]
void wrapText(const String& text) {
  nLines = 0;
  String cur = "", word = "";
  for (unsigned int i = 0; i <= text.length(); i++) {
    char c = (i < text.length()) ? text[i] : ' ';
    if (c != ' ') { word += c; continue; }
    while (word.length() > 16) {                      // hard-split very long words
      if (cur.length()) { if (nLines < MAX_LINES) detailLines[nLines++] = cur; cur = ""; }
      if (nLines < MAX_LINES) detailLines[nLines++] = word.substring(0, 16);
      word = word.substring(16);
    }
    if (word.length() == 0) continue;
    if (cur.length() == 0) cur = word;
    else if (cur.length() + 1 + word.length() <= 16) cur += " " + word;
    else { if (nLines < MAX_LINES) detailLines[nLines++] = cur; cur = word; }
    word = "";
  }
  if (cur.length() && nLines < MAX_LINES) detailLines[nLines++] = cur;
}

void showPage() {
  int i = page * 2;
  printRow(2, i     < nLines ? detailLines[i]     : "");
  printRow(3, i + 1 < nLines ? detailLines[i + 1] : "");
}

void showResult(bool healthy, String name, int conf,
                String origin, String ingr, String contents) {
  printRow(0, name);
  printRow(1, String(healthy ? "HEALTHY " : "UNHEALTHY ") + conf + "%");
  digitalWrite(GREEN_LED, healthy ? HIGH : LOW);
  digitalWrite(RED_LED,   healthy ? LOW  : HIGH);

  String details = "Origin: " + origin;
  if (contents.length()) details += ". Has: " + contents;
  if (ingr.length())     details += ". Made of: " + ingr;
  wrapText(details);
  page = 0;
  showPage();
  lastPage = millis();
  if (healthy) beep(1, 150); else beep(3, 150);
}

void connectWiFi() {
  showText("FOOD SCANNER", "Connecting WiFi", "", "");
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) delay(500);
  showText("FOOD SCANNER", "WiFi connected", WiFi.localIP().toString(), "Waiting scan...");
}

void pollDatabase() {
  WiFiClientSecure client;
  client.setInsecure();               // fine for a prototype
  HTTPClient http;
  String url = String(DB_URL) + "/scan.json";
  if (!http.begin(client, url)) return;
  int code = http.GET();
  if (code == 200) {
    String body = http.getString();
    JsonDocument doc;
    if (!deserializeJson(doc, body) && !doc.isNull()) {
      String ts = doc["ts"] | "";
      if (ts.length() && ts != lastTs) {
        lastTs = ts;
        String status   = doc["status"]   | "U";
        String name     = doc["name"]     | "Unknown";
        int conf        = doc["conf"]     | 0;
        String origin   = doc["origin"]   | "";
        String ingr     = doc["ingr"]     | "";
        String contents = doc["contents"] | "";
        showResult(status == "H", name, conf, origin, ingr, contents);
      }
    }
  }
  http.end();
}

void setup() {
  Serial.begin(115200);
  pinMode(GREEN_LED, OUTPUT);
  pinMode(RED_LED, OUTPUT);
  pinMode(BUZZER, OUTPUT);
  Wire.begin(25, 26);                 // SDA=25, SCL=26 (left side)
  lcd.init();
  lcd.backlight();
  connectWiFi();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWiFi();

  if (millis() - lastPoll > POLL_MS) {
    lastPoll = millis();
    pollDatabase();
  }
  int pages = (nLines + 1) / 2;       // rotate detail pages on rows 2-3
  if (pages > 1 && millis() - lastPage > PAGE_MS) {
    lastPage = millis();
    page = (page + 1) % pages;
    showPage();
  }
}
