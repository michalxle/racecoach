# Kontrakt centrala–agent v1

Agent inicjuje połączenia HTTP. Token Bearer stanowiska jest oddzielny od ciasteczka
sesji instruktora; w centrali przechowywany jest hash. Każdy komputer otrzymuje własny token.

## Podstawowe endpointy

| Endpoint | Przeznaczenie |
| --- | --- |
| `POST /api/stations` | Instruktor rejestruje stanowisko; token zwracany jeden raz |
| `POST /api/agent/heartbeat` | Wersja, stan gry, sprzęt, możliwości, katalog, aktywna próba i podgląd |
| `GET /api/agent/commands` | Polecenia tego stanowiska w kolejności utworzenia |
| `POST /api/agent/commands/{id}/result` | Przyjęcie/wykonywanie albo terminalny wynik operacji |
| `POST /api/agent/attempts/{id}/telemetry` | Porcja próbek z trwałym identyfikatorem |
| `POST /api/agent/attempts/{id}/finish` | Potwierdzone zakończenie własnej próby |

Pełny schemat walidacji: OpenAPI `/docs` oraz `backend/racecoach/models.py`.

## Sterowanie i potwierdzenia

Polecenie ma `id`, `station_id`, `kind`, `payload`, `created`, `expires` i `status`.
Payload uruchomienia zawiera `run_id`, `attempt_id` oraz migawkę scenariusza.

Obsługiwane operacje: `prepare_session`, `start_session`, `stop_session`, `hardware_profile`,
`set_weather`, `message`, `export_track`, `race_start` (sygnał startu: `go_at` w czasie centrali,
`countdown`; agent przelicza go na swój zegar z różnicy `server_time` w odpowiedzi heartbeat). Wynik `set_weather` ma `state` (`transitioning`, `applied`,
`uncertain`, `failed`) i odczyt z gry `sim`; `confirmed:true` tylko przy `applied`. Dalszy przebieg
zmiany agent raportuje w heartbeat (`weather`), a centrala zapisuje go w `weather_changes`.
Zdarzenie okrążenia ma `outlap` dla wyjazdu z boksu na początku sesji (nie liczy się do wyścigu).
`stage` okrążenia to `practice`, `qualify` albo `race`, a fakt `stop` oznacza postój w boksie na okrążeniu wyścigu.
Przygotowanie ma zwrócić `verified:true`. Gdy wymagany jest profil sprzętu, potrzebny jest
potwierdzony odczyt. Start ma zwrócić `actual` z oczekiwanym `track_id`, `layout`, `car`
i jawnym `simulated`. Niezgodność powoduje odmowę przyjęcia sukcesu.

Statusy poleceń: `queued`, `accepted`, `running`, `succeeded`, `failed`, `rejected`,
`unknown`, `expired`. Powtórzony taki sam wynik jest idempotentny; zmiana terminalnego wyniku
lub danych powtórzenia jest odrzucana. Polecenia są trwale zapisywane lokalnie przed skutkiem ubocznym.

Wygaśnięcia kontroluje centrala również przy nieobecnym agencie. Próba i sesja trafiają
do `attention`, a rezerwacja pozostaje aktywna. Spóźnione potwierdzenie startu nie przywraca
anulowanej sesji. Operator musi doprowadzić do potwierdzonego zatrzymania/uzgodnienia.

Stan połączenia, gry i bazy to osobne informacje. Offline oznacza brak heartbeat dłuższy niż 12 s.
Zlecenie startu wymaga gotowości wszystkich uczestników i aktualnego połączenia.

Sesja z `auto_start` (kolejka stanowiska, opcja „Uruchom grę od razu”) zleca `start_session` sama,
gdy wszystkie stanowiska potwierdzą przygotowanie. `/api/runs` podaje przy trwającej sesji `issues`:
ostatnie nieudane polecenie każdego stanowiska z powodem.

## Incydenty i ekran stanowiska

`POST /api/agent/attempts/{id}/incidents` – `{incidents: [{kind: offtrack|contact_car|contact_wall, lap_no,
progress, x, z, speed, other, t, race_lap, at}]}`; `t` na zegarze próbek telemetrii, ponowna wysyłka nie duplikuje wpisu.
`at` to chwila zdarzenia w czasie centrali, `race_lap` numer okrążenia wyścigu (brak = poza wyścigiem), a `other` nazwa
drugiego kierowcy z gry (gdy jest CSP).

## Wyścig i kary

