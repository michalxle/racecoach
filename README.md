# RaceCoach

Lokalny system zarządzania stanowiskami **oryginalnego Assetto Corsa** i szkoleniem kierowców.
Wersja MVP: działająca aplikacja z trwałymi danymi, panelem i jawnym trybem demonstracyjnym.
Kod integracji gry i sprzętu wymaga odbioru na docelowych stanowiskach Windows.

> **Szybki start:** na komputerze instruktora dwuklik `START-Admin.bat` (centrala w sieci, port w zaporze
> na czas pracy), na każdym komputerze z Assetto Corsa dwuklik `START-Stanowisko.bat` (agent; za pierwszym
> razem token i adres IP centrali na `http://127.0.0.1:31399/stanowisko`). Na komputerze instruktora,
> na którym też się jeździ, uruchom oba. Szczegóły: [URUCHOMIENIE-LOKALNE.md](URUCHOMIENIE-LOKALNE.md).

## Uruchomienie na macOS / Linux

Wymagania: Python 3.11+ (zweryfikowany 3.12), Node 22.12+ lub 24/26, npm i Git.

```bash
./scripts/setup.sh
./scripts/run.sh --demo
```

Otwórz **http://127.0.0.1:8000**. Przycisk **Otwórz demonstrację** loguje na jawne konto
`instruktor@demo.local` / `Trening2026!`. Konta kursantów demo: `anna@demo.local`,
`piotr@demo.local`, `lena@demo.local`, z tym samym demonstracyjnym hasłem.

Demo ma dwa stanowiska, trzy konta kursantów, plany, syntetyczny tor i nagrania.
Próby działają w przyspieszonym czasie, mają oddzielne identyfikatory i przechodzą przez
ten sam protokół poleceń, archiwizacji i analizy co integracja rzeczywista.
Wszystkie dane demo są oznaczone; geometria nie przedstawia licencjonowanego toru AC.

Tryb rzeczywisty:

```bash
./scripts/run.sh
```

Przy pierwszym uruchomieniu tworzy konto `instruktor@local` z losowym hasłem zapisanym
w `.local/live/bootstrap.json`. Folder rzeczywistych danych jest oddzielony od demo.
Program odmówi otwarcia folderu danych oznaczonego innym trybem.

## Uruchomienie centrali na Windows

Zainstaluj Python 3.12, Node i Git. W PowerShell, z katalogu repozytorium:

```powershell
.\scripts\setup.ps1
.\scripts\run.ps1 -Demo
# Dla rzeczywistych stanowisk w sieci lokalnej:
.\scripts\run.ps1 -BindAddress 0.0.0.0
```

Na komputerach stanowisk używaj adresu LAN komputera centrali, np. `http://192.168.1.10:8000`.
Zezwól na ten port w regułach sieci prywatnej Windows. Do połączeń przez niezaufaną sieć
potrzebny jest własny reverse proxy HTTPS i `RACECOACH_SECURE_COOKIES=1`.

## Co działa

- Logowanie, sesje z ciasteczkiem HttpOnly, konta kursantów i kontrola dostępu.
- Kalendarz zajęć z zapisami, listą rezerwową i poczekalnią na stanowiskach; widok sali na telewizor (`/sala`).
- Rozmowa głosowa instruktora ze stanowiskiem lub grupą w obie strony, bez nagrywania.
- Indywidualne plany z kolejnością sesji, terminem, celem, kryteriami i statusem.
- Wersjonowane scenariusze: tor/layout, samochód, warunki, długość i opcjonalny profil DD. Edycja użytego
  scenariusza tworzy nową rewizję; historia przejazdów, rekordy i zaliczenia zostają przy starej wersji,
  a pozycje planów przechodzą na nową tylko po wyborze instruktora. Szybki przejazd bez zapisanego scenariusza.
- Rejestracja agenta z indywidualnym tokenem, heartbeat, stan gry i sprzętu.
- Indywidualne i grupowe realizacje: **przygotowanie → gotowość wszystkich → start**.
- Historia każdej próby, ręczne zaliczenie/powtórzenie i notatka instruktora.
- Kryteria zaliczenia z liczb (czas, powtarzalność, limit wyjazdów i kontaktów, strata do wzorca): kursant widzi je
  w trakcie jazdy, a instruktor dostaje podpowiedź i zalicza jednym kliknięciem.
