# Kierownica – koncepcja aktualizacji i rozwoju

Notatka robocza (18.12.2026). Punkt wyjścia: `wheel.ino` na rdzeniu esp32 3.3.5, NimBLE-Arduino 2.3.7,
ESP32-BLE-Gamepad 0.7.3 – ten sam zestaw co działający oryginał. Najpierw testy tej wersji (N7),
dopiero potem zmiany poniżej, każda z pomiarem przed i po.

## 1. Pomiar opóźnienia przycisków (WN-K1) – warunek dalszych porównań

Bez dodatkowego sprzętu, kierownica podłączona jednocześnie przez USB (logi) i BLE (HID):

1. Firmware przy każdej zmianie przycisku wypisuje linię na USB CDC (opóźnienie USB ok. 1 ms).
2. Ten sam przycisk idzie przez BLE jako raport HID.
3. Skrypt na PC (Python: `pyserial` + odczyt HID ~1 kHz) zapisuje czas przyjścia obu zdarzeń i liczy
   różnicę: mediana, p95, maksimum, liczba zgubionych zdarzeń; CSV do `system/validation/data/wheel/`.

Płytki włożonej do kierownicy nie da się podłączyć przez USB, więc pomiar robimy na płytce wyjętej:
przycisk = przewód zwierający jeden pin przycisku (np. A0 / GPIO 1) do GND. Opóźnienie BLE nie zależy
od obudowy (zasięg mierzymy osobno, w kierownicy).

Wynik to opóźnienie BLE + Windows względem prawie natychmiastowego USB. Do pracy: opis metody
i ograniczeń (nie obejmuje odczytu w grze).

Budżet opóźnienia (szacunek, nie pomiar): odczyt w ESP32 ≤ 1 ms; czekanie na zdarzenie połączenia BLE
do 7,5–15 ms (odstęp ustala Windows, kierownica może tylko poprosić); stos Bluetooth/HID Windows kilka ms.

## 2. Aktualizacja bibliotek (porównanie A/B)

| Element | Teraz | Kandydat |
|---|---|---|
| Rdzeń esp32 | 3.3.5 (ESP-IDF 5.5) | 4.0.0 (ESP-IDF 6, wydany 19.11.2026) |
| NimBLE-Arduino | 2.3.7 | ≥ 2.6.0 (pierwsza wersja budująca się z rdzeniem 4.x) |
| ESP32-BLE-Gamepad | 0.7.3 | 0.9.1 (16.12.2026) |

Co dają nowe wersje (z informacji o wydaniach, niesprawdzone na naszym sprzęcie):

- 0.7.5: **Feature Reports** (dwukierunkowy kanał HID – podstawa pkt 3), **Nordic UART Service**
  (szeregowy kanał przez BLE do diagnostyki), suwaki w osobnych kolekcjach HID, zrzut deskryptora HID
  (`-DBLE_GAMEPAD_DEBUG=1`).
- 0.8.0: tryby Xbox (XInput) i SInput – dla nas niepotrzebne.
- 0.9.0: obsługa rdzenia 4.x, naprawiona charakterystyka stanu zasilania baterii (0x2A1A).
- 0.9.1: prośba o krótki odstęp połączenia (7,5–8,75 ms) dopiero po zaszyfrowaniu łącza
  (`setConnParamsRequest`), zmiany deskryptora krzyżaków (nie używamy).

Spodziewany wpływ na opóźnienie: mały – odstęp połączenia dalej ustala Windows. Rozstrzyga pomiar z pkt 1.

Ryzyka: trzy nowe wersje naraz; NimBLE 2.6 zmienia nazwę opcji rozszerzonego rozgłaszania
(`CONFIG_BT_NIMBLE_EXT_ADV` → `MYNEWT_VAL_BLE_EXT_ADV`); po zmianie deskryptora HID trzeba usunąć
kierownicę w Windows i sparować ponownie; możliwe zmiany API konfiguracji (sprawdzić kompilacją).

