# Stanowisko Windows i integracja Assetto Corsa

Pełna procedura od uruchomienia centrali do oceny rzeczywistego przejazdu znajduje się w
[README — pierwsza integracja](../README.md#pierwsza-integracja-z-rzeczywistym-stanowiskiem).
Poniżej opisano szczegóły i ograniczenia adapterów.

## Agent

Na stanowisku: Windows, Python 3.12, Steam oraz oryginalne Assetto Corsa 64-bit.
Gra powinna wcześniej działać normalnie z lokalnym kontrolerem i poprawnie skonfigurowanymi wejściami.

Zainstaluj agenta z tego repozytorium:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e "./agent[hardware]"
```

W panelu instruktora wybierz **Stanowiska → Zarejestruj agenta** i zapisz wydany token.
Jest pokazywany tylko raz; w bazie centrali znajduje się jego hash.

```powershell
$env:RACECOACH_AGENT_TOKEN = "TOKEN_Z_PANELU"
.venv\Scripts\python.exe -m racecoach_agent `
  --server http://192.168.1.10:8000 `
  --game-dir "C:\Program Files (x86)\Steam\steamapps\common\assettocorsa" `
  --documents "C:\Users\kursant\Documents\Assetto Corsa"
```

Podaj rzeczywisty folder dokumentów użytkownika gry, również jeśli znajduje się w OneDrive.
Uruchamiaj agenta po zalogowaniu tego samego użytkownika Windows, który uruchamia Steam i grę.
Token nie jest argumentem procesu i nie trafia do logów programu.

Opcjonalnie: `--voice marek|zofia|system` (głos komunikatów; naturalny głos wymaga
`pip install -e "./agent[voice]"` i internetu – typowe frazy dla zakrętów toru agent nagrywa w tle
podczas ładowania gry, więc w trakcie jazdy nie czeka na sieć; bez sieci i pakietu czyta polski głos
Windows, a bez polskiego głosu komunikaty są pomijane) oraz `--screen` (otwiera ekran stanowiska
`http://127.0.0.1:31399/stanowisko` – przejazdy, analiza, układ nakładek, wspólna analiza z instruktorem).
`--game-dir` musi wskazywać folder z `content\cars` i `acs.exe` (np. biblioteka Steam na innym dysku).

Agent raportuje katalog aut i layoutów. Uruchomienie wymaga potwierdzenia zawartości, a następnie
tożsamości gry z pamięci współdzielonej: auto, tor i layout muszą odpowiadać scenariuszowi.
Nie przejmuje już działającego `acs.exe`. Równoległy launcher należy zamknąć.

### Uruchamianie bez parametrów: `START-Stanowisko.bat`

Zwykle wystarczy dwuklik `START-Stanowisko.bat`: instaluje agenta, wykrywa grę i dokumenty i uruchamia
`python -m racecoach_agent` bez `--server`. Agent bez zapisanego połączenia pokazuje na
`http://127.0.0.1:31399/stanowisko` formularz adresu IP centrali i tokenu, sprawdza je w centrali
(`/api/health` i uwierzytelnione `/api/agent/commands`) i zapisuje w `connection.json` w folderze danych
agenta (token zaszyfrowany Windows DPAPI dla bieżącego użytkownika). Zmiana: `/ustawienia`. Odrzucony
token (nowy token albo usunięte stanowisko) agent zgłasza w oknie i na tej stronie. Polecenie z `--server`
i `RACECOACH_AGENT_TOKEN` (powyżej) nadal działa i ma pierwszeństwo – nie jest wtedy niczego zapisywane.

### Tokeny stanowisk w centrali

Agent loguje się przez skrót tokenu (`token_hash`), jak dotąd. Żeby instruktor mógł pokazać i skopiować
token w panelu (Stanowiska → Zarządzaj), centrala trzyma też kopię zaszyfrowaną AES-256-GCM kluczem
z pliku `station-tokens.key` w folderze danych (poza bazą; identyfikator stanowiska jest danymi
uwierzytelnionymi). **Kompromis:** sama kopia bazy nie ujawnia tokenów, ale kto ma bazę i plik klucza
(pełna kopia folderu danych, dostęp do konta, na którym działa centrala) albo konto instruktora, może je
odczytać. Każdy podgląd i każda zmiana tokenu trafia do dziennika zdarzeń. Tokeny sprzed tej wersji nie
mają kopii – do podglądu trzeba wygenerować nowy. Nowy token unieważnia poprzedni od razu; usunięcie
stanowiska również (stanowisko z historią przejazdów trafia do archiwum, przejazdy zostają).

### Kontakty z barierą

Aplikacja Lua RaceCoach Ghost zgłasza każdą kolizję (`ac.onCarCollision`), także z tarką, trawą i żwirem.
Agent (`contacts.py`) uznaje kontakt z barierą dopiero przy wyraźnym uderzeniu w ciągu 0,5 s od
zgłoszenia: przyrost uszkodzeń auta, szczyt przeciążenia poziomego ≥ 3,5 g albo spadek prędkości
o ≥ 15 km/h w 0,3 s bez hamowania. Zgłoszenia tego samego rodzaju w ciągu 2 s i 30 m są łączone.
Progi są stałymi w `contacts.py` – do strojenia na stanowisku.

## Baza DD i kontrolery

Przy obecnym układzie katalogów wskaż sąsiedni projekt `wheel-control`:

```powershell
.venv\Scripts\python.exe -m racecoach_agent `
  --server http://192.168.1.10:8000 `
  --game-dir "C:\Steam\steamapps\common\assettocorsa" `
  --documents "C:\Users\kursant\Documents\Assetto Corsa" `
  --hardware openffboard `
  --ddcontrol "C:\sim_soft\wheel-control" `
  --max-strength 25
```

Alternatywny sterownik: `--hardware ffbeast`. Bez parametru sprzętowego agent działa z
`--hardware off` i nie udostępnia zdalnych zmian bazy.

Port COM bazy otwiera jeden program, ale agent i DD Control dzielą się nim: ten, który otworzył go pierwszy, udostępnia bazę
drugiemu przez `127.0.0.1:31397` (moduł `ddcontrol/openffboard/share.py` w `wheel-control`). W czasie jazdy gospodarz połączenia
przepuszcza od drugiego programu tylko odczyty i ustawienia Force Feedback, z mocą do limitu stanowiska. OpenFFBoard
Configurator i starsze DD Control nadal wymagają zamknięcia agenta.
Drugą instancję agenta blokuje lokalny port rezerwacyjny 31398.

Zdalny profil zawiera zakres obrotu i procent siły. Zmiana wymaga bezczynnego stanowiska,
niezarezerwowanego przez inną sesję, lokalnego zatwierdzonego limitu i odczytu zwrotnego bazy.
Profil określony w ćwiczeniu jest sprawdzany podczas przygotowania oraz przed startem.
Zmiany dotyczą RAM; brak automatycznego zapisu flash i zdalnych akcji kalibracji, autotestu czy DFU.

`--max-strength` jest lokalną granicą operacyjną suwaka, a nie pełnym ograniczeniem fizycznego
momentu. Target XDrive ma dodatkowe limity prądu i niezależną blokadę końca zakresu.
Muszą być zatwierdzone i przetestowane lokalnie przed udostępnieniem stanowiska kursantowi.
Sygnał `torque` sterownika nie jest bezpośrednim pomiarem momentu w Nm.

Osie i przyciski kontrolerów są odczytywane przez istniejący WinMM. Konfiguracja firmware ESP32
wymaga nowego protokołu, którego obecne kontrolery nie dostarczają.

### Sterowanie: jak profil trafia do gry

Assetto Corsa nie czyta sekcji `[CONTROLLERS]` z `controls.ini`. `JOY` to dla niej kolejny numer urządzenia w DirectInput na
danym komputerze, a numer zmienia się po podłączeniu innego sprzętu. Profil RaceCoach zapisuje więc identyfikator produktu
(drugie takie samo urządzenie: `{PGUID}#2`), a agent tuż przed startem gry wstawia aktualny numer. Urządzenie odłączone zostaje
nieprzypisane. Wartości, których profil nie ma, agent uzupełnia tymi, które pokazuje panel – brakujący klucz gra czyta jako 0.

Urządzenie USB wysyła pierwszy raport dopiero przy zmianie. Do tego czasu DirectInput podaje wartości domyślne, więc „Ustaw
(porusz osią)” traktuje pierwszy skok jako punkt wyjścia, a nie ruch.

## Katalog i sekcje toru

Jeśli tor ma linię AI w formacie v7:

```powershell
.venv\Scripts\python.exe -m racecoach_agent.track_export `
  --game-dir "C:\Steam\steamapps\common\assettocorsa" `
  --track ks_nurburgring --layout layout_gp_a `
  --name "Nürburgring GP" --sections 6 --output track.json
```

Parametry są przykładowe — użyj identyfikatorów folderów własnej instalacji.
W panelu **Scenariusze → Importuj tor** wczytaj JSON. Przed zapisaniem zmień nazwy i granice sekcji.
`start` i `end` są pozycjami 0–1, sekcje nie mogą się nakładać. Nowa wersja geometrii/sekcji ma
nowy `id`; pole `game_id` pozostaje identyfikatorem folderu AC. Wersję wyznacza hash pliku AI.

Eksport tworzy geometryczny zarys linii AI, a nie gwarantowaną linię wzorcową instruktora.
Granice pomiarowe należy sprawdzić względem `normalizedCarPosition` gry. Przy braku AI przygotuj
geometrię i JSON z zarejestrowanych współrzędnych lub innego zweryfikowanego źródła.
Pakiet obsługuje geometrię 2D i nie wymaga dołączania modeli KN5 do repozytorium.

## Zarządzany serwer sesji grupowych

Na komputerze centrali przygotuj **oddzielną instalację** serwera AC i poprawny bazowy
`cfg/server_cfg.ini`. RaceCoach ma wyłączne prawo zarządzania tą instalacją.
Nie używaj folderu serwera prowadzonego równocześnie przez inne narzędzie.

```powershell
$env:RACECOACH_SERVER_DIR = "C:\RaceCoachServer"
$env:RACECOACH_SERVER_EXECUTABLE = "C:\RaceCoachServer\acServer.exe"
$env:RACECOACH_SERVER_HOST = "192.168.1.10"
$env:RACECOACH_SERVER_PORT = "9600"
.\scripts\run.ps1 -BindAddress 0.0.0.0
```

Potrzebna jest zgodna zawartość na serwerze i klientach oraz dostępne porty AC TCP/UDP i HTTP
z konfiguracji serwera. Centrala tworzy konfigurację jednej sesji Practice, listę miejsc,
zadany tor, auto, porę dnia, przyczepność i pogodę początkową. Parametr temperatury toru
w konfiguracji serwera jest różnicą względem temperatury powietrza.

Konfiguracja jest kopiowana do folderu danych RaceCoach przed uruchomieniem i przywracana
przy normalnym zatrzymaniu procesu. Nie usuwa ani nie nadpisuje archiwalnych kopii.
Po awarii procesu centrali uruchom ją ponownie: przejmie serwer trwającej sesji (jazda i nagranie trwają dalej),
a serwer zakończonej sesji zamknie i przywróci jego pliki. Gdy port serwera zajmuje inny program, sesja grupowa
nie powstaje, a panel podaje numer portu. Klienci nadal potwierdzają rzeczywiście załadowane auto i tor.

Sesja grupowa jest wspólnym treningiem Practice albo wyścigiem. Wyścig na serwerze zawsze zaczyna się rozgrzewką
i rusza po kliknięciu **Start wyścigu** – także na `acServer.exe` (przez jego port wtyczek UDP, tylko lokalnie).
Po sygnale gra wraca do menu: kursant klika ikonę kierownicy i staje na polu startowym, a światła gasną po ok. 20 s.
Z włączonymi kwalifikacjami serwer dostaje także sekcję `QUALIFY` i po jej czasie sam przechodzi do wyścigu.
Wyścig ma `START_RULE=2`: auta nie są blokowane na polach, więc falstart jest możliwy, a gra karze go przejazdem przez aleję.
Na AssettoServer stanowiska dostają też skrypt `race-control.lua`, którym instruktor może zdjąć tę karę.
Kontrola Steam GUID i import oficjalnych wyników serwera są kolejnym rozszerzeniem.

### Serwer z panelu

**Stanowiska → Pakiety i serwer → Zainstaluj i włącz** pobiera AssettoServer w ustalonej wersji, sprawdza sumę kontrolną,
uruchamia go próbnie na portach 9600 i 8081 i dopiero wtedy włącza. Pliki leżą w `.local\live\assettoserver`. Przed sesją
każde stanowisko samo sprawdza, czy dosięga tych portów na centrali. Poniższa instalacja ręczna jest potrzebna tylko
wtedy, gdy chcesz użyć własnej kopii serwera.

### Deszcz w sesji grupowej: AssettoServer

`acServer.exe` od Kunos nie obsługuje deszczu, więc centrala odmawia z nim scenariusza deszczowego.
Deszcz na wspólnym serwerze działa z [AssettoServer](https://assettoserver.org) (serwer zgodny z AC,
z pogodą CSP WeatherFX). Centrala rozpoznaje go po nazwie pliku `AssettoServer.exe`
(albo `RACECOACH_SERVER_KIND=assettoserver`).

1. Pobierz `assetto-server-win-x64.zip` z wydań AssettoServer na GitHubie i rozpakuj do osobnego
   folderu, np. `C:\RaceCoachServer`.
2. Przygotuj `cfg\server_cfg.ini` i folder `content` z autami i torami ćwiczeń: w Content Managerze
   Serwer → preset → **Pack** (Windows, bez „Include executable”), rozpakuj paczkę do tego samego folderu.
   Uruchom raz `AssettoServer.exe`, żeby utworzył `cfg\extra_cfg.yml`, i zamknij go.
3. Uruchom centralę z tym folderem — `START-Admin.bat -AcServer "C:\RaceCoachServer"` (zapamiętywane)
   albo ręcznie przez zmienne `RACECOACH_SERVER_*` jak wyżej, z `RACECOACH_SERVER_EXECUTABLE=...\AssettoServer.exe`.
4. Zapora na komputerze centrali: TCP+UDP `RACECOACH_SERVER_PORT` (9600) i TCP `HTTP_PORT` (8081).
5. Na każdym stanowisku: CSP z włączonym WeatherFX (deszcz online wymaga wersji CSP z RainFX).

Na czas sesji centrala:

- zapisuje w `server_cfg.ini` typ pogody WeatherFX (`GRAPHICS=3_clear_type=7`, typ z intensywności deszczu)
  i losowe `ADMIN_PASSWORD` tej sesji;
- w `extra_cfg.yml` włącza `EnableWeatherFx: true` i `RconPort` (domyślnie `9610`, zmienna
  `RACECOACH_SERVER_RCON_PORT`; port jest używany tylko lokalnie i nie wymaga reguły w zaporze);
- po starcie serwera ustawia przez RCON dokładny deszcz, mokrość i wodę (`setrain`), tak samo jak
  w treningu indywidualnym: tor jest mokry od startu;
- dopisuje do `csp_extra_options.ini` skrypt CSP `weather-probe.lua` (tylko odczyt: deszcz, mokrość
  i woda, których używa gra, oraz stan RainFX) i – przy sesji bez kolizji – `no-collisions.lua`; oba
  stanowiska pobierają z centrali, więc centrala musi działać w sieci (`START-Admin.bat`);
- **Stanowiska → Zmień warunki** wysyła `setrain` do serwera; przejście jest rozkładane na kroki co 1 s.
  Dalej mokrość i kałuże zmieniają się według modelu AssettoServer (tor schnie lub nasiąka).

Start sesji grupowej jest możliwy dopiero, gdy proces serwera działa i potwierdził warunki startowe.
Przy zmianie podczas jazdy panel pokazuje osobno stan serwera i każdego stanowiska: „potwierdzono w grze”
dopiero wtedy, gdy skrypt odczytu na stanowisku raportuje wartości z serwera; brak RainFX albo brak
odczytu daje „niepewne”. Wszystkie cztery pliki konfiguracji serwera są przywracane po sesji. Agent
w sesji grupowej nie instaluje własnego kontrolera pogody.

## Ustawienia auta w scenariuszu

Scenariusz może wymusić na czas sesji parametry auta wpływające na jazdę. Brak ustawień
(„Zostaw ustawienia gry na stanowisku”) oznacza zachowanie jak dotąd: gra jedzie z tym, co ustawiono
na stanowisku, a serwer z wartościami z bazowego `server_cfg.ini`.

| Parametr | Jazda indywidualna (agent, `Documents\Assetto Corsa\cfg\assists.ini`) | Sesja grupowa (centrala, `server_cfg.ini`) |
| --- | --- | --- |
| Mieszanka opon (skrót z danych auta, np. `SM`) | **tylko sprawdzana** po starcie (lista mieszanek jest w zaszyfrowanym `data.acd`); kursant zmienia ją w garażu | wymuszana: `LEGAL_TYRES=<skrót>` |
| Tempo zużycia opon / paliwa (%) | `TYRE_WEAR`, `FUEL_RATE` jako mnożnik (300% → 3) | `TYRE_WEAR_RATE`, `FUEL_RATE` (procent) |
| Uszkodzenia (%) | `DAMAGE` (procent) | `DAMAGE_MULTIPLIER` (procent) |
| ABS, kontrola trakcji | `ABS`, `TRACTION_CONTROL`: 0 wył., 1 fabrycznie, 2 wł. | `ABS_ALLOWED`, `TC_ALLOWED`: 0 zabronione, 1 fabrycznie, 2 wymuszone |
| Kontrola stabilności (%), automatyczne sprzęgło, koce grzewcze | `STABILITY_CONTROL`, `AUTO_CLUTCH`, `TYRE_BLANKETS` | `STABILITY_ALLOWED`, `AUTOCLUTCH_ALLOWED`, `TYRE_BLANKETS_ALLOWED` |

Klucze i wartości jak w Content Managerze (AcTools `AssistsProperties`, preset serwera). Agent zapisuje
`assists.ini` także w sesji grupowej (serwer tylko dopuszcza lub zabrania asyst, włącza je klient),
zmienia wyłącznie powyższe klucze, robi kopię i przywraca plik po sesji (`--restore-config` też go obejmuje).
Po starcie agent odczytuje z pamięci gry (strona static: tempo zużycia, uszkodzenia, koce, stabilność,
sprzęgło; graphics: mieszanka; physics: poziom ABS/TC) i zapisuje w próbie `car_confirmation`:
`verified`, `mismatch` (lista rozbieżności, ostrzeżenie w Analizie) albo `unverified` (brak odczytu).

### Własne ustawienia auta kierowcy

Przy każdym uczestniku sesji (także w szablonie sesji i przy „Powtórz sesję”) można zastąpić ustawienia
scenariusza własnymi. Stanowisko dostaje scenariusz z ustawieniami swojego kierowcy
(`car_settings_by_station` w kopii scenariusza sesji), a Analiza porównuje ustawienia kierowcy, nie scenariusza.

| Tryb | Co może się różnić między kierowcami |
| --- | --- |
| Jazda indywidualna, wyścig wirtualny (bez serwera) | wszystko – każde stanowisko ma własny `assists.ini` |
| Wspólny serwer (sesja grupowa) | mieszanka opon i asysty: serwer dopuszcza sumę potrzeb (`LEGAL_TYRES` = suma mieszanek, `ABS_ALLOWED`/`TC_ALLOWED`=1 przy różnych ustawieniach, stabilność/sprzęgło/koce dozwolone, gdy ktoś ich potrzebuje), a stanowisko ustawia je kierowcy w `assists.ini`; **zużycie opon, paliwa i uszkodzenia są wspólne** dla serwera – sesja z różnymi wartościami jest odrzucana z podpowiedzią wyścigu wirtualnego |

Mieszanki nie da się wymusić pojedynczemu kierowcy na wspólnym serwerze (lista jest wspólna); agent
sprawdza po starcie, czy kierowca jedzie na swojej mieszance, i zgłasza rozbieżność (`mismatch`).

Ograniczenia: gra nie pozwala wyjechać na **już zużytych** oponach – wyższe tempo zużycia szybciej
doprowadza je do tego stanu w trakcie ćwiczenia. Paliwo na starcie i pełny setup wymagałyby pliku
setupu (`[TYRES] VALUE`, `[FUEL] VALUE`) i nie są jeszcze obsługiwane. Jednostki `DAMAGE`,
`FUEL_RATE` i `TYRE_WEAR` w `assists.ini` przyjęto za Content Managerem; potwierdza je odczyt z gry
przy pierwszym teście na stanowisku.

## ABS, kontrola trakcji i wezwanie do boksu w trakcie jazdy

Na karcie stanowiska z trwającą jazdą jest sekcja „Auto w trakcie jazdy”: bieżąca mieszanka, ABS i
kontrola trakcji (wartość z gry, 0 = wyłączone) z przyciskami Wyłącz / − / + oraz „Wezwij do boksu”.
Działa w jeździe indywidualnej, wyścigu wirtualnym i sesji grupowej – dla każdego kierowcy osobno, bez
restartu gry. Agent zgłasza tę możliwość jako `car.live`; starszy agent dostaje komunikat o aktualizacji.

**ABS/TC.** AC nie ma interfejsu do ustawiania poziomu z zewnątrz, więc agent naciska za kursanta te same
akcje co kierowca: sekcje `[ABSUP]`, `[ABSDN]`, `[TCUP]`, `[TCDN]` w `Documents\Assetto Corsa\cfg\controls.ini`
(`KEY` = kod klawisza Windows zapisany jak w Content Managerze, np. `0x7C`; `-1` = brak). Przed sesją
istniejące przypisania klawiatury zostają, a brakujące dostają F13–F16 (nie ma ich na zwykłych
klawiaturach); przyciski kierownicy (`JOY`/`BUTTON`) są nietknięte. Plik jest kopiowany do
`controls.ini.backup` i przywracany po sesji (także przez `--restore-config`). Brak `controls.ini` nie
blokuje jazdy – tylko sterowania asystami (panel podaje powód).

- Naciśnięcie (SendInput, kod klawisza i skankod) idzie tylko do aktywnego okna gry i tylko na spokojnym
  odcinku: przeciążenie boczne < 0,35 g bez hamowania przez 0,4 s albo postój. Po zmianie kursant słyszy
  zapowiedź („ABS zmniejszony.”), żeby inne zachowanie auta go nie zaskoczyło.
- Każde naciśnięcie jest sprawdzane odczytem `physics.abs`/`physics.tc`. „+”/„−” to jeden poziom (liczba
  poziomów zależy od auta, `electronics.ini` w `data.acd`), „Wyłącz” schodzi w dół do zera. Brak zmiany po
  dwóch naciśnięciach = „bez zmiany” (koniec skali, auto bez regulacji albo gra nie przyjęła klawisza);
  brak spokojnego odcinka przez 2 minuty = „nie wykonano”.
- Jeśli kursant sam zmieni poziom ustawiony przez instruktora, panel to pokazuje („Kursant zmienił na …”),
  a zmiana trafia do dziennika próby. Agent jej nie cofa – decyduje instruktor.
- Zmiana na żywo wymaga asysty **regulowanej**: przy ABS/TC „wył.” albo „wym.” w ustawieniach auta sesji
  (zablokowane w `assists.ini` i na serwerze) centrala odrzuca polecenie. W sesji grupowej serwer musi
  dopuszczać regulację (`ABS_ALLOWED`/`TC_ALLOWED` = 1, czyli „fabryczne” w ustawieniach auta).

**Wezwanie do boksu – obsługę robi agent.** Instruktor wybiera mieszankę z listy auta (oraz tankowanie,
naprawę, krótką uwagę). Kursant dostaje komunikat w nakładce, w aplikacji RaceCoach w grze i głosem
(„Zjedź do boksu na tym okrążeniu i zatrzymaj się na swoim stanowisku. Opony zmienimy automatycznie…”).
Agent śledzi etapy z pamięci gry: wezwany → w alei (`isInPitLane`) → postój (`isInPit` / prędkość ≈ 0).
Minięcie linii mety bez zjazdu daje przypomnienie, przejazd aleją bez postoju – prośbę o ponowny zjazd.

Po zatrzymaniu kursant **niczego nie wybiera**: AC nie pozwala zmienić opon z zewnątrz w trakcie jazdy,
więc agent przeładowuje grę z setupem RaceCoach (`Documents\Assetto Corsa\setups\<auto>\generic\racecoach_pit.ini`:
`[TYRES] VALUE` = indeks mieszanki, `[FUEL] VALUE` = obecne paliwo albo pełny bak przy tankowaniu; w `race.ini`
`[CAR_0] SETUP` i `_EXT_SETUP_FILENAME` jak w Content Managerze). Auto startuje w boksie (ok. 30–60 s),
przy okazji z nowym kompletem opon i bez uszkodzeń. Agent czeka na nowe pakiety gry (pamięć poprzedniego
procesu jest jeszcze otwarta), przywraca poziomy ABS/TC ustawione przez instruktora, mówi „Gotowe, możesz
wyjeżdżać”, a po wyjeździe porównuje mieszankę z gry z poleceniem („opony zgodne” / „INNA mieszanka”).
Próba trwa dalej (to samo nagranie, nowy odcinek jazdy). Setup jest usuwany po sesji (`--restore-config`).

Lista mieszanek przychodzi **z gry**: aplikacja Lua RaceCoach Ghost (CSP) co kilka sekund odczytuje mieszanki
załadowanego auta (`ac.getTyresName` / `ac.getTyresLongName`, indeks = `[TYRES] VALUE` setupu) i przekazuje je
agentowi przez pamięć współdzieloną (`AcTools.CSP.Limited.RaceCoachCar`); agent zapamiętuje je w
`compounds.json`, więc w kolejnych sesjach lista jest od razu. Zapasowo agent czyta rozpakowane
`content\cars\<auto>\data\tyres.ini` (indeks 0 = `[FRONT]`, n = `[FRONT_n]`; `data.acd` nie jest
odszyfrowywany). Bez listy panel pozwala wpisać skrót, a opony wybiera kursant w menu pit stopu. W sesji grupowej centrala
przyjmuje tylko mieszankę dozwoloną na serwerze (`LEGAL_TYRES`), a przeładowanie to ponowne dołączenie
stanowiska do serwera. Wezwanie można odwołać (poza samym przeładowaniem).

**Droga do boksu.** Linia alei serwisowej pochodzi z `ai/pit_lane.ai` toru. Plik zaczyna się jeszcze na torze
(od kilkudziesięciu do ponad tysiąca metrów przed zjazdem), dlatego agent liczy prawdziwy zjazd: pierwszy punkt,
w którym linia wychodzi poza krawędź jezdni zapisaną w `fast_lane.ai`. Od tego punktu jest liczona odległość
„BOKS → 350 m”, a minimapa pokazuje tylko aleję z podpisami **WJAZD** i **BOKS** (własne stanowisko).
W grze (CSP) aplikacja RaceCoach Ghost maluje na asfalcie żółte strzałki: dojazd z toru do alei i aleję
do stanowiska, które ma obrys na ziemi. Tak samo działa w sesji indywidualnej i grupowej. Tor bez osobnej alei
(np. tory do drag racingu) albo bez `pit_lane.ai` – zostaje komunikat bez strzałek.

**Ustawienia auta w boksie.** Z CSP gra podaje ustawienia, które udostępnia dane auto (ciśnienia opon, paliwo,
skrzydła, hamulce, zawieszenie…) razem z zakresami. Instruktor zmienia je w formularzu wezwania; agent zapisuje
w setupie także pozostałe, niezmieniane wartości, a po wczytaniu gry sprawdza odczytem, czy zmiany weszły.
Bez CSP zostają opony, tankowanie do pełna, litry paliwa i naprawa.

**Odcinki jazdy i analiza.** Zmiana mieszanki, ABS albo TC (przez instruktora albo kursanta) i postój w
boksie zaczynają nowy odcinek (`stint`); okrążenie, w którym coś się zmieniło, jest oznaczone jako
mieszane. W szczegółach próby lista okrążeń jest podzielona na odcinki z opisem auta, a nad nią jest
dziennik zmian (`car_events`). Analiza ostrzega, gdy porównywane okrążenie jest mieszane albo gdy
porównywane okrążenia jechano na innych ustawieniach.

## Duch i odtwarzanie przejazdu w grze (CSP)

Duch najlepszego przejazdu to półprzezroczysty model tego samego auta, które jechało wzorzec. Znika w alei, po wezwaniu
do boksu i tuż przy własnym aucie (nie zasłania widoku z kabiny).

**Odtwórz w grze** (Analiza → „Przejazd w Assetto Corsie”, instruktor i kursant dla własnych przejazdów): wolne
stanowisko z CSP uruchamia grę na tym samym torze i z tym samym autem, a auto samo przejeżdża zapisaną trasę – całą albo
jedno okrążenie. Kamery zmieniają się jak w filmie (kamery toru, za autem, z powietrza, z maski). Klawisze na stanowisku:
spacja – pauza, ←→ – 5 s, ↑↓ – tempo, C – kamera. Nagrania od tej wersji mają kierunek, pochylenie i przechył auta
z gry; starsze układają auto wzdłuż trasy. Odtwarzanie nie tworzy próby ani wyników. Zamyka je przycisk w panelu
albo zamknięcie gry.

Po aktualizacji centrali i agenta uruchom je ponownie razem: nowe pola nagrania odrzuci starsza centrala.

## Pogoda i CSP

Podstawowy adapter obsługuje lokalne pakiety pogody oraz godziny dzienne 08:00–18:00.
Sprawdza obecność pakietu w `content/weather`. Ustawia zerowy wiatr i wyłącza losową zmianę
przyczepności w generowanej konfiguracji. Bez CSP z WeatherFX warunki mają status `configuration_only`.

| Tryb | Kto steruje deszczem | Potwierdzenie |
| --- | --- | --- |
| Trening indywidualny | kontroler CSP `racecoach` instalowany przez agenta | odczyt z gry (`ac.getSim`) + stan RainFX |
| Wyścig wirtualny (grupa bez serwera) | ten sam kontroler na każdym stanowisku; zmiana trafia do wszystkich naraz | jak wyżej, osobno dla każdego stanowiska |
| Wspólny serwer (AssettoServer) | serwer przez RCON `setrain` | serwer: przyjęcie kroków; stanowiska: skrypt `weather-probe.lua` |
| Wspólny serwer Kunos | brak deszczu (scenariusz z deszczem jest odrzucany) | — |

Kontroler `racecoach` (wersja 2) potwierdza polecenie dopiero po przekazaniu warunków do gry, a co klatkę
raportuje deszcz, mokrość i wodę odczytane z gry oraz to, czy moduł RainFX jest aktywny. Stany zmiany:
`requested` → `transitioning` → `applied` (gra pokazuje cel) / `uncertain` (np. brak RainFX: deszcz tylko
wizualny) / `failed` (gra po przejściu pokazuje inne wartości) / `expired` (brak odpowiedzi stanowiska).
Próba zapisuje `conditions_confirmation`: `verified`, `uncertain` albo `unverified`.

Dla innych serwerów pozostaje kontrakt mostu pogodowego, który RaceCoach obsługuje jako klient:

- środowisko centrali: `RACECOACH_WEATHER_BRIDGE`, `RACECOACH_WEATHER_TOKEN`;
- żądanie: `POST <bridge>/weather`, nagłówek `Authorization: Bearer ...`;
- treść: `{"run_id":"...","rain":0.5,"wetness":0.5,"water":0.1}`;
- odpowiedź po rzeczywistym sprawdzeniu: `{"confirmed":true,...}`.

Brak mostu lub potwierdzenia daje odmowę i zapis w dzienniku. Demo jawnie symuluje potwierdzenie
polecenia pogodowego. Do odbioru potrzebne jest potwierdzenie fizyki deszczu (RainFX aktywny,
utrata przyczepności), a nie tylko wyglądu opadów – patrz [protokół odbioru](odbior-stanowisk.md).

## Awarie i lokalny bufor

Agent zapisuje porcje telemetrii i wyniki poleceń w SQLite pod `%LOCALAPPDATA%\RaceCoachAgent`.
Utrata sieci nie przerywa lokalnej gry. Porcje wracają w tej samej kolejności i z tym samym
identyfikatorem. Limit kolejki to 256 MiB; jego osiągnięcie przerywa nagranie i zgłasza błąd,
pozostawiając lokalną grę. Baza ani firmware nie zależą od pętli sieciowej.

Ponowne uruchomienie agenta nie powtarza rozpoczętych operacji. Wynik niepewnego polecenia
ma status `unknown`; timeout centrali zachowuje rezerwację stanowiska do uzgodnienia.
W panelu zleć zakończenie sesji i sprawdź potwierdzenie. Wymuszone zamknięcie nie jest
fizycznym zatrzymaniem awaryjnym — jego działanie musi pozostać lokalne.

Po awarii z pozostawioną kopią `race.ini` zamknij grę i przywróć konfigurację:

```powershell
.venv\Scripts\python.exe -m racecoach_agent `
  --server http://192.168.1.10:8000 --game-dir "C:\Steam\steamapps\common\assettocorsa" `
  --documents "C:\Users\kursant\Documents\Assetto Corsa" `
  --restore-config
```

Podaj ten sam `--documents` oraz, jeśli był zmieniony, ten sam `--data`, co przy nagrywaniu.
Przy zwykłym wyłączeniu agenta program kończy własny proces gry i przywraca konfigurację.
Nie zabija gry uruchomionej niezależnie przez użytkownika.
