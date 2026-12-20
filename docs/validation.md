# Odbiór lokalnego MVP

Aktualizacja: 2 listopada 2026 r. (poprawki z audytu 29.10.2026). Testy automatyczne uruchamia CI
(`.github/workflows/ci.yml`) przy każdym pushu: backend z agentem na Pythonie 3.12 i 3.13, testy panelu
i kompilacja produkcyjna. Odbiór na prawdziwych stanowiskach: [protokół](odbior-stanowisk.md).

### Poprawki z audytu objęte testami regresji

| Usterka | Test |
| --- | --- |
| A01 stara próba nie zalicza nowej wersji, edycja w trakcie sesji zablokowana | `test_audit_regressions.py::test_a01_*` |
| A02 brak RainFX, silnik ignorujący deszcz i `confirmed:false` nie są sukcesem | `test_csp_weather.py::test_a02_*`, `test_weather_live.py::test_a02_*` |
| A03 przejście na serwerze nie jest „potwierdzone” przed końcem; start czeka na warunki startowe | `test_server_rain.py::test_a03_*` |
| A04 nieaktualny formularz i wersja z archiwum dają 409 | `test_audit_regressions.py::test_a04_*` |
| A05 zmiana nazwy nie zmienia historii; format liczb nie tworzy rewizji | `test_audit_regressions.py::test_a05_*` |
| A06 archiwum nie trafia do planu | `test_audit_regressions.py::test_a06_*` |
| A07 równoległe polecenia, częściowa zmiana w analizie | `test_weather_live.py::test_a07_*`, `test_virtual_race_*` |
| A09 wyjazd z boksu nie kończy wyścigu, pliki nakładek po restarcie | `test_audit_regressions.py::test_a09_*` |
| A10/A11 stały wzorzec instruktora, wspólna ocena jakości śladu | `test_audit_regressions.py::test_a10_*`, `test_a11_*` |
| A13 kursant widzi tylko okrążenie wzorcowe | `test_audit_regressions.py::test_a13_*` |

A08 (formularz pogody z bieżącym stanem) i A12 (powrót do Przeglądu po zmianie konta) sprawdzono
w przeglądarce na danych demo.

### Poprawki z analizy 18.12.2026 objęte testami regresji

| Usterka | Test |
| --- | --- |
| B1 porcja odrzucona przez centralę (409) i błąd kolejki nie blokują wysyłki ani odbioru poleceń | `test_agent_transport.py::test_conflicting_chunk_*`, `test_server_error_in_queue_*` |
| B2 czas okrążenia w Analizie i na liście okrążeń z gry (WN-R3), czas z telemetrii tylko gdy gra go nie zgłosiła | `test_training.py::test_lap_time_comes_from_the_game_when_reported` |
| B3 odczyt telemetrii ze stałym krokiem 10 ms (100 Hz zamiast ok. 93 Hz) | pomiar na symulatorze pamięci AC (30 s): 90,2 → 100,0 Hz, p99 odstępu 15,5 → 10,9 ms |
| B4 auto-start z kolejki respektuje barierę serwera sesji grupowej | `test_analysis_fixes.py::test_queue_auto_start_*` |
| B5 uwaga instruktora przy zmianie statusu pozycji planu jest zapisana i widoczna dla kursanta | `test_analysis_fixes.py::test_plan_item_note_*` |
| B6 pora dnia scenariusza ograniczona do 08:00–18:00 już w panelu | `test_analysis_fixes.py::test_time_of_day_*` |
| B10 drugie „Zakończ jazdę” nie kolejkuje drugiego polecenia zatrzymania | `test_analysis_fixes.py::test_second_stop_*` |
| Ustawienia auta w scenariuszu (opony, zużycie, paliwo, uszkodzenia, asysty): zapis w `server_cfg.ini` serwera i `assists.ini` stanowiska z przywróceniem, potwierdzenie odczytem z gry, nowa rewizja po zmianie, ostrzeżenia w Analizie | `test_car_settings.py` (31 testów, w tym własne ustawienia kierowców w sesji grupowej, łączenie ich w jedną konfigurację serwera, powtórka i szablon sesji); **do sprawdzenia na AC**: jednostki DAMAGE/FUEL_RATE/TYRE_WEAR w `assists.ini` i odczyt `tyreCompound` |
| ABS/TC z panelu i wezwanie do boksu w trakcie jazdy: klawisze w `controls.ini` z przywróceniem, naciśnięcia tylko na prostej i w aktywnym oknie gry, potwierdzenie odczytem z gry, zgłoszenie zmiany przez kursanta, etapy pit stopu, automatyczna zmiana opon w boksie (przeładowanie gry z setupem, przywrócenie ABS/TC, lista mieszanek z `tyres.ini`) i sprawdzenie mieszanki, odcinki jazdy i ostrzeżenia w Analizie, symulacja w demo | `test_live_car.py` (39 testów); **do sprawdzenia na AC**: klawisze F13–F16 i SendInput w pełnym ekranie, znaczenie `physics.abs`/`physics.tc`, flagi `isInPit`/`isInPitLane` przy postoju, wczytanie częściowego setupu przez `[CAR_0] SETUP` i ponowne dołączenie do serwera |
| Asystent głosowy: przyjazne frazy, polskie liczebniki, okrążenie z boksu bez komentarza, nieaktualne wskazówki pomijane, brak polskiego głosu, polski głos Windows | `test_agent_extras.py::test_voice_*`, `test_polish_numbers_*`, `test_outlap_*`, `test_stale_*`, `test_instructor_message_*`, `test_without_polish_*`, `test_windows_polish_voice_*` |