- Podsumowanie zaraz po jeździe: trzy zakręty z największą stratą i cel na następną jazdę.
- Miniatury aut z gry zainstalowanej na komputerze centrali, z powiększeniem po kliknięciu.
- Ćwiczenie jednego zakrętu z oceną 1–5 po każdej próbie; auto wraca przed zakręt (CSP, jazda solo).
- Wykresy postępu kursanta: tempo, powtarzalność i incydenty, jeden punkt to jedna jazda.
- Zapis telemetrii w skompresowanych porcjach; ponowna wysyłka jest idempotentna.
- Mapa 2D, wersjonowane sekcje, dwie linie jazdy i zsynchronizowane wykresy.
- Czasy sekcji, lokalna delta, prędkości i punkt hamowania względem wzorca.
- Trwałe wskazanie okrążenia wzorcowego ćwiczenia; kursant widzi zatwierdzony wzorzec
  bez prywatnej historii i notatek innego kursanta.
- Eksport nagrania JSON; codzienne kopie danych i odtwarzanie z panelu.
- Adapter Windows: konfiguracja/start `acs.exe`, odczyt pamięci AC, lokalna kolejka offline.
- Adapter bazy DD: ponowne wykorzystanie sterowników OpenFFBoard / FFBeast z `wheel-control`.
- Generowanie konfiguracji i uruchamianie osobnej instalacji serwera AC do sesji grupowych.
- Kreator scenariusza z listami z wyszukiwaniem: auta, tory z wariantami i pogoda z gry stanowiska
  (nazwy z plików gry); mapa toru eksportowana automatycznie przez agenta.
- Trener na stanowisku (przeniesiony z SimTrainer): okrążenia z ważnością, delta na żywo do wzorca
  (wzorzec ćwiczenia → rekord kursanta → najlepsze w sesji), wskazówki po okrążeniu dla zakrętów.
- Nakładki w grze: okno nad grą (PySide6) albo aplikacje RaceCoach w AC (próba: Delta, Czasy i Minimapa rysowane przez grę, `-OverlayInGame`); układ ustawiany w panelu;
  ekran kierowcy (kiosk); wiadomości instruktora.
- Wyścig na liczbę okrążeń z klasyfikacją (na serwerze AC albo wirtualny), rankingi auto+tor,
  rekordy osobiste, postęp i osiągnięcia. Opis: [URUCHOMIENIE-LOKALNE.md](URUCHOMIENIE-LOKALNE.md).
- Prowadzenie sesji: jedno okno **Nowa sesja** (scenariusz albo szybki przejazd), start gry od razu po
  przygotowaniu, karta sesji z etapami, stanem każdego kursanta i powodem problemu, **Powtórz** dla
  zakończonej sesji, szablony składu (np. „Grupa wtorkowa”) i kolejka kursantów na stanowisku.
- Wyścig startujący na sygnał instruktora (odliczanie, a na serwerze AC start z pól) z pozycjami
  i stratami na żywo; incydenty (wyjazdy, kontakty) na mapie; powtórka sesji z suwakiem czasu;
  porównanie dwóch kursantów; raport PDF kursanta.
- Weekend wyścigowy: rozgrzewka, kwalifikacje i wyścig w jednej sesji serwera AC; propozycje kar (falstart,
  ścięcie toru, kontakt, brak obowiązkowego postoju) do zatwierdzenia jednym kliknięciem, kary własne i wynik
  z karami; w grze okienko z miejscem i różnicami oraz krótki komentarz głosowy.
- Powtórka przejazdu w grze z kokpitu, maski, zderzaka, zza auta i kamer przy torze; kamerę zmienia instruktor w panelu.
- Szybkie posadzenie czekającej grupy: system sam rozsadza osoby, a stanowiska pokazują ich nicki.
- W grze: duch najlepszego przejazdu jako auto na torze, strzałki do boksu na asfalcie i odtwarzanie przejazdów (CSP) i komunikaty głosowe
  (naturalny głos neuronowy Zofia/Marek, bez internetu syntezator Windows).