Scenariusz ma `qualify_min` i `required_stop`; chwile startu etapów to `qualify_started_at` i `race_started_at`.
Etap stanowisko podaje w heartbeat (`coach.race.stage`), bo serwer gry sam przechodzi z kwalifikacji do wyścigu.
Odpowiedź heartbeat ma `race`: etap, miejsce, liczbę kierowców, sąsiadów z różnicą w sekundach i zatwierdzone kary.

- `POST /api/runs/{id}/qualify/start` – kwalifikacje; `POST /api/runs/{id}/race/start` – wyścig, także przed końcem kwalifikacji.
- `POST /api/agent/attempts/{id}/race-events` – `{events: [{kind: jump_start|cut, lap, at, progress, gain_ms}]}`;
  ponowna wysyłka nie tworzy drugiej propozycji. Kontakt i brak postoju centrala rozpoznaje sama.
- `POST /api/runs/{id}/penalties` – kara instruktora `{attempt_id, seconds, reason, lap}`.
- `POST /api/penalties/{id}` – decyzja `{status: approved|rejected, seconds, attempt_id}`, także po wyścigu.

- `POST /api/attempts/{id}/game-penalty/clear` – zdjęcie kary nałożonej przez grę (polecenie `clear_game_penalty`). Kary gry są w
  heartbeat: `coach.race.game_penalty` = `{type: pits|drive|slow|black, param, liftable}`. Na serwerze gra pozwala je zdjąć tylko
  skryptowi od AssettoServer (`/api/ac/race-control.lua`); wynik potwierdza odczyt z gry.

Kanał zdarzeń aplikacji Lua: od wersji 2 nazwy drugiego kierowcy (`char name[8][48]`) i rodzaj 4 (ruszenie przed startem),
od wersji 3 kara nałożona przez grę. Agent czyta też starsze wersje.

## Powtórka w grze i odłączanie stanowiska

Heartbeat ma `replay` z odtwarzanym przejazdem; `cameras: true` oznacza, że stanowisko przyjmuje polecenie `replay_camera`
(`POST /api/stations/{id}/replay/camera`, `{view: cockpit|bonnet|bumper|chase|track|air|film}`).

`POST /api/stations/{id}/disconnect`: włączone stanowisko dostaje polecenie `disconnect`, odsyła wynik i kolejkę, po czym kasuje
adres i token; wyłączonemu centrala unieważnia token. Na stanowisku to samo robi `DELETE /api/local/connection`.

Ekran stanowiska korzysta z tokenu stanowiska przez agenta (`/api/agent/station/data`,
`/api/agent/station/attempts/{id}/{laps|analysis|incidents|coach|export}`, `/api/agent/station/overlay`).
Stanowisko widzi przejazdy z tego stanowiska, wzorce ćwiczeń i przejazdy pokazane we wspólnej analizie.
Wspólna analiza: `GET/POST /api/stations/{id}/review` (instruktor, także `active`) i
Ekran stanowiska: pod `/api/agent/station` są funkcje bez logowania (`stations/{id}/controls…`, `replay/…`) oraz `login`, `logout`
i `activity`. Po zalogowaniu kursanta centrala przyjmuje od stanowiska także zwykłe adresy panelu (`/api/plans`, `/api/ride`,
`/api/trainees/{id}/…`) na jego prawach; bez logowania odpowiada 401. Listę dozwolonych adresów ma agent
(`overlay/server.py`). Bazę DD kursant zmienia tylko w czasie zgody (403 poza nim);
wydaje ją instruktor: `POST /api/trainees/{id}/wheel-access/grant|reject|revoke`.

`GET/POST /api/agent/station/review` (stanowisko, bez zmiany `active`); stan ma licznik `v` i autora `by`.

## Treningi osób i kolejka (zajęcia solo)

- `POST /api/classes` i `POST /api/classes/group` przyjmują `trainings: {trainee_id: [Training]}`. `Training` ma dokładnie
  jedno z: `plan_item_id`, `exercise_id`, `quick` (`{track_id, layout, car, conditions, duration, …}` jak szybki przejazd).
  Bez wpisu osoba jedzie otwarte pozycje swojego planu z dnia zajęć (bez sesji grupowych).
- `GET /api/classes` – przy członku zajęć solo pole `training`: `{auto, items: [{id, title, status, source, blocked…}],
  state: idle|running|break|paused|stopped, left_s, note}`. Status pozycji: `waiting`, `running`, `done`, `cut`,
  `failed`, `skipped`.
