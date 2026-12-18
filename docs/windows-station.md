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

Opcjonalnie: `--voice zofia|marek|system` (głos komunikatów; naturalny głos wymaga
`pip install -e "./agent[voice]"` i internetu – typowe frazy dla zakrętów toru agent nagrywa w tle
podczas ładowania gry, więc w trakcie jazdy nie czeka na sieć; bez sieci i pakietu czyta polski głos
Windows, a bez polskiego głosu komunikaty są pomijane) oraz `--screen` (otwiera ekran stanowiska
`http://127.0.0.1:31399/stanowisko` – przejazdy, analiza, układ nakładek, wspólna analiza z instruktorem).
`--game-dir` musi wskazywać folder z `content\cars` i `acs.exe` (np. biblioteka Steam na innym dysku).

Agent raportuje katalog aut i layoutów. Uruchomienie wymaga potwierdzenia zawartości, a następnie
tożsamości gry z pamięci współdzielonej: auto, tor i layout muszą odpowiadać scenariuszowi.
Nie przejmuje już działającego `acs.exe`. Równoległy launcher należy zamknąć.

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

Agent jest jedynym właścicielem COM/HID. Oryginalne GUI DD Control ani Configurator nie mogą
jednocześnie otwierać tej samej bazy. Lokalnym interfejsem przy działającym agencie jest panel RaceCoach.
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
W przypadku awarii procesu centrali sprawdź proces serwera i kopie w `server-backups` przed
ponownym użyciem instalacji. Klienci nadal potwierdzają rzeczywiście załadowane auto i tor.

Sesja grupowa jest wspólnym treningiem Practice. Formalne wyścigi, kwalifikacje, kontrola
Steam GUID i import oficjalnych wyników serwera są kolejnym rozszerzeniem.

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
3. Uruchom centralę z tym folderem — `START-RaceCoach.bat -Lan -AcServer "C:\RaceCoachServer"` (zapamiętywane)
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
  stanowiska pobierają z centrali, więc centrala musi działać z `-Lan`;
- **Stanowiska → Zmień warunki** wysyła `setrain` do serwera; przejście jest rozkładane na kroki co 1 s.
  Dalej mokrość i kałuże zmieniają się według modelu AssettoServer (tor schnie lub nasiąka).

Start sesji grupowej jest możliwy dopiero, gdy proces serwera działa i potwierdził warunki startowe.
Przy zmianie podczas jazdy panel pokazuje osobno stan serwera i każdego stanowiska: „potwierdzono w grze”
dopiero wtedy, gdy skrypt odczytu na stanowisku raportuje wartości z serwera; brak RainFX albo brak
odczytu daje „niepewne”. Wszystkie cztery pliki konfiguracji serwera są przywracane po sesji. Agent
w sesji grupowej nie instaluje własnego kontrolera pogody.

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