## Próba na prawdziwej grze (19.12.2026, jeden komputer)

Windows 10, Assetto Corsa 1.16.4 (Steam, bez CSP), centrala i agent na tym samym PC, `wheel-control` `2be5f1a`,
bez podłączonej bazy i pedałów. Auto prowadził skrypt naciskający klawisze strzałek, nie człowiek. To nie zastępuje
protokołu odbioru stanowiska poniżej.

| Sprawdzenie | Wynik |
| --- | --- |
| Start sesji z panelu | gra gotowa po 13–17 s; tor, auto, warunki i nazwa kierowcy zgodne ze scenariuszem |
| Tor z długą nazwą wariantu (`ks_vallelunga` / `extended_circuit`) | uruchamia się (wcześniej błąd po 90 s) |
| Czas okrążenia, Magione, Abarth 500 | gra 1:50.163 i 1:50.168, RaceCoach 1:50.163 i 1:50.168 |
| Częstotliwość odczytu | 100,0 Hz na okrążeniu; pozycja i czas w pamięci gry zmieniają się co klatkę (tu limit 50 FPS, co 20 ms) |
| Okno bez ramki i nakładki nad grą | widoczne: czas, delta, wskazówki, instruktor, minimapa |
| ABS i TC z panelu (F13–F16) | poziom zmieniony w 2–3 s, potwierdzony odczytem z gry |
| Wezwanie do boksu i wiadomość | widoczne w nakładce z odległością do boksu |
| Automatyczna obsługa w boksie (paliwo, naprawa) | przeładowanie gry w 11 s, próba trwa dalej |
| Zmiana mieszanki opon | bez CSP agent nie zna listy mieszanek i przekazuje wybór kursantowi |
| Sterowanie ułożone w panelu od zera | gra wczytuje utworzony `controls.ini` |
| Sesja grupowa na `acServer` | patrz próba z dwoma stanowiskami poniżej |
| Zakończenie z panelu | gra i serwer zamknięte w ok. 2 s, pliki ustawień gry i serwera przywrócone |

### Sesja grupowa z dwoma stanowiskami (19.12.2026, jeden komputer)

Centrala, prawdziwy `acServer.exe` i dwa agenty. Grę na stanowisku zastępował symulator łączący się z `acServer`
protokołem AC; w ostatniej próbie na jednym stanowisku jechała prawdziwa gra (1.16.4, sterowana skryptem).

| Sprawdzone | Wynik |
|---|---|
| Wspólny trening | obaj na serwerze, pozycje wymieniane ok. 17–18 razy na sekundę, rywal na minimapie i w prawdziwej grze |
| Wyścig na sygnał, 3 okrążenia | kolejność zgodna z `acServer`, łączne czasy z różnicą do 1 ms |
| Wyścig z prawdziwą grą, 1 okrążenie | czas okrążenia 1:47.850 w grze, na serwerze i w RaceCoach |
| Obsługa w boksie w treningu i w wyścigu | gra wraca na serwer w tej samej próbie |
| Jedna gra nie startuje albo zamyka się w trakcie | drugi kursant jedzie dalej, instruktor nadal steruje jego autem |
| Awaria agenta | drugi kursant jedzie dalej; następna sesja rusza bez ręcznego przywracania plików |
| Awaria centrali w trakcie jazdy | bez luk w nagraniu; centrala przejmuje działający serwer i zamyka go z sesją |
| Anulowanie w trakcie przygotowania i ładowania, koniec czasu sesji, powtórzenie sesji | poprawne |

