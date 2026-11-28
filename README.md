# IoT Food Scanner - everything used in this project

A laptop camera scans a food, an AI names it, and the result travels over WiFi (Firebase) to an ESP32.
The ESP32 shows it on a 16x4 LCD, lights a green or red LED and sounds a buzzer.
A web dashboard shows the same scan live with calories and nutrition.

## 1. Hardware
| Item | Notes |
|---|---|
| ESP32 DevKit (30-pin) | Everything is wired to the LEFT side pins |
| 16x4 (LCD1604) I2C display | I2C address 0x27 (try 0x3F if blank) |
| Green LED + 220 ohm resistor | Healthy |
| Red LED + 220 ohm resistor | Unhealthy |
| Active buzzer | 1 beep = healthy, 3 beeps = unhealthy |
| Breadboard, jumper wires, USB cable | Single GND pin on the left side, so use the breadboard ground rail |
| Laptop with webcam | Runs the AI |

## 2. Wiring (ESP32 left side)
| Part | ESP32 pin |
|---|---|
| LCD SDA | GPIO 25 |
| LCD SCL | GPIO 26 |
| LCD VCC | VIN (5V) |
| Green LED (+ resistor) | GPIO 27 |
| Red LED (+ resistor) | GPIO 33 |
| Buzzer (+) | GPIO 32 |
| All GND | GND via breadboard ground rail |

## 3. Software and libraries
ESP32 (Arduino IDE)
- Board package: "esp32 by Espressif"
- Libraries to install: LiquidCrystal I2C (Frank de Brabander), ArduinoJson v7+ (Benoit Blanchon)
- Built in: WiFi, WiFiClientSecure, HTTPClient, Wire

Laptop (Python 3.10 - 3.12)
- opencv-python, requests, torch, transformers, pillow  (`pip install -r requirements.txt`)
- AI model: openai/clip-vit-base-patch16 (downloaded automatically on first run, about 600 MB)

Web dashboard
- Firebase JS SDK 10.12.2 (loaded from Google's CDN, nothing to install)

## 4. Online services
| Service | Used for |
|---|---|
| Firebase Realtime Database (project foodscanner-13eb5) | Carries scans from laptop to ESP32 and dashboard (path /scan) |
| USDA FoodData Central API | Calories and nutrition on the dashboard (free key recommended) |

## 5. Files
| File | Runs on | Purpose |
|---|---|---|
| food_scanner.py | Laptop | Camera + AI + sends result to Firebase |
| food_details.csv | Laptop | 927 foods: healthy/unhealthy, origin, ingredients, contents |
| esp32_food_scanner.ino | ESP32 | Reads Firebase, drives LCD, LEDs, buzzer |
| food_dashboard.html | Browser | Live name -> calories -> nutrition page |
| requirements.txt | Laptop | Python packages |

## 6. How the data flows
camera -> food_scanner.py (CLIP picks the closest food from the CSV) -> Firebase /scan
-> ESP32 (LCD + LEDs + buzzer) and food_dashboard.html (calories + nutrition)

## 7. Run order
1. Firebase: create Realtime Database and set the rules (below).
2. ESP32: edit WIFI_SSID, WIFI_PASS in the .ino, upload it.
3. Laptop: `pip install -r requirements.txt`, then `python food_scanner.py` (keep food_details.csv beside it).
4. Hold one food in the green box, press SPACE.
5. Open food_dashboard.html in Chrome or Edge.

## 8. Firebase rules (testing only)
{ "rules": { "scan": { ".read": true, ".write": true }, "display": { ".read": true, ".write": true } } }
These rules are open to anyone with the URL. Add Firebase Authentication before sharing the project.

## 9. Tried and dropped
Food-101 model (no fruits/vegetables), Gemini API (busy/overloaded), Claude API (needs paid credit),
USB serial link (replaced by WiFi).