Procedura:
1. Pomiar wersji obecnej (pkt 1), 30 min jazdy, ponowne łączenie, zasięg.
2. Osobny folder szkicu / gałąź, kompilacja z nowym zestawem, poprawki API.
3. Te same pomiary. Przyjmujemy nową wersję, jeśli: opóźnienie nie gorsze (mediana i p95),
   ponowne połączenie ≤ 5 s, 30 min bez rozłączenia, DD Control i Assetto Corsa widzą 14 przycisków.
4. Wynik (tabela A/B) do rozdziału o weryfikacji albo „Dalszy rozwój”.

## 3. Konfiguracja zapisywana w kierownicy

Dziś przypisanie przycisków jest tylko w DD Control (`wheelButtonMap` w `%APPDATA%\DDControl`) i działa
tylko w tej aplikacji. Zapis w kierownicy sprawia, że ustawienia jadą z urządzeniem i działają w każdej grze.

### Parametry (NVS, `Preferences`, jak w pedałach)

| Parametr | Zakres | Znaczenie |
|---|---|---|
| `map.<n>` | 1–14 | numer przycisku HID dla wejścia fizycznego n (zmiana kolejności, zamiana łopatek) |
| `debounce` | 1–50 ms | blokada po zmianie stanu |
| `led.brightness` | 0–255 | jasność diod (PWM) |
| `led.blink` | 100–2000 ms | okres migania diody BLE |
| `name` | do 20 znaków | nazwa BLE (wymaga ponownego parowania) |
| `sleep.timeout` | 0–120 min | uśpienie po bezczynności (0 = wyłączone), pkt 4 |

Komendy jak w pedałach (`get`, `set`, `save`, `reset`, `stats`), odpowiedzi `OK ...` / `ERR ...` –
DD Control obsłuży pedały i kierownicę tym samym kodem.

### Kanał komunikacji – warianty

| Wariant | Jak | Plusy | Minusy |
|---|---|---|---|
| A. USB CDC (kabel) | protokół tekstowy jak w pedałach | działa na obecnych bibliotekach, prosty, spójny z pedałami | tylko z podłączonym kablem (np. przy ładowaniu) |
| B. HID Feature Reports przez BLE | raport konfiguracyjny w tym samym urządzeniu HID; PC: `hidapi` (DD Control już go używa dla FFBeast) | bezprzewodowo, bez osobnego parowania | wymaga BLE-Gamepad ≥ 0.7.5; do sprawdzenia, jak Windows przenosi feature reporty BLE |
| C. Nordic UART Service | osobna usługa GATT; PC: biblioteka `bleak` | wygodny kanał tekstowy i logi | druga ścieżka BLE obok HID, więcej kodu po stronie PC |

Propozycja: najpierw A (mały koszt, ten sam protokół co pedały), potem B po aktualizacji bibliotek.

### Zmiany po stronie DD Control (`wheel-control`)

- Wykrywanie portu kierownicy po numerze seryjnym USB (jak `PEDALS-01`), np. `WHEEL-01`.
- Strona *Kierownica*: zapis mapowania i parametrów do urządzenia zamiast do `%APPDATA%`.
- Powiązanie z wymaganiem WF-P4 (dziś „poza zakresem”) – w pracy jako rozszerzenie.

## 4. Pozostałe rozszerzenia

- **Pomiar baterii:** dzielnik napięcia akumulatora na wolny pin ADC (zmiana sprzętowa), poziom przez
  usługę baterii BLE – Windows i DD Control pokażą procent zamiast stałych 100%.
- **Stan ładowania:** wyjście CHRG/STDBY modułu ładowania na GPIO (sprawdzić, czy moduł je wyprowadza);
  DD Control ma już miejsce na diodę ładowania (`charging` w `WheelGraphic.qml`).
- **Uśpienie przy bezczynności:** deep sleep po N min bez naciśnięć, wybudzenie przyciskiem (EXT1) –
  dłuższa praca na baterii (WN-K3).
- **Niższy pobór prądu:** taktowanie CPU 80 MHz, moc nadawania BLE dopasowana do zasięgu stanowiska.
- **Diagnostyka:** komenda `stats` – liczba raportów/s, czas połączenia, RSSI.
- **Aktualizacja bez kabla (OTA):** partycja `app1` (3 MB) już istnieje w układzie flasha.