### Custom Shaders Patch 0.2.11 i AssettoServer 0.0.54 (19.12.2026, prawdziwa gra, Magione)

| Sprawdzone | Wynik |
|---|---|
| Wjazd do alei na mapie | 12 m od miejsca, w którym gra zgłasza aleję (wcześniej 235 m); geometria policzona dla 37 torów |
| Strzałki na asfalcie, WJAZD i BOKS na mapie | widoczne w sesji indywidualnej i grupowej |
| Zmiana w boksie: opony, litry paliwa, ciśnienia, hamulce, pochylenie kół | wartości potwierdzone odczytem z gry, ok. 10 s; w grupie auto wraca na serwer |
| Duch | model auta na torze; prędkość pionowa zmienia się najwyżej o 0,035 m/s na klatkę |
| Odtwarzanie przejazdu | start w ok. 8 s, auto na nawierzchni, kamery przy torze, za autem, z powietrza, z maski |
| Migotanie okna nakładek | 0 zniknięć w 216 s jazdy (wcześniej 8 w 70 s) |
| Rywal w sesji grupowej | widoczny na torze i na minimapie, także w ruchu |
| AssettoServer | start sesji, zmiana pogody potwierdzona przez serwer, skrypty CSP wczytane, start wyścigu na sygnał |

Sprawdzenie w grze z 20.12.2026 (jeden komputer, Abarth 500 na Magione, kierowca sterowany skryptem):

| Co | Wynik |
| --- | --- |
| Kwalifikacje i wyścig, acServer i AssettoServer | przejście na sygnał i samoczynne po czasie (acServer); okrążenia, meta i wynik zgodne |
| Falstart, ścięcie toru, brak postoju | po jednej propozycji; zatwierdzona kara od razu w okienku stanowiska |
| Kara gry za falstart | odczytana na obu serwerach; zdjęta z panelu na AssettoServer, dwa okrążenia i meta bez konsekwencji |
| Powrót auta w ćwiczeniu odcinka | 5 powrotów bez skoku, prędkość zachowana (wcześniej 17 m w górę) |
| Kamery powtórki | 7 widoków zmienianych z panelu; maska i zderzak w tych samych miejscach co w grze |
| Samodzielny start kursanta, odłączenie stanowiska | przez ekran stanowiska; odłączenie z panelu po ok. 2 s |

Nie sprawdzono w grze: kolejności na polach po kwalifikacjach przy kilku autach i propozycji kary za kontakt (potrzebne dwa komputery).

Publiczny CSP 0.2.11 nie ma modułu RainFX: po zmianie pogody zmieniają się chmury i światło, ale nie deszcz i przyczepność.

Nadal do sprawdzenia: dwa osobne komputery z prawdziwą grą (dwa konta Steam), deszcz z CSP mającym RainFX, zderzenie
dwóch aut przy wyłączonych kolizjach, prawdziwa baza, pedały i kierownica, wyłącznik awaryjny na sprzęcie,
30 minut ciągłej jazdy. Postój w boksie z przeładowaniem gry nie jest doliczany do łącznego czasu wyścigu.

### Pakiety z panelu i sterowanie (19.12.2026, prawdziwa gra, Magione)

Stanowisko z czystym środowiskiem Pythona i odsuniętym Custom Shaders Patch, jeden komputer, bez kierownicy i pedałów.

| Sprawdzenie | Wynik |
| --- | --- |
| „Przygotuj stanowisko” jednym kliknięciem | biblioteki, CSP 0.2.11, sterownik bazy DD i frazy głosu zainstalowane, restart samoczynny, stanowisko online po ok. 38 s |
| AssettoServer z panelu | zainstalowany, próbnie uruchomiony i włączony; połączenie stanowiska z serwerem sprawdzone |
| Instalacja w trakcie jazdy | odrzucona |
| Wyścig 3 okrążenia z boksem | paliwo 25 l i ciśnienie potwierdzone odczytem z gry, 1 postój w klasyfikacji, najechania na tarkę zapisane przy okrążeniach |
| Sesja grupowa na tym serwerze (jedno auto) | start bez kliknięcia po 12 s, zmiana chmur potwierdzona w grze, deszcz „niepewny” z powodu braku RainFX |
| Sterowanie z profilu panelu | wartości w `controls.ini` w trakcie gry, po sesji oryginalny plik przywrócony |

