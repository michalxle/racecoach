// Kierownica – firmware ESP32-S3 (płytka w formacie Arduino Nano ESP32).
// Opis, ustawienia Arduino IDE i mapa pinów: README.md

#include <BleGamepad.h>

#if !CONFIG_IDF_TARGET_ESP32S3
#error "Board: ESP32S3 Dev Module"
#endif
#if defined(BOARD_HAS_PIN_REMAP)
// Płytka "Arduino Nano ESP32" z numeracją "By Arduino pin" zamienia numery pinów na D0..D13.
// Kod używa numerów GPIO, więc wybierz "ESP32S3 Dev Module" albo numerację "By GPIO number".
#error "Pin numbering: By GPIO number (legacy)"
#endif

// --- Urządzenie --------------------------------------------------------------

const char *DEVICE_NAME = "Wheel";
const char *MANUFACTURER = "put-wiit-simulator";

// --- Piny (GPIO ESP32-S3; w nawiasie opis na płytce Nano) --------------------
// Kolejność = numer przycisku HID: 1–6 lewa kolumna od góry, 7–12 prawa kolumna od góry,
// 13 lewa łopatka, 14 prawa łopatka. Tak samo numeruje sloty DD Control (wheel-control).

const int BUTTON_COUNT = 14;
const uint8_t BUTTON_PINS[BUTTON_COUNT] = {
  1, 2, 3, 4, 11, 12,  // A0..A5 – lewa kolumna, od góry
  5, 6, 7, 8, 9, 10,   // D2..D7 – prawa kolumna, od góry
  14,                  // A7 – lewa łopatka
  13,                  // A6 – prawa łopatka
};

const uint8_t LED_POWER_PIN = 17;  // D8 – zielona: zasilanie
const uint8_t LED_BLE_PIN = 18;    // D9 – niebieska: miga = brak połączenia, świeci = połączona
const bool LED_ACTIVE_HIGH = true; // dioda przez rezystor do GND

// --- Czasy -------------------------------------------------------------------

const unsigned long DEBOUNCE_MS = 5;     // blokada po zmianie stanu przycisku
const unsigned long BLINK_HALF_MS = 500; // miganie diody BLE: 0,5 s włączona, 0,5 s wyłączona

// --- Stan --------------------------------------------------------------------

BleGamepad gamepad(DEVICE_NAME, MANUFACTURER, 100);

bool pressed[BUTTON_COUNT];
unsigned long lastChange[BUTTON_COUNT];
bool wasConnected = false;

void setLed(uint8_t pin, bool on) {
  digitalWrite(pin, on == LED_ACTIVE_HIGH ? HIGH : LOW);
}

void updateBleLed(bool connected, unsigned long now) {
  if (connected) setLed(LED_BLE_PIN, true);
  else setLed(LED_BLE_PIN, (now / BLINK_HALF_MS) % 2 == 0);
}

// Pierwsze zbocze przechodzi od razu (najmniejsze opóźnienie), kolejne zmiany tego samego
// przycisku są ignorowane przez DEBOUNCE_MS – to wycina drgania styków.
bool readButtons(unsigned long now) {
  bool changed = false;
  for (int i = 0; i < BUTTON_COUNT; i++) {
    bool down = digitalRead(BUTTON_PINS[i]) == LOW;  // przycisk zwiera do GND
    if (down == pressed[i] || now - lastChange[i] < DEBOUNCE_MS) continue;
    pressed[i] = down;
    lastChange[i] = now;
    changed = true;
    if (down) gamepad.press(i + 1);
    else gamepad.release(i + 1);
    Serial.printf("%lu przycisk %d %s\r\n", now, i + 1, down ? "wcisniety" : "puszczony");
  }
  return changed;
}

void setup() {
  Serial.begin(115200);
#if ARDUINO_USB_CDC_ON_BOOT && ARDUINO_USB_MODE
  Serial.setTxTimeoutMs(0);  // bez komputera na USB nie czekamy na wysłanie logów
#endif

  pinMode(LED_POWER_PIN, OUTPUT);
  pinMode(LED_BLE_PIN, OUTPUT);
  setLed(LED_POWER_PIN, true);
  setLed(LED_BLE_PIN, false);

  for (int i = 0; i < BUTTON_COUNT; i++) {
    pinMode(BUTTON_PINS[i], INPUT_PULLUP);
    pressed[i] = false;
    lastChange[i] = 0;
  }

  BleGamepadConfiguration config;
  config.setControllerType(CONTROLLER_TYPE_GAMEPAD);
  config.setAutoReport(false);  // jeden raport po odczycie wszystkich przycisków
  config.setButtonCount(BUTTON_COUNT);
  config.setHatSwitchCount(0);
  config.setWhichAxes(false, false, false, false, false, false, false, false);
  config.setWhichSimulationControls(false, false, false, false, false);
  config.setWhichSpecialButtons(false, false, false, false, false, false, false, false);
  gamepad.begin(&config);

  Serial.printf("Kierownica: %s, %d przyciskow\r\n", DEVICE_NAME, BUTTON_COUNT);
}

void loop() {
  unsigned long now = millis();
  bool connected = gamepad.isConnected();

  if (connected != wasConnected) {
    Serial.printf("%lu BLE %s\r\n", now, connected ? "polaczona" : "rozlaczona");
    wasConnected = connected;
    if (connected) gamepad.sendReport();  // stan przycisków od razu po połączeniu
  }

  bool changed = readButtons(now);
  if (changed && connected) gamepad.sendReport();

  updateBleLed(connected, now);
  delay(1);
}