- `PUT /api/classes/{id}/members/{trainee_id}/trainings` – `{trainings: [...]}` albo `{auto: true}` (powrót do planu dnia;
  409, gdy kolejka już ruszyła). Zmienia tylko czekające pozycje.
- `POST /api/classes/{id}/members/{trainee_id}/queue` – `{action: start|pause|resume|skip|stop}` (instruktor).
  `POST /api/ride/queue` – kursant: `start|pause|resume`. `GET /api/ride` ma pole `queue` (to samo co `training` plus
  `class_id`, `title`).
- `POST /api/classes/{id}/start` bez `exercise_id` (zajęcia solo) startuje każdemu przypisanemu następny trening.
- Po zakończonej jeździe pozycja planu dostaje `done` („Zrealizowany, do oceny”), a skończona wcześniej przez kursanta
  (`completed` z pustą notatką, „Zakończone przez kursanta” lub „Gra zakończona”) `cut`. `passed` i `done` zostają.
  `interrupted` przywraca stan sprzed jazdy. Zatrzymanie przez kursanta przed wyjazdem na tor (`interrupted`, „Zakończono
  przed wyjazdem na tor”) też prowadzi kolejkę dalej.
- Gdy czas sesji minął, a kursant sam zakończy dokańczane okrążenie (przycisk, wyjście z gry, ekran stanowiska), agent
  zgłasza `completed` z notatką „Czas sesji minął”: to pełna sesja, nie wcześniejszy koniec.
- `/api/exercises` ma `created`, `runs`, `last_used`; `/api/plans` przy pozycjach `rides` i `last_ride`.

## Zdjęcia aut

Centrala czyta `content/cars/<auto>/skins/<pierwszy lakier>/preview.jpg` z gry na swoim komputerze (ustawienie `game_dir`, zmienna
`RACECOACH_GAME_DIR`, a bez nich biblioteki Steam).

- `GET/PUT /api/game` (instruktor) – folder gry: `{dir}`; pusty = szukaj sam, 422, gdy w folderze nie ma `content/cars`.
- `GET /api/cars/previews` – `{auto: {name, brand, class}}`, tylko auta ze zdjęciem; stanowisko dostaje to samo jako `carPreviews`
  w `/api/agent/station/data`.
- `GET /api/cars/{auto}/preview` – JPG do 3 MB, dzień w pamięci przeglądarki. Ekran stanowiska pobiera go przez agenta z
  `/api/agent/station/cars/{auto}/preview` (token stanowiska, także bez logowania).

## Telemetria

Porcja: `chunk_id` i maksymalnie 1000 próbek. Próbki mają rosnące `seq`, niemalejący `t`,
numer okrążenia, postęp 0–1, współrzędne, prędkość, wejścia i wskaźnik jakości.

Ponowna wysyłka identycznej porcji nie duplikuje nagrania. Inna zawartość tego samego
identyfikatora, nakładające się numery i cofający się czas/okrążenie są odrzucane.
Spóźniony bufor może dotrzeć po zakończeniu próby, więc raport należy oceniać po dosłaniu danych.

Gdy gra zaczyna nową sesję (serwer przechodzi z rozgrzewki do wyścigu albo zapętla trening),
nagranie trwa dalej: czas `t` rośnie od ostatniej próbki, a okrążenia mają kolejne numery.

Dane są kompresowane w SQLite. Agent zachowuje niedostarczone porcje w lokalnej kolejce
i usuwa je dopiero po odpowiedzi serwera. Wiadomość trwale odrzucaną (400/403/404/410/413/422, np. próba
z innej bazy po zmianie centrali) agent odkłada do tabeli `parked` zamiast blokować kolejkę. Przy ponownym uruchomieniu nie powtarza niepewnych
akcji startu; zgłasza `unknown` i oznacza poprzednią próbę jako przerwaną.

## Niezmienność historii

Scenariusz i pakiet toru są kopiowane do realizacji. Próba przechowuje tożsamość kursanta,
stanowiska, pozycję planu oraz rzeczywiście potwierdzoną konfigurację.
Zmiana wzorca ćwiczenia nie usuwa dawnych nagrań. Kursanci widzą z cudzej próby tylko zatwierdzone
okrążenie wzorcowe – bez pozostałych okrążeń, wskazówek, notatek, eksportu i identyfikacji innego kursanta.
Tytuł ćwiczenia jest zapisany w migawce sesji, więc zmiana nazwy scenariusza nie zmienia historii.
Ocena próby zmienia status pozycji planu tylko wtedy, gdy pozycja wskazuje tę samą wersję scenariusza.