Nie sprawdzono z prawdziwą kierownicą i pedałami: numeracji urządzeń `JOY` przy kilku kontrolerach i rozpoznawania osi
(„Ustaw”). Obejmują je testy `test_controls.py`, a to, że gra nie czyta `[CONTROLLERS]`, wynika z zawartości `acs.exe`.
Nie sprawdzono też własnego pliku CSP z modułem RainFX ani instalacji na dwóch stanowiskach naraz.

## Wcześniejsze sprawdzenia (28.10.2026, macOS, Python 3.12, Node 26.12)

- 25 testów backendu, domeny i adapterów — pozytywnie.
- 4 testy panelu: zaokrąglanie czasów, znak delty, strefa Europe/Warsaw i obsługa błędów HTTP — pozytywnie.
- TypeScript oraz produkcyjna kompilacja Vite — pozytywnie.
- Start panelu produkcyjnego z jednego serwera na porcie 8000, z zachowaniem istniejącej bazy po aktualizacji.
- Instalacja lokalnych pakietów backendu i agenta, start FastAPI i panelu developerskiego.
- Przeglądarka: logowanie do demo, dwa stanowiska, przygotowanie i start sesji grupowej,
  osobna telemetria i zakończone próby dwóch kursantów.
- Przeglądarka: utworzenie nowego planu, dodanie konkretnej sesji z celem i kryteriami.
- Przeglądarka: porównanie z wybranym wzorcem, wybór nawrotu, zsynchronizowane wykresy,
  zapis oceny i skierowanie do powtórzenia, trwałe wskazanie wzorca ćwiczenia.
- Układ desktop oraz 375 i 320 px, z poprawionymi oznaczeniami mapy i wylogowaniem na telefonie.
- Profil DD w demo: zlecenie 0%, potwierdzenie i ponowne otwarcie formularza z zachowanym 0%; po teście przywrócono 15%.

Testy obejmują również: rozdzielenie uprawnień, anonimowy zatwierdzony wzorzec,
ochronę dostępu do innych prób, powtórne porcje danych, cofający się czas, brakujące próbki,
wyjazd wstecz, barierę gotowości grupy, wygaśnięcie polecenia przy offline,
zachowanie rezerwacji, spóźniony start po anulowaniu, odzyskiwanie lokalnej kolejki,
odczyt zwrotny profilu, izolację demo/live, blokadę drugiego serwera i kopię SQLite z WAL.

Test SDK sprawdza znane offsety struktur AC i UTF-16, a test konfiguracji serwera sprawdza
relatywną temperaturę nawierzchni i odtworzenie oryginalnych plików po zatrzymaniu.
Proces gry i serwera jest w tych testach zastępowany kontrolowanym obiektem testowym.

W użytym zestawie zależności TestClient emituje informację o przyszłej zmianie transportu HTTP;
nie powoduje to błędu testów. Wersje są zapisane w `backend/requirements.lock`.

## Zrzuty z działającego panelu

- [Mapa i wynik sekcji](screenshots/analysis-map.png).
- [Zsynchronizowane wykresy nawrotu](screenshots/analysis-sections.png).
- [Pulpit po uruchomieniu produkcyjnej kompilacji](screenshots/dashboard.png).

Wszystkie pokazane przejazdy są syntetyczne i mają oznaczenie demo.

## Do wykonania na docelowym stanowisku

1. **Gra:** Windows + Steam + AC 1.x 64-bit, poprawna ścieżka dokumentów,
   uruchomienie auta/toru/layoutu i odczyt rzeczywistej tożsamości sesji.
2. **Telemetria:** częstotliwość i opóźnienie odczytów, jednostki i znak skrętu,
   pauza, reset, wyjście z boksu i przejście start/meta. Porównać wynik z czasem gry.
3. **Geometria:** zgodność mapy, postępu i bramek sekcji na konkretnym torze.
   Krzyżujące się trasy i warianty punkt–punkt wymagają osobnego odbioru.
4. **Grupa:** serwer przeznaczony tylko dla RaceCoach, zgodne pliki na dwóch klientach,
   gotowość, dołączanie, indywidualna identyfikacja i zakończenie sesji.
5. **Sprzęt:** prawdziwe CDC/HID OpenFFBoard lub FFBeast, rzeczywisty odczyt zwrotny,
   diagnostyka, odłączenie USB, maksymalny prąd i lokalne ograniczenia bazy.
