# Kierownica – firmware ESP32-S3

> Wersja robocza w `temp/` – docelowo `esp32-firmware/wheel/`. Wgrana na kierownicę 18.12.2026
> i działa (wyniki na końcu pliku).

Bezprzewodowa kierownica: 12 przycisków na płycie + 2 łopatki, Bluetooth Low Energy jako gamepad HID
(biblioteka ESP32-BLE-Gamepad). Zasilanie z akumulatora 18650 przez moduł ładowania; dioda ładowania
jest sterowana przez moduł, nie przez ESP32.

## Budowanie

| Ustawienie Arduino IDE | Wartość |
|---|---|
| Rdzeń | esp32 by Espressif 3.3.x (oryginał: 3.3.5) |
| Board | **ESP32S3 Dev Module** |
| USB Mode | Hardware CDC and JTAG |
| USB CDC On Boot | Enabled (logi na porcie COM, esptool sam przełącza płytkę w tryb wgrywania) |
| Flash Size | 16MB (128Mb) |
| Partition Scheme | 16M Flash (3MB APP/9.9MB FATFS) – ten sam układ co w oryginale |
| PSRAM | Disabled |

Biblioteki: ESP32-BLE-Gamepad 0.7.3, NimBLE-Arduino 2.3.7.

Płytka „Arduino Nano ESP32” z numeracją *By Arduino pin* nie skompiluje się celowo (`#error`): kod
używa numerów GPIO, a ta opcja zamienia je na numery D0–D13.

Wgrywanie zwykle działa samo. Jeśli nie: zewrzyj pad **B1** do GND, naciśnij **RST**, wgraj, zdejmij zworę
i naciśnij RST.

## Piny

Płytka w formacie Arduino Nano ESP32 (ESP32-S3, 16 MB flash, 8 MB PSRAM). Przyciski zwierają do GND,
wejścia z wewnętrznym podciąganiem (`INPUT_PULLUP`).

| Element | Pin na płytce | GPIO | Przycisk HID |
|---|---|---|---|
| Lewa kolumna, od góry | A0, A1, A2, A3, A4, A5 | 1, 2, 3, 4, 11, 12 | 1–6 |
| Prawa kolumna, od góry | D2, D3, D4, D5, D6, D7 | 5, 6, 7, 8, 9, 10 | 7–12 |
| Lewa łopatka | A7 | 14 | 13 |
| Prawa łopatka | A6 | 13 | 14 |
| Dioda zasilania (zielona) | D8 | 17 | – |
| Dioda Bluetooth (niebieska) | D9 | 18 | – |

Numeracja przycisków odpowiada domyślnym slotom DD Control (`wheel-control`: sloty 0–5 lewa kolumna
od góry, 6–11 prawa od góry, 12–13 łopatki L/P), więc przypisywanie w aplikacji nie jest potrzebne.

## Działanie

- Urządzenie BLE **„Wheel”**, producent `put-wiit-simulator`, VID/PID `E502:BBAB` (domyślne biblioteki –
  po VID DD Control rozpoznaje kierownicę). 14 przycisków, bez osi i bez krzyżaka.
- Zielona dioda świeci od startu. Niebieska miga (0,5 s / 0,5 s), gdy kierownica nie jest połączona,
  i świeci ciągle po połączeniu.
- Przyciski są czytane co ~1 ms. Pierwsza zmiana stanu przechodzi od razu, kolejne zmiany tego samego
  przycisku są ignorowane przez 5 ms (drgania styków). Raport HID idzie tylko przy zmianie.
- Po rozłączeniu kierownica sama wraca do rozgłaszania; parowanie jest zapamiętywane w NVS.
- Poziom baterii nie jest mierzony (brak dzielnika na ADC) – usługa baterii BLE zawsze podaje 100%.
- Port COM (USB) wypisuje zdarzenia, np. `12345 przycisk 3 wcisniety`, `BLE polaczona`.

Zmiana nazwy względem oryginału („Moodyinator 3000”) wymaga usunięcia urządzenia z Bluetooth w Windows
i ponownego sparowania.

## Kopia oryginalnego firmware

Pełny obraz flasha sprzed zmian (16 MB, zweryfikowany na płytce 18.12.2026): `temp/kopia-flash-kierownicy/`.
Przywrócenie:

```
python -m esptool --chip esp32s3 --port COMx write-flash 0 kierownica-flash-16MB.bin
```

Oryginał: kompilacja 18.12.2025 (rdzeń esp32 3.3.5, ESP32-BLE-Gamepad 0.7.3), nazwa BLE
„Moodyinator 3000”, logi „Startuje Gamepad...” i „Wcisnieto przycisk numer: ...”.

## Wyniki

18.12.2026, Michał, Windows, Arduino IDE 1.8.19, ustawienia i biblioteki wg tabeli „Budowanie”:

- `wheel.ino` skompilowany i wgrany przez USB (płytka poza kierownicą); `gpio-scan` pominięty –
  po włożeniu płytki do kierownicy nie da się podłączyć USB, mapa pinów potwierdzona działaniem przycisków.
- Parowanie BLE w Windows, test w „Konfiguruj kontrolery gier USB” (joy.cpl) – działa.
- DD Control (`wheel-control`, `run.py`) wykrywa kierownicę (VID `E502`, WinMM mimo braku osi),
  łączy się i pokazuje przyciski – działa poprawnie.

## Do sprawdzenia na sprzęcie (N7)

1. ~~`gpio-scan`~~ – pominięty (patrz Wyniki).
2. ~~Kompilacja, wgranie, parowanie, 14 przycisków w „Kontrolery gier” i DD Control~~ – zrobione 18.12.
3. Dioda BLE: miga bez połączenia, świeci po połączeniu (zapisać obserwację).
4. WN-K1: opóźnienie przycisk → zdarzenie ≤ 20 ms (mediana).
5. WN-K2: zasięg ≥ 3 m bez utraty raportów; WN-K4: ponowne połączenie ≤ 5 s.
6. WN-K3: czas pracy na baterii ≥ 4 h.