- **Pakiety stanowisk z panelu:** instalacja, naprawa i aktualizacja Custom Shaders Patch, nakładek, głosu i sterownika bazy DD
  na wybranym stanowisku albo na wszystkich, rozsyłanie wersji z deszczem, torów i aut z jednego pliku, instalacja AssettoServer na centrali oraz gotowość każdego stanowiska do sesji
  indywidualnej i grupowej. Opis: [URUCHOMIENIE-LOKALNE.md](URUCHOMIENIE-LOKALNE.md#pakiety-stanowisk-i-gotowość).
- **Konfiguracje stanowisk:** jeden nazwany zestaw sterowania i ustawień bazy DD dla wielu stanowisk. Ustawienia kursanta są
  pamiętane osobno dla każdego modelu kierownicy i pedałów.
- **Instruktor na stanowisku:** loguje się tak jak kursant, jedzie bez próśb o zgodę i udostępnia swoje okrążenia wybranym
  kursantom, a kursant wybiera, z czym porównuje następną jazdę.
- **Ekran stanowiska** (`http://127.0.0.1:31399/stanowisko` na komputerze stanowiska): przejazdy osoby
  przy stanowisku, analiza, układ nakładek pod siebie oraz **wspólna analiza z instruktorem** – instruktor
  w Analizie wybiera „Pokaż na stanowisku”, obie strony widzą i zmieniają ten sam przejazd, sekcję i kursor.

Panel odświeża podgląd co 1,5 s, a agent komunikuje się z centralą przez HTTP co około sekundę.
Osobny wątek agenta odczytuje grę do 100 razy/s i zapisuje tylko nowe pakiety fizyki.
To odczyt zależny od gry, nie gwarancja 100 nowych próbek każdego kanału.

## Przebieg zajęć

1. **Kursanci:** dodaj konto i początkowe hasło.
2. **Scenariusze:** zaimportuj pakiet toru i dodaj ćwiczenie. Każda zmiana warunków
   powinna tworzyć nowy scenariusz; historia przechowuje własną migawkę.
3. **Plany szkolenia:** utwórz plan osoby i dodaj konkretne sesje.
4. **Stanowiska → Nowa sesja:** wybierz scenariusz (albo szybki przejazd), osoby, stanowiska i zgodne
   pozycje ich planów. Domyślnie gra uruchamia się sama, gdy wszystkie stanowiska są gotowe.
   Na zajęciach solo (**Pulpit → Nowe zajęcia**) każdy jedzie swój plan na ten dzień albo kolejkę treningów
   wybraną przez instruktora; między treningami stanowisko odlicza 60 s.
5. Karta sesji pokazuje etap (przygotowanie → gotowe → jazda → koniec), stan każdego kursanta
   i powód ewentualnego problemu. „Zakończ jazdę” zamyka grę i zapisuje przejazd.
6. Po przejeździe wybierz **Analiza**, okrążenie i wzorzec, a następnie sekcję toru. „Pokaż na
   stanowisku” otwiera wspólną analizę na ekranie stanowiska kursanta.
7. Zapisz ocenę i decyzję o zaliczeniu albo ponowieniu. Próby nie są nadpisywane.

Instrukcja stanowiska i granice obecnych adapterów: [Windows i Assetto Corsa](docs/windows-station.md).

## Pierwsza integracja z rzeczywistym stanowiskiem

Poniższa procedura dotyczy oryginalnego **Assetto Corsa 64-bit**, nie ACC ani AC EVO.
Samo uruchomienie gry na stanowisku nie łączy jej z panelem: potrzebny jest agent RaceCoach,
a sesję uruchamia instruktor z panelu. Content Manager nie jest wymagany; podczas tej próby
nie uruchamiaj z niego równolegle gry. Najpierw sprawdź jedną stację i suchy trening indywidualny.

### 1. Przygotuj komputery i zawartość

- **Centrala:** komputer instruktora z Pythonem 3.12, Node 22.12+ oraz Git. Może działać na
  Windows, macOS lub Linux; zarządzany serwer grupowy musi mieć zgodny plik wykonywalny dla systemu.
- **Stanowisko:** Windows, Python 3.12, Git, Steam, zainstalowane AC i wymagane samochody/tory.
  Node nie jest potrzebny do samego agenta. Uruchom wcześniej lokalny przejazd i skonfiguruj
  w grze kierownicę, pedały i przyciski, następnie zamknij grę. Steam pozostaw uruchomiony.
- Komputery muszą mieć połączenie sieciowe ze stałym adresem centrali lub stałą nazwą DNS.
  Przykłady poniżej używają `192.168.1.10`; zastąp go rzeczywistym adresem centrali.
- Na obu komputerach pobierz to samo wydanie RaceCoach. Po otrzymaniu adresu repozytorium:

  ```powershell
  git clone ADRES_REPOZYTORIUM racecoach
  cd racecoach
  git rev-parse --short HEAD
  ```

Repozytorium RaceCoach **nie zawiera** gry, samochodów, torów, CSP ani źródeł `wheel-control`.
CSP i sterownik bazy instaluje panel (**Przygotuj stanowisko**). Możesz też skopiować projekt `wheel-control` ręcznie,
np. do `C:\sim_soft\wheel-control`. Musi zawierać plik `ddcontrol\core.py` i sterownik danej bazy.
Do pierwszej próby samej gry i telemetrii możesz pominąć zdalne sterowanie DD.

### 2. Uruchom centralę bez demonstracji

Na Windows, w katalogu RaceCoach:

```powershell
.\scripts\setup.ps1
.\scripts\run.ps1 -BindAddress 0.0.0.0
```

Na macOS/Linux:

```bash
./scripts/setup.sh
./scripts/run.sh --host 0.0.0.0
```

Nie dodawaj `-Demo` ani `--demo`. Zaloguj się do `http://192.168.1.10:8000` kontem
`instruktor@local`, używając hasła z `.local/live/bootstrap.json` na centrali. Nie używaj kont demo.
Domyślnie dane i nagrania trafią do `.local/live/`. Przy własnym `RACECOACH_DATA` sprawdź wybrany
folder. Plik `.env.example` jest wzorem; aplikacja nie wczytuje automatycznie pliku `.env`.

Udostępnij port TCP 8000 centrali w zaporze dla właściwej sieci prywatnej. Na stanowisku sprawdź:

```powershell
Invoke-RestMethod http://192.168.1.10:8000/api/health
Invoke-RestMethod http://192.168.1.10:8000/api/meta
```

Oczekiwane wyniki to `status: ok` oraz `demo: False`. Adres `127.0.0.1` na stanowisku wskazywałby
samo stanowisko, nie centralę. Zostaw proces centrali uruchomiony przez całą próbę.

### 3. Zarejestruj i uruchom agenta Windows

Na stanowisku, w katalogu sklonowanego RaceCoach:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e "./agent[hardware]"
```

W panelu wybierz **Stanowiska → Zarejestruj agenta**, nadaj nazwę i zapisz jednorazowo
wyświetlony token. Dla każdego stanowiska utwórz osobną rejestrację i osobny token.
W tej samej konsoli PowerShell na stanowisku uruchom:

```powershell
$env:RACECOACH_AGENT_TOKEN = "TOKEN_TEGO_STANOWISKA"
.venv\Scripts\python.exe -m racecoach_agent `
  --server http://192.168.1.10:8000 `
  --game-dir "C:\Program Files (x86)\Steam\steamapps\common\assettocorsa" `
  --documents "C:\Users\kursant\Documents\Assetto Corsa"
```

Zmień obie ścieżki na rzeczywiste. `--documents` musi wskazywać dokumenty użytkownika Windows,
który uruchamia Steam i grę, także przy przekierowaniu do OneDrive. Token ustawiony w tej konsoli
obowiązuje tylko do jej zamknięcia; nie zapisuj go w repozytorium. Pozostaw agenta uruchomionego.
W panelu stanowisko powinno przejść online i zgłosić stan gry oraz katalog zawartości.

Do włączenia obsługiwanej bazy zatrzymaj agenta przez Ctrl+C i uruchom go ponownie z dodatkowymi
argumentami poniżej, zachowując `--server`, `--game-dir` oraz `--documents` z poprzedniego polecenia:

```powershell
.venv\Scripts\python.exe -m racecoach_agent `
  --server http://192.168.1.10:8000 `
  --game-dir "C:\Program Files (x86)\Steam\steamapps\common\assettocorsa" `
  --documents "C:\Users\kursant\Documents\Assetto Corsa" `
  --hardware openffboard `
  --ddcontrol "C:\sim_soft\wheel-control" `
  --max-strength 25
```

Dla FFBeast użyj `--hardware ffbeast`. DD Control może działać obok agenta (OpenFFBoard); zamknij tylko
OpenFFBoard Configurator, który wymaga wyłącznego dostępu do portu COM. W panelu sprawdź połączenie bazy, rzeczywisty zakres i siłę oraz
odczyty kontrolerów. Na bezczynnym stanowisku sprawdź zmianę profilu i jego odczyt zwrotny.
Przykładowe `25` jest limitem suwaka w procentach, nie limitem momentu w Nm; dobierz go do
lokalnie zatwierdzonej konfiguracji. Przed jazdą sprawdź lokalne ograniczenia prądu i zatrzymanie
awaryjne. Panel nie zastępuje fizycznego zatrzymania awaryjnego.

### 4. Dodaj rzeczywisty tor i scenariusz

Na stanowisku wyeksportuj geometrię z własnego pliku `ai/fast_lane.ai` w formacie v7:

```powershell
.venv\Scripts\python.exe -m racecoach_agent.track_export `
  --game-dir "C:\Program Files (x86)\Steam\steamapps\common\assettocorsa" `
  --track ID_FOLDERU_TORU --layout ID_FOLDERU_LAYOUTU `
  --name "Tor testowy" --sections 6 --output track.json
```

Podstaw rzeczywiste nazwy folderów z `content\tracks`. Jeśli tor nie ma osobnego layoutu,
pomiń cały argument `--layout`. Przenieś `track.json` na komputer z panelem i w **Scenariusze →
Importuj tor** wprowadź jego zawartość. Przed importem sprawdź nazwy oraz granice sekcji w JSON:
eksporter dzieli tor na równe odcinki postępu, nie rozpoznaje zakrętów. Dokładny format i sposób
wersjonowania opisuje [instrukcja toru](docs/windows-station.md#katalog-i-sekcje-toru).
Bez obsługiwanej linii AI potrzebny jest ręcznie przygotowany pakiet ze zweryfikowaną geometrią.

Dodaj scenariusz z zaimportowanym torem, właściwym layoutem i identyfikatorem auta z
`content\cars`. Na początek ustaw tryb indywidualny, godzinę 12:00, deszcz 0 i identyfikator
istniejącej pogody z `content\weather` (np. `3_clear`, jeśli jest zainstalowana). Wybierz czas
wystarczający na co najmniej dwa pełne okrążenia. Profil DD pozostaw bez zmiany albo wskaż
profil obsługiwany przez bazę, mieszczący się w lokalnym limicie agenta.

### 5. Przeprowadź i oceń próbę

1. W **Kursanci** dodaj rzeczywiste konto testowe. Utwórz plan szkolenia tej osoby i pozycję
   planu z tym scenariuszem, celem oraz kryteriami zaliczenia.
2. W **Stanowiska** przygotuj sesję, przypisując kursanta, stanowisko i właściwą pozycję planu.
   AC musi być zamknięte. Agent sprawdzi zawartość i ewentualny profil DD; poczekaj na gotowość.
3. Wybierz **Start** w panelu. Agent powinien uruchomić `acs.exe`; po załadowaniu potwierdzi
   auto, tor i layout odczytane z gry. Samo przyjęcie polecenia nie potwierdza załadowania sesji.
4. Sprawdź, czy podgląd zmienia prędkość, gaz, hamulec i skręt zgodnie z jazdą. Przejedź co
   najmniej dwa pełne okrążenia od startu do mety. Wyjazd z boksu jest niepełnym okrążeniem;
   przerwane nagranie nie nadaje się do pełnego porównania sekcji.
5. Wybierz **Zakończ**, poczekaj na potwierdzenie agenta i wysłanie danych. Sprawdź zamknięcie
   gry, przywrócenie konfiguracji i zapis próby przy właściwym kursancie oraz pozycji planu.
6. W **Analiza** wybierz pełne okrążenie. Porównaj czas z grą, położenie linii jazdy na mapie,
   moment przejścia granic sekcji, prędkość, gaz, hamulec i skręt. Zapisz zauważone odchylenia.
7. Powtórz ten sam scenariusz. Porównaj nowe okrążenie z wcześniejszym, sprawdź deltę i czasy
   sekcji. Wskaż zatwierdzone okrążenie wzorcowe ćwiczenia; AI eksportuje zarys toru, a wzorzec
   jazdy pochodzi z rzeczywistego nagrania instruktora lub kursanta.
8. Zapisz notatkę oraz zaliczenie/powtórzenie. Zaloguj się osobno jako kursant i sprawdź dostęp
   do własnego planu, prób i zatwierdzonego wzorca.

Odbiór jednej stacji jest zakończony dopiero po potwierdzeniu tych punktów na fizycznym zestawie.
Zapisz wersję RaceCoach (`git rev-parse HEAD`), Windows, AC/CSP, firmware, model bazy, tor/layout,
auto, ustawienia i wynik próby. Lista pozostałych testów: [odbiór MVP](docs/validation.md).

### 6. Sprawdź tryb grupowy i odzyskiwanie połączenia

Po odbiorze jednej stacji skonfiguruj [osobną instalację serwera AC](docs/windows-station.md#zarządzany-serwer-sesji-grupowych)
i zmienne `RACECOACH_SERVER_DIR`, `RACECOACH_SERVER_EXECUTABLE`, `RACECOACH_SERVER_HOST`,
`RACECOACH_SERVER_PORT` **przed uruchomieniem centrali**. Uruchom drugiego agenta z osobnym tokenem.
Zapewnij zgodną zawartość i dostęp do portów TCP/UDP oraz HTTP serwera zgodnie z jego konfiguracją.
Przygotuj sesję grupową, zaczekaj na gotowość wszystkich i sprawdź wspólną jazdę Practice oraz
oddzielne nagrania i wyniki kursantów. Sam panel na porcie 8000 nie zastępuje serwera gry.

W kontrolowanej próbie odłącz sieć stanowiska i połącz ponownie: lokalna gra powinna działać,
panel pokazać brak aktualnego połączenia, a agent dosłać nagranie z kolejki po powrocie sieci.
Sprawdź również odłączenie USB i restart agenta zgodnie z [procedurą awaryjną](docs/windows-station.md#awarie-i-lokalny-bufor).
Stan `unknown` wymaga sprawdzenia lokalnego procesu i konfiguracji, zanim zwolnisz stanowisko.

### Zakres integracji i diagnoza

| Objaw / funkcja | Co sprawdzić lub czego wymaga |
| --- | --- |
| Stanowisko offline | Proces agenta, adres centrali, port/zapora, token właściwego stanowiska; najpierw `/api/health`. |
| Odmowa przygotowania | Dziennik poleceń: zamknij AC, sprawdź identyfikatory auta/toru/layoutu, pogodę oraz profil DD. |
| Brak telemetrii po starcie | Potwierdzenie załadowania gry, AC 64-bit, ten sam użytkownik Steam/agenta i poprawny folder dokumentów. |
| Nieaktywna zmiana profilu / brak bazy | Agent z `--hardware`, osobny `wheel-control`, zależności `[hardware]`, połączenie USB. Port COM mogą dzielić tylko agent i DD Control w wersji ze wspólnym połączeniem. |
| Brak porównania lub błędna mapa | Pełne okrążenia bez luk, zgodny tor/layout i wersja geometrii, poprawne granice sekcji względem postępu gry. |
| Zwykła pogoda i pora dnia | Adapter generuje konfigurację początkową; zakres 08:00–18:00. Bez CSP warunki mają status `configuration_only` (gra ich nie potwierdza odczytem). |
| Deszcz / zmiana pogody podczas jazdy | Trening indywidualny: CSP z włączonym WeatherFX na stanowisku — agent instaluje kontroler `racecoach` i zmienia deszcz, mokrość i wodę z potwierdzeniem z gry ([szczegóły](URUCHOMIENIE-LOKALNE.md#co-system-potrafi)). Sesja grupowa: AssettoServer z CSP WeatherFX — start w deszczu i zmiana warunków przez RCON ([instrukcja](docs/windows-station.md#deszcz-w-sesji-grupowej-assettoserver)); wyścig wirtualny: kontroler na każdym stanowisku. Bez CSP agent odmawia startu scenariusza z deszczem. |
| Pedały i kierownica ESP32 | Odczyt osi/przycisków przez WinMM; zdalny zapis parametrów firmware wymaga dodatkowego protokołu i implementacji. |

Testy automatyczne zastępują proces gry i urządzenia obiektami testowymi. **Nie potwierdzają
jeszcze działania na docelowym Windows i fizycznym sprzęcie**; powyższa procedura służy temu odbiorowi.

## Dane i kopie

Domyślne dane demo: `.local/racecoach.sqlite3`. Dane rzeczywiste: `.local/live/racecoach.sqlite3`.
`--data /ścieżka` lub zmienna `RACECOACH_DATA` wybiera inny folder. Dane, tokeny, hasła,
logi i środowiska robocze są wykluczone z Git.

```bash
.venv/bin/python -m racecoach.backup --data .local/live --output .local/backups/szkolenie.sqlite3
```

Centrala sama robi kopię raz dziennie i przed pierwszym uruchomieniem po aktualizacji; w panelu (**Więcej → Integracje
i dziennik → Kopie danych**) zrobisz ją na żądanie, pobierzesz i odtworzysz. Powyższe polecenie służy skryptom.

Kopia zawiera dane kursantów i hashe kont.
Nie kopiuj samego głównego pliku SQLite w czasie pracy — aktualne dane mogą być w WAL.

## Testy i rozwój

```bash
./scripts/test.sh
# lub osobno:
.venv/bin/python -m pytest backend/tests -q
npm --prefix frontend test
npm --prefix frontend run build
```

Do pracy nad panelem uruchom backend na porcie 8000 i `npm --prefix frontend run dev`.
Vite działa na `http://127.0.0.1:5173` i przekazuje `/api` do centrali.
Strona developerska `/qa/responsive.html` pozwala sprawdzić ten sam panel w 320/375/768/1024 px;
nie wchodzi do kompilacji produkcyjnej.

Dokumentacja endpointów: `/docs` na serwerze. Historia etapów: `git log --oneline`.

## Publikacja repozytorium

Projekt ma historię etapów na gałęzi `main`. Jeśli kopia lokalna nie ma jeszcze zdalnego repozytorium,
utwórz puste repozytorium w swoim hostingu Git (bez inicjalizacji README/licencji) i użyj jego adresu:

```bash
git remote -v
git remote add origin ADRES_REPOZYTORIUM
git push -u origin main
```

Wymagane są uprawnienia zapisu i uwierzytelnienie SSH lub HTTPS hostingu. Jeśli `origin` już
istnieje, zweryfikuj jego adres przed wysyłką; nie dodawaj go ponownie. Jeżeli zdalne repozytorium
ma własne commity, najpierw porównaj historie i uzgodnij ich połączenie — nie używaj `--force`.
Przy kolejnych aktualizacjach wystarczy `git push`. `.local/`, tokeny i nagrania nie są publikowane.

## Architektura i status

```
frontend/                React + TypeScript + Vite
backend/racecoach/       FastAPI, SQLite WAL, konta, sesje i analiza
agent/racecoach_agent/   Windows, shared memory, launcher, USB, kolejka offline
backend/tests/          Testy domeny i protokołu, adapterów i odzyskiwania stanu
frontend/tests/         Testy prezentacji czasu i obsługi błędów HTTP
docs/                   Założenia, analiza wykonalności, instrukcje i odbiór
```

MVP używa jednej bazy SQLite i odpytywania HTTP, co upraszcza lokalne uruchomienie i odzyskiwanie
połączenia. Docelowe PostgreSQL, WebSocket i większą skalę można dołożyć za istniejącymi kontraktami.
Lista w panelu pokazuje maksymalnie 200 ostatnich prób, a dziennik 100 ostatnich poleceń;
zapisane dane pozostają w bazie.

**Przed odbiorem na sprzęcie:** [status weryfikacji](docs/validation.md) i
[protokół odbioru na stanowiskach](docs/odbior-stanowisk.md). Deszcz i zmiany pogody są zaimplementowane
(kontroler CSP na stanowisku, AssettoServer w grupie), ale fizyka deszczu wymaga potwierdzenia w grze
z aktywnym RainFX. Zapis konfiguracji firmware pedałów i kierownicy ESP32 nie jest zaimplementowany.
Agent odrzuca nieobsługiwany scenariusz zamiast zgłaszać pozorny sukces.

Dokumenty [planu](docs/plan-systemu-szkoleniowego.md) i [analizy wykonalności](docs/analiza-integracji-assetto-corsa.md)
zachowują kontekst ustaleń sprzed implementacji; bieżący status opisuje ten README.