6. **Awarie:** odłączenie LAN i powrót, restart agenta, przerwanie procesu gry,
   poprawne oznaczenie niekompletnego nagrania i przywrócenie konfiguracji.
7. **Pogoda:** wersja CSP i stan RainFX, stany „potwierdzono w grze” na wszystkich klientach
   oraz faktyczny wpływ na fizykę nawierzchni (utrata przyczepności, nie tylko krople).
8. **Pakiet Windows:** uruchomienie skryptów PowerShell i docelowe wdrożenie agenta po zalogowaniu.

Tych prób nie wykonano na macOS. Adaptery nie powinny być traktowane jako zwalidowane
na fizycznym zestawie ani jako gotowy produkt do eksploatacji bez odbioru stanowiska.

## Protokół odbioru fizycznego stanowiska

Wypełnij osobno dla każdego zestawu. Procedura wykonania:
[README — pierwsza integracja](../README.md#pierwsza-integracja-z-rzeczywistym-stanowiskiem).
Ten formularz nie oznacza, że odbiór został już wykonany.

| Środowisko | Wartość |
| --- | --- |
| Data, osoba wykonująca, identyfikator stanowiska | Do uzupełnienia |
| Commit RaceCoach i commit osobnego `wheel-control` | Do uzupełnienia |
| Windows / Python / AC / CSP / kontroler pogody i wersje | Do uzupełnienia |
| Model bazy / firmware / połączenie USB / kontrolery | Do uzupełnienia |
| Lokalny limit siły, limity sterownika i profil DD | Do uzupełnienia |
| Tor / layout / auto / wersja pakietu geometrii | Do uzupełnienia |
| Scenariusz / próba / okrążenie i wzorzec | Do uzupełnienia |

| Sprawdzenie | Wynik i uwagi |
| --- | --- |
| Połączenie agenta, brak oznaczenia demo, odczyt katalogu | Niewykonane |
| Przygotowanie, start i potwierdzona tożsamość gry | Niewykonane |
| Odczyt profilu DD po zmianie i odczyt osi/przycisków | Niewykonane |
| Co najmniej dwa pełne okrążenia, czas AC a RaceCoach | Niewykonane |
| Zgodność mapy i granic każdej sekcji z przejazdem | Niewykonane |
| Porównanie własnych prób i wskazanego wzorca | Niewykonane |
| Notatka, decyzja i widok planu kursanta | Niewykonane |
| Zakończenie, wysłanie danych, przywrócenie konfiguracji | Niewykonane |
| Utrata i powrót sieci, USB oraz restart agenta | Niewykonane |
| Dwa stanowiska: Practice i osobne wyniki | Niewykonane |
| Pogoda początkowa; osobno CSP/deszcz, jeżeli wdrożono | Niewykonane |

Zamiast danych osobowych i tokenów zapisuj identyfikatory techniczne; pełne protokoły z danymi
kursantów przechowuj poza repozytorium. Przy niepowodzeniu dołącz komunikat z dziennika poleceń
bez sekretów oraz opisz oczekiwane i zaobserwowane działanie.

## Świadome granice MVP

- Jeden proces centrali na folder danych; SQLite WAL, HTTP polling, jedna zarządzana instancja serwera grupowego.
- Diagramy i analizy 2D. Brak rendererów KN5/3D ani automatycznej interpretacji wideo/replays.
- Formalna ważność okrążenia nie jest utożsamiana z ciągłością telemetrii; ocena jest zatwierdzana przez instruktora.
- Deszcz wymaga CSP z WeatherFX; fizyka deszczu – aktywnego RainFX. Bez niego zmiana jest „niepewna”, nie „potwierdzona”.
- Z ustawień bazy dostępna jest strona „Force Feedback” z DD Control; silnik, enkoder i kalibracja zostają w DD Control. Firmware pedałów i kierownicy ESP32 nie ma tu kanału zapisu.
- Brak instalatora EXE/MSI i automatycznej dystrybucji modów. Wszyscy instruktorzy mają te same uprawnienia.
- Przyjęto pętle zamknięte; automatyczny podział i ocena tras punkt–punkt są dalszym etapem.

## Odtworzenie sprawdzeń

```bash
./scripts/test.sh
./scripts/run.sh --demo
```

Dla testu układu developerskiego: osobno `npm --prefix frontend run dev`, następnie
`http://127.0.0.1:5173/qa/responsive.html`. Wszystkie testy automatyczne używają folderów
tymczasowych i nie usuwają danych roboczej instalacji.
