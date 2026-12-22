# RaceCoach — szybki start (centrala i stanowiska)

RaceCoach to **centrala** (panel instruktora, baza, nagrania) na komputerze instruktora i **agent
stanowiska** na każdym komputerze z Assetto Corsa. Każda część ma swój plik uruchamiany dwuklikiem
w głównym folderze projektu. Na komputerze instruktora, na którym też się jeździ, uruchom oba.
Pełna dokumentacja systemu jest w [README](README.md).

| Plik | Gdzie | Co robi |
| --- | --- | --- |
| `START-Admin.bat` | komputer instruktora | centrala w sieci lokalnej (`0.0.0.0:8000`), port w zaporze na czas pracy |
| `START-Stanowisko.bat` | każdy komputer z AC | agent stanowiska; za pierwszym razem pyta tylko o token i adres IP centrali |

## Wymagania (jednorazowo)

| Co | Gdzie | Jak zainstalować |
| --- | --- | --- |
| Python 3.11+ (zalecany 3.12) | wszędzie | `winget install Python.Python.3.12` — `START-Stanowisko.bat` zainstaluje go sam, jeśli brakuje |
| Node.js 22.12+ (LTS) | tylko centrala | `winget install OpenJS.NodeJS.LTS` |
| Steam + oryginalne Assetto Corsa (64-bit) | stanowiska | uruchom grę raz normalnie i skonfiguruj kierownicę/pedały |

Po instalacji Pythona/Node otwórz nowe okno, żeby odświeżyć PATH. Git nie jest potrzebny do uruchomienia
(wystarczy skopiować folder projektu). Wszystkie komputery muszą być w tej samej sieci, a sieć w Windows
oznaczona jako **prywatna**.

## Centrala: `START-Admin.bat`

1. Dwuklik **`START-Admin.bat`** na komputerze instruktora. Za pierwszym razem skrypt instaluje
   zależności (`.venv`, `node_modules`) i buduje panel — kilka minut, tylko raz.
2. **Potwierdź okno UAC.** Skrypt otwiera w zaporze Windows port **TCP 8000** (profil prywatny) tylko na
   czas działania centrali. Regułę zamyka sam przy Ctrl+C, zamknięciu okna krzyżykiem i zwykłym
   wyjściu (pilnuje tego ukryty proces z uprawnieniami administratora). Reguła pozostawiona po awaryjnym
   zabiciu procesu jest usuwana przy następnym starcie. Bez zgody UAC centrala działa, ale inne komputery
   się z nią nie połączą.
3. Skrypt otwiera panel w przeglądarce i wypisuje: login `instruktor@local`, hasło oraz **adres IP
   dla stanowisk** (np. `192.168.50.26`).
4. W panelu: **Stanowiska → Zarejestruj agenta** dla każdego komputera kursanta. Token można później
   pokazać, skopiować albo wygenerować na nowo w **Stanowiska → Zarządzaj** (tam też zmiana nazwy,
   opisu i usunięcie stanowiska).

Sesje grupowe na wspólnym torze: w panelu **Stanowiska → Pakiety i serwer → Zainstaluj i włącz**. Centrala pobierze
AssettoServer, sprawdzi go próbnym uruchomieniem i włączy. `START-Admin.bat` od razu otwiera na czas pracy także porty
serwera gry (TCP i UDP 9600, TCP 8081), w tym samym oknie UAC. Własną instalację serwera wskazuje
`START-Admin.bat -AcServer "C:\RaceCoachServer"` (zapamiętywane).

## Stanowisko: `START-Stanowisko.bat`

1. **Włącz Steam**, a Assetto Corsa zostaw **zamknięte** (grę uruchamia agent).
2. Dwuklik **`START-Stanowisko.bat`**. Za pierwszym razem skrypt:
   - znajduje Pythona 3.11+ (w razie braku instaluje 3.12 przez `winget` dla bieżącego użytkownika),
   - tworzy `.venv` i instaluje komplet pakietów: obsługę bazy DD, głos neuronowy (`edge-tts`), ściszanie gry, okno
     nakładek nad grą (PySide6, ok. 300 MB; pomiń przez `-NoOverlayWindow`) i Custom Shaders Patch,
   - wykrywa folder gry w bibliotekach Steam (`libraryfolders.vdf`) i folder `Dokumenty\Assetto Corsa`
     (także przekierowany do OneDrive).
3. Agent startuje w tym oknie i otwiera **`http://127.0.0.1:31399/stanowisko`**. Za pierwszym razem jest
   tam formularz: wpisz **adres IP centrali** i **token stanowiska** z panelu. Agent sprawdza je w centrali
   i zapisuje lokalnie w `%LOCALAPPDATA%\RaceCoachAgent\connection.json` — token zaszyfrowany dla konta
   Windows (DPAPI), nigdy w logach ani w folderze projektu.
4. Kolejne uruchomienia niczego nie pytają. Zmiana centrali albo odłączenie: **Połączono · zmień** na ekranie stanowiska
   (`http://127.0.0.1:31399/ustawienia`) albo w panelu **Stanowiska → Zarządzaj → Odłącz od tej centrali**.

Na komputerze instruktora, na którym też się jeździ: najpierw `START-Admin.bat`, potem
`START-Stanowisko.bat` (adres centrali: `127.0.0.1`).

Potem w panelu:

1. **Kursanci → Dodaj kursanta** (jeśli jeszcze nikogo nie ma).
2. **Scenariusze → Nowy scenariusz** — tor z wariantem i samochód wybierasz z rozwijanych list z
   wyszukiwaniem (wpisz np. `vall club`, `mazda cup`; działa bez polskich znaków). Listy pochodzą z gry na
   stanowisku, z nazwami z plików gry. Mapę toru agent pobiera sam przy zapisie scenariusza. Nazwa
   scenariusza uzupełnia się sama. `PRZYGOTUJ-SCENARIUSZ.bat` nie jest już potrzebny (zostaje jako
   alternatywa z konsoli).
3. **Stanowiska → Nowa sesja** (albo „Nowa sesja” na karcie stanowiska) — zakładka **Ze scenariusza**
   albo **Szybki przejazd**, kursant i stanowisko. Rodzaj: **trening** na czas albo **wyścig** na liczbę
   okrążeń. „Po przygotowaniu: Uruchom grę od razu” (domyślnie) – agent sprawdzi grę i sam ją uruchomi
   z właściwym autem, torem i warunkami; „Czekaj na mój Start jazdy” – start klikasz na karcie sesji.
   Karta sesji pokazuje etap i stan każdego kursanta, a przy problemie – jego powód (np. brak toru).
3. Jedź. W grze widać **nakładki** (delta, czasy, minimapa, wskazówki, instruktor), a w karcie stanowiska
   w panelu: okrążenie, deltę, ostatni i najlepszy czas oraz wskazówki po każdym okrążeniu.
   Przycisk **Wiadomość** wysyła kierowcy tekst do nakładki. Do analizy linii jazdy przejedź
   co najmniej 2 pełne okrążenia (wyjazd z boksu to niepełne okrążenie).
4. Kliknij **Zakończ jazdę** — agent zamknie grę, przywróci Twoją konfigurację AC i wyśle nagranie.
   W **Ostatnich sesjach** jest analiza każdego kursanta i **Powtórz** (ten sam skład jednym kliknięciem).
5. **Analiza** — wybierz próbę i okrążenie: mapa z linią jazdy, sekcje, delta i wykresy, a niżej lista
   okrążeń zmierzonych przez grę ze wskazówkami trenera. Możesz ustawić okrążenie wzorcowe ćwiczenia.
   **Odtwórz w grze** uruchamia przejazd w Assetto Corsie na wybranym stanowisku (wymaga CSP). Zaczyna się z kokpitu;
   kamerę (kokpit, maska, zderzak, za autem, przy torze, z powietrza, film) zmieniasz na karcie stanowiska albo klawiszem C, a **Na mapie** pokazuje
   go na mapie toru. Oba przyciski są też na liście przejazdów, u instruktora i u kursanta.
6. **Rankingi** — najlepsze czasy na każdej kombinacji auta i toru, rekordy osobiste z wykresem postępu,
   wyścigi i osiągnięcia kursanta.

## Pakiety stanowisk i gotowość

Karta stanowiska pokazuje osobno, czy da się prowadzić **sesję indywidualną** i **grupową**. „Co działa, a co nie” otwiera
listę funkcji z powodem braku i tym, co przez to nie zadziała. Kursant przy wyborze stanowiska widzi krótką wersję tej listy.

- **Przygotuj stanowisko** instaluje wszystko, czego brakuje. **Stanowiska → Pakiety i serwer** robi to samo dla wielu
  stanowisk naraz. Centrala pobiera każdy plik raz, sprawdza sumę kontrolną i rozsyła go przez sieć lokalną.
- Instalacja i restart działają tylko bez jazdy i uruchomionej gry. Postęp i błąd widać na karcie. Nieudana instalacja
  przywraca poprzedni stan, a gdy potrzebny jest restart programu stanowiska, odbywa się on sam.
- **Custom Shaders Patch:** działająca inna wersja zostaje, a panel informuje o możliwości zamiany na ustaloną (0.2.11).
- **Baza DD:** sterownik `wheel-control` pochodzi z GitHuba; wersję wybierasz z listy w „Wybór wersji”.
- **Głos:** centrala nagrywa typowe frazy raz i wysyła je na stanowiska, więc trener mówi także bez internetu.
  Pierwsze nagranie trwa kilka minut i nie wstrzymuje innych pakietów.
- **Pogoda w grze:** w „Co działa, a co nie → Wybór wersji” (albo w „Pakiety i serwer” dla kilku stanowisk naraz) wybierasz
  **WeatherFX** (publiczna wersja: przy deszczu zmienia się niebo i światło, bez kropel i mokrego toru) albo **RainFX** (pełny
  deszcz). Wybór jest pamiętany osobno dla każdego stanowiska i „Przygotuj stanowisko” go nie zmienia.
- **Deszcz:** moduł RainFX mają tylko wersje Custom Shaders Patch z Patreona autora. Publiczne go nie mają (sprawdzone: 0.2.11, 0.3.0
  i 0.3.1), także pobierane przez Content Managera, bo to te same pliki. Plik `.zip` z Patreona dodajesz raz: „Dodaj plik z deszczem”
  przy wierszu Deszcz albo w „Pakiety i serwer”. Od tej chwili „Przygotuj stanowisko” wgrywa tę wersję, a `START-Stanowisko.bat`
  nie zamienia jej na publiczną.
- **Tory i auta:** w „Pakiety i serwer → Tory i auta” dodajesz plik `.zip` z torem albo autem, a panel pokazuje, na których stanowiskach
  go brakuje, i tam go instaluje. Mod w `.rar` albo `.7z` trzeba przepakować. Torów i aut wgranych na stanowisku ręcznie centrala nie
  zmienia. Paczki z programami (`.exe`, `.dll`…) odrzuca.
- **Uruchom ponownie** (w „Co działa, a co nie”) restartuje program stanowiska bez podchodzenia do komputera.

## Sterowanie (kierownica, pedały, przyciski)

Zakładka **Sterowanie i sprzęt** w panelu – dla instruktora i kursanta – zastępuje ustawianie sterowania w grze:
osie (kierownica, gaz, hamulec, sprzęgło, ręczny), zakres i gamma pedałów, kąt obrotu, siła zwrotna (FFB)
z efektami, przyciski (biegi, ABS/TC, balans, światła, kamery…) z kierownicy albo klawiatury i skrzynia H –
te same ustawienia, co w Content Managerze.

- **Jedno stanowisko** (instruktor): sprzęt danego komputera. „Wczytaj z gry na stanowisku” importuje
  obecne `controls.ini` jako punkt wyjścia. **Ustawienia kursanta** (kursant albo instruktor): np. siła FFB,
  kąt kierownicy, zakres pedałów, przyciski – nakładane na profil stanowiska przy jego jeździe.
- **Konfiguracja wspólna dla wielu stanowisk** (instruktor): w „Edytujesz” wybierz „Konfiguracja”, utwórz ją z obecnych ustawień
  stanowiska albo jako kopię innej i zaznacz stanowiska. Obejmuje sterowanie w grze i bazę DD; zmiana działa na wszystkich
  zaznaczonych. Limit mocy zostaje osobny dla każdego stanowiska. Stanowisko bez konfiguracji ma własne ustawienia.
- **Ustawienia według sprzętu:** to, co kursant ustawi, pamiętamy osobno dla każdego modelu kierownicy (identyfikator produktu
  oraz liczba przycisków i osi) i osobno dla pedałów. Klawisze działają wszędzie. Przy nieznanej kierownicy działa konfiguracja
  stanowiska, a ekran pokazuje „Nowa kierownica – ustaw przyciski” z krótkim kreatorem; jechać można od razu.
- **Ustaw:** wybierz stanowisko, przy którym siedzi kursant, kliknij i w ciągu 10 s skręć kierownicą, wciśnij pedał do końca
  i go puść albo naciśnij i puść przycisk. Kierunek i zakres pedału wychodzą z pomiaru; „Odwróć” zamienia je ręcznie,
  a „Sprawdź pedały” pokazuje na żywo, co zobaczy gra – agent odczyta urządzenie przez DirectInput (jak gra).
  Jeden przycisk albo klawisz ma tylko jedną funkcję: zajęty panel proponuje przenieść, a powtórzeń nie zapisze.
- **Pauza i sesja:** osobne przyciski na pauzę, wyjazd na tor, powrót do boksu, sesję od nowa i zakończenie jazdy – bez klawiatury.
  Wymagają Custom Shaders Patch. W sesji grupowej nie ma pauzy, sesji od nowa ani zakończenia, a w wyścigu sesji od nowa.
  Panel ostrzega, gdy ta sama oś steruje dwiema rzeczami albo urządzenie nie jest podłączone do stanowiska.
  „Klawisz”: kliknij i naciśnij klawisz na komputerze, przy którym siedzisz.
- **Baza kierownicy (jak w DD Control):** moc, kąt obrotu, efekty z gry i bazy, blokada i filtry, dla OpenFFBoard
  i FFBeast. „Odczytaj ustawienia bazy” pobiera je ze stanowiska, „Zastosuj teraz” zmienia bazę od razu (poza
  jazdą), „Zapisz” zapamiętuje na kolejne jazdy; po jeździe wracają wartości sprzed niej. Kursant zmienia
  ustawienia z profilu użytkownika DD Control, instruktor także filtry. Moc nie przekroczy limitu stanowiska
  (`-MaxStrength`, domyślnie 25%).
- **Zgoda na ustawienia bazy:** kursant klika „Poproś o odblokowanie” (w panelu albo na ekranie stanowiska), a instruktor widzi
  prośbę na górze każdej strony, wpisuje, na ile minut, i wybiera „Zezwól” albo „Odmów”. Zgoda należy do osoby i działa na każdym
  stanowisku; instruktor może ją wcześniej cofnąć („Zablokuj”). Zapisane ustawienia bazy zostają osobie także po tym czasie.
- Ustawienia silnika, enkodera, zasilania i kalibracja zostają w DD Control.
- **DD Control obok stanowiska (OpenFFBoard):** oba programy mogą działać naraz i widzą swoje zmiany. Bazę trzyma ten, który otworzył
  ją pierwszy; po jego zamknięciu drugi przejmuje ją w ok. 1 s. W czasie jazdy DD Control zmienia tylko Force Feedback, a moc do
  limitu stanowiska; zapis w bazie, kalibracja, test, restart i ustawienia silnika czekają do końca jazdy. Po jeździe wracają
  wartości sprzed niej, także te zmienione w DD Control. Oba programy muszą mieć wersję `wheel-control` ze wspólnym połączeniem.
  Wymaga sterownika `wheel-control`: instaluje go panel, a kopię obok folderu `racecoach` albo w `C:\sim_soft` skrypt wykrywa sam.
- Zmiany działają od następnego uruchomienia sesji: agent zapisuje sterowanie do `controls.ini` przed grą
  i przywraca oryginał po jeździe. Urządzenia są rozpoznawane po identyfikatorze produktu, więc profil
  pasuje do każdego stanowiska z takim samym sprzętem. Numery urządzeń agent odczytuje z Windows tuż przed grą.
- Przypisania kursanta do sprzętu, którego dane stanowisko nie ma, są pomijane – działa wtedy mapowanie stanowiska.

## Konta, plany i usuwanie

- **Moje konto** (ikona przy nazwisku): nick i zmiana hasła. Nick widać w rankingach, nakładkach i jako nazwę kierowcy
  w grze. Imię, nazwisko i e-mail kursanta zmienia instruktor.
- **Kursanci → Zarządzaj:** dane, nick, notatki (kursant ich nie widzi), nowe hasło i usunięcie konta. Konto
  z przejazdami trafia do archiwum i można je przywrócić; bez przejazdów znika całkowicie.
- **Instruktorzy** są na dole zakładki Kursanci. Własnego konta nie da się usunąć.
- **Plany szkolenia:** ołówek i kosz przy planie oraz przy każdej sesji. Wykonane przejazdy zostają w historii.
- **Przejazdy:** kosz usuwa przejazd na stałe, razem z telemetrią i wynikiem w rankingu.
- Gdy nikt nie może się zalogować, na komputerze centrali, w folderze `backend`:
  `..\.venv\Scripts\python.exe -m racecoach --reset-password instruktor@local`

## Jazda uruchamiana przez kursanta

- **Sesja z planu:** kursant w zakładce Plany szkolenia klika „Rozpocznij jazdę” i wybiera wolne stanowisko. Zgoda nie
  jest potrzebna, bo scenariusz ustalił instruktor. Sesję grupową uruchamia tylko instruktor.
- **Szybki przejazd:** kursant wybiera na Pulpicie auto, tor, warunki i stanowisko. Instruktor widzi zgłoszenie
  na górze każdej strony panelu (z sygnałem dźwiękowym) i je zatwierdza albo odrzuca z powodem. Zgłoszenie bez
  decyzji wygasa po 30 minutach.
- **Koniec jazdy:** przycisk „Zakończenie jazdy” na kierownicy (gra staje i pyta; drugie naciśnięcie kończy, pauza wraca do jazdy),
  „Zakończ jazdę” na ekranie stanowiska albo na Pulpicie, albo wyjście z gry. Ekran stanowiska pokazuje potem podsumowanie.
- **Koniec czasu:** sesja indywidualna trwa tyle minut jazdy, ile ma scenariusz (bez pauz i bez czekania przed wyjazdem). Lektor
  zapowiada ostatnią minutę, a po czasie kursant kończy okrążenie i gra się zamyka, najpóźniej po 5 minutach (na długich torach
  dłużej). Zegar w grze ma 30 minut zapasu. Wyścig kończą okrążenia, a sesję grupową instruktor.

## Instruktor na stanowisku

- Instruktor loguje się na ekranie stanowiska swoim kontem. Wybiera scenariusz albo szybki przejazd i jedzie od razu, bez
  prośby o zgodę; zmienia też sterowanie i bazę całego stanowiska. Reszta panelu (kursanci, kopie) działa tylko na centrali.
- Okrążenia trafiają na jego konto i nie liczą się do rankingu kursantów.
- **Udostępnianie:** w panelu otwórz Analizę swojego przejazdu, wybierz okrążenie i „Udostępnij kursantom”. Puste
  zaznaczenie cofa dostęp.
- **Wybór kursanta:** przy „Rozpocznij jazdę” i w Analizie jest „W następnej jeździe porównuj mnie z”: wzorzec scenariusza
  (domyślnie), mój rekord albo okrążenie instruktora. Dotyczy delty, ducha i wskazówek na tym torze w tym aucie.

## Cele, kryteria i postęp

- **Kryteria z liczb** dodasz w sesji planu (ołówek przy sesji): powtarzalne okrążenia, czas, zaliczone okrążenia z rzędu,
  strata do wzorca, limit wyjazdów i kontaktów. Wszystkie muszą być spełnione w jednej jeździe. Kursant widzi je
  w okienku Instruktor, a po spełnieniu wszystkich słyszy komunikat. Na Pulpicie taki przejazd ma przycisk **Zalicz**.
- **Podsumowanie jazdy** liczy stanowisko, bez internetu: trzy zakręty ze średnio największą stratą do wzorca z początku
  jazdy (bez wzorca: do najlepszego okrążenia tej jazdy) i cel na następną. Instruktor zmieni cel w **Oceń przejazd**.
  Cel pojawia się przy starcie i w grze w następnej jeździe tym samym autem na tym samym torze.
- **Ćwiczenie jednego zakrętu:** w scenariuszu wybierz „Co ćwiczymy” i odcinek toru. Pierwszy najazd zapisuje auto w ruchu
  ok. 250 m przed odcinkiem, a po każdej próbie, wyjeździe w żwir albo postoju auto wraca w to miejsce z tą samą
  prędkością. Powrót zasłania krótkie zaciemnienie, a 3-sekundowe odliczanie daje czas na złapanie kierownicy i gazu.
  Nowy najazd: wróć do boksu. Ocena 1–5: czas (40%), punkt hamowania, najniższa prędkość i miejsce pełnego
  gazu (po 20%); wyjazd poza tor daje najwyżej 2. Takie okrążenia nie trafiają do rankingu. Wymaga CSP i jazdy solo;
  gdy gra nie pozwoli cofnąć auta, jedzie się całe okrążenia, a oceniany jest tylko ten odcinek.
- **Postęp** jest pod rankingiem: wybierz auto, tor i kursanta. Kliknięcie punktu otwiera przejazd.

## Kalendarz zajęć i poczekalnia

- **Pulpit → Nowe zajęcia:** godzina, solo albo grupa, limit miejsc i kursanci (scenariusz wybierasz tylko dla grupy). Po włączeniu zapisów kursanci
  zapisują się sami w panelu albo na ekranie stanowiska po zalogowaniu. Nadmiar osób czeka na liście rezerwowej i awansuje
  sam, gdy zwolni się miejsce. Instruktor może usunąć każdego. Zajęcia z zapisanymi osobami najpierw się odwołuje.
- **Poczekalnia:** przypisz osoby do stanowisk i kliknij **Otwórz poczekalnię**. Stanowisko pokazuje nick i przyjmuje tylko
  hasło tej osoby; kto był zalogowany wcześniej, zostaje wylogowany. Poczekalnię kończy **Zamknij poczekalnię**,
  **Zakończ zajęcia** albo 2 godziny po planowanym końcu. Na karcie widać, kto już usiadł. Zdjęcie osoby ze stanowiska,
  usunięcie jej z listy i koniec zajęć wylogowują ją, chyba że właśnie jedzie. Instruktor zaloguje się na zajętym
  stanowisku przez „Jestem instruktorem”.
- **Posadź grupę** (Stanowiska) to poczekalnia bez planowania zajęć: zaznaczasz osoby, system sam je rozsadza. W trybie solo
  przy każdej osobie widać jej treningi, w grupie scenariusz wybierasz przy starcie.
- Sesję indywidualną ze swojego planu kursant po zalogowaniu uruchamia sam, także w poczekalni. Szybki przejazd wymaga zgody
  instruktora, a sesję grupową uruchamia instruktor.
- **Uruchom wszystkich** (solo) startuje każdemu, kto ma stanowisko, jego następny trening. **Uruchom jazdę** (grupa) startuje
  wspólną sesję (z liczbą okrążeń – wyścig).

### Treningi osób na zajęciach solo

- Każdy jedzie swój trening. Domyślnie to plan tej osoby na dzień zajęć; bez planu na ten dzień kliknij **Wybierz trening**.
  Okno ma trzy karty: **Z planu** (mini kalendarz z kropkami: pomarańczowa – do zrobienia, zielona – przejechane; pod nim
  treningi wybranego dnia i ich status, niżej „Bez terminu”), **Scenariusz** (lista z wyszukiwarką) i **Szybki przejazd**.
- Treningi można dodać kilka, zmienić kolejność i usunąć; **Wróć do planu na ten dzień** przywraca listę z planu. Listę
  zmienisz przy tworzeniu zajęć i na karcie zajęć (rozwiń „Treningi”), także w trakcie: zmienia się tylko to, co czeka.
- **Kolejka:** po skończonym treningu stanowisko i karta zajęć odliczają 60 s do następnego. **Wstrzymaj** daje dłuższą
  przerwę (odliczanie stoi do **Kontynuuj**), **Zacznij teraz** rusza od razu. Instruktor ma jeszcze **Pomiń** i
  **Zatrzymaj kolejkę**. Kolejka staje, gdy jazdę zakończy instruktor, po awarii i po końcu zajęć; **Uruchom** wznawia ją.
  Gdy kursant zakończy jazdę sam, kolejka idzie dalej.
- **Statusy w planie:** po jeździe trening ma status „Zrealizowany, do oceny”, a skończony wcześniej przez kursanta
  „Przerwany przed czasem”. Powtórka zaliczonego treningu nie zmienia zaliczenia. Trening z innego dnia zachowuje swoją datę.
- **Ćwiczenie odcinka** kończy się po bieżącej próbie, gdy minie czas.
- **Kursant na stanowisku** widzi **Moje treningi**: dzisiejsze na górze, inne dni w kalendarzu. Każdy trening (także
  przejechany – „Powtórz”) uruchamia od razu. Pominiętego w planie nie uruchomi.

## Zdjęcia aut

- Miniatury aut są przy wyborze auta i scenariusza, na kartach scenariuszy, w przejazdach, analizie, rankingach, treningach
  i na ekranie stanowiska. Kliknięcie powiększa zdjęcie.
- Zdjęcia pochodzą z Assetto Corsa zainstalowanej **na komputerze centrali**; stanowiska niczego nie przesyłają. Centrala sama
  znajduje grę w bibliotekach Steam. Inny folder wskażesz w **Integracje i dziennik → Zdjęcia aut**.
- Auto, którego nie ma w grze na centrali (np. mod tylko na stanowiskach), ma ikonę zastępczą. Doinstaluj je na centrali;
  zdjęcie pojawi się po minucie lub dwóch.

## Długie listy

Listy, które rosną (scenariusze, kursanci, stanowiska, przejazdy, okrążenia, wersje), mają wyszukiwarkę i pokazują
najwyżej kilkanaście pozycji naraz. Lista scenariuszy ma też filtry (tor, auto, warunki, rodzaj) i sortowanie: najnowsze,
ostatnio używane, nazwa, tor. Sortowanie zostaje zapamiętane w przeglądarce. Te same filtry są na stronie Scenariusze.

## Widok sali

**Stanowiska → Widok sali** włącza link na telewizor lub projektor. Działa bez logowania, tylko do podglądu: kafle stanowisk,
w jeździe grupowej duża mapa z klasyfikacją, na dole kolejka. Widać nicki, a bez nicku imię i pierwszą literę nazwiska.
**Nowy kod** unieważnia poprzedni link. Telewizor musi być w tej samej sieci.

## Rozmowa z kursantem

- Przy stanowisku **Przytrzymaj i mów**, przy sesji grupowej **Mów do grupy**. Mówisz, gdy przycisk jest czerwony. Gra
  na stanowisku cichnie, a trener czeka z komunikatami. Mikrofon działa tylko na komputerze centralnym
  (`http://localhost:8000`), bo przeglądarka blokuje go na zwykłym adresie w sieci.
- Kursant odpowiada w trakcie jazdy przyciskiem kierownicy **Rozmowa z instruktorem (przytrzymaj)** z zakładki Sterowanie
  (wymaga CSP). Używa domyślnego mikrofonu Windows. Odpowiedź słychać w otwartym panelu instruktora na każdej stronie;
  po otwarciu panelu trzeba raz w nim kliknąć, żeby przeglądarka odblokowała dźwięk.
- Niczego nie nagrywamy. W słuchawkach nie ma echa; z głośników mikrofon zbierze też grę.

## Kopie danych

**Więcej → Integracje i dziennik → Kopie danych** (instruktor).

- Kopia powstaje raz dziennie i przed pierwszym uruchomieniem po aktualizacji. Zostaje 14 ostatnich dni i po jednej
  z 8 wcześniejszych tygodni; ręczne usuwasz samodzielnie. Pliki są w `.local\live\backups`.
- **Drugi folder** (pendrive, dysk sieciowy, OneDrive) chroni dane, gdy zepsuje się dysk centrali. Gdy kopia się nie uda,
  instruktor widzi ostrzeżenie na każdej stronie.
- **Odtwórz** pokazuje datę danych oraz co zniknie i co wróci, prosi o hasło i najpierw zapisuje obecny stan w osobnej kopii.
  Nie działa w czasie jazdy. Potem wszyscy logują się od nowa, a stanowiska łączą się same (tokeny zostają).

## Limit mocy i zatrzymanie awaryjne bazy

- **Stanowiska → Zarządzaj → Limit mocy bazy DD** zastępuje `-MaxStrength`. Poza jazdą agent obniża też moc już
  ustawioną w bazie. Puste pole = limit podany przy starcie stanowiska.
- Po zadziałaniu wyłącznika awaryjnego (firmware z obsługą `E_STOP`) panel to pokazuje i nie pozwala zacząć sesji.
  Skasowanie: zwolnij grzybek i w DD Control wybierz „Skasuj zatrzymanie awaryjne”. Przy starszym `wheel-control` zamknij na ten
  czas program stanowiska.

## Nakładki w grze i trener

**Co pokazują** (układ jak w SimTrainer):

| Okienko | Zawartość |
| --- | --- |
| Delta | różnica czasu do wzorca w tym samym miejscu toru, liczona w każdej klatce, z paskiem ±1 s |
| Czasy | bieżące okrążenie (w wyścigu „3/10”), ostatnie (czerwone, gdy nieważne), najlepsze w sesji, rekord kursanta |
| Minimapa | mapa toru z gry (`map.png`) obrócona w kierunku jazdy, z numerami zakrętów |
| Wskazówki | po każdym okrążeniu 1–2 zakręty z największą stratą i przyczyna, np. „Zakręt 3, strata 0,26 s – hamujesz ok. 25 m za wcześnie” |
| Wyścig | tylko w wyścigu: miejsce, różnica do auta z przodu i z tyłu, okrążenia do mety, kary i obowiązkowy postój |
| Instruktor | cel jazdy, kryteria zaliczenia z postępem i wiadomości z panelu |

**Wzorzec do delty i wskazówek:** wzorzec ćwiczenia ustawiony w Analizie → rekord kursanta w tym
ćwiczeniu → najlepsze okrążenie bieżącej sesji. W trakcie jazdy wzorzec przesuwa się na każde szybsze
ważne okrążenie. Okrążenie jest nieważne po wyjeździe więcej niż dwoma kołami poza tor albo z boksu.

**Tryb wyświetlania gry:** agent sam uruchamia AC jako **pełny ekran w oknie bez ramki** – na czas sesji
ustawia w `cfg\video.ini` okno w rozdzielczości ekranu, zdejmuje ramkę z okna gry i rozciąga je na cały
monitor, a po sesji przywraca oryginalny `video.ini`. Dzięki temu nakładki są zawsze widoczne nad grą.
Wyłączenie: `START-Stanowisko.bat -KeepVideo`.

**Trzy sposoby wyświetlania nakładek** (wybierane automatycznie):
- **Rysuje je gra** — gdy stanowisko ma Custom Shaders Patch. Okienka są częścią obrazu gry, więc nie migają na słabszym
  komputerze. Okno nad grą jest wtedy schowane i wraca tylko na przerwę w boksie, gdy gra wczytuje się od nowa.
  W oknie AGENT widać „Nakładki: rysuje gra”.
- **Okno nad grą** — zapas bez Custom Shaders Patch; włącza się samo. Przezroczyste okno na wierzchu, wygląd ten sam. Wymaga gry w **oknie** albo
  **pełnym ekranie bez ramki** (w AC: Opcje → Wideo, wyłącz pełny ekran; w Content Managerze: tryb okna bez ramki).
- **Aplikacje RaceCoach w grze** — zapas bez Custom Shaders Patch, gdy gra ma pełny ekran wyłączny (`video.ini`: `FULLSCREEN=1`) albo
  brakuje PySide6. Agent instaluje je w `apps\python\RaceCoach*`. Raz włącz je w grze: pasek aplikacji
  po prawej stronie ekranu podczas jazdy (albo w Content Managerze: Ustawienia → Assetto Corsa → Aplikacje Python).

**Gdy nakładki migają**, stanowisko używa okna nad grą. Zainstaluj Custom Shaders Patch: w panelu na karcie stanowiska kliknij
„Przygotuj stanowisko”. Jeśli wolisz okno nad grą mimo Custom Shaders Patch, uruchom `START-Stanowisko.bat -OverlayWindow`.

**Układ okienek:** Stanowiska → **Nakładki** otwiera podgląd; przeciągnij okienka myszą, odznacz
niepotrzebne. Układ zapisuje się w centrali i w ciągu sekundy trafia do gry. To samo kursant zrobi sam
na ekranie stanowiska (zakładka **Nakładki**).

**Ekran stanowiska:** `http://127.0.0.1:31399/stanowisko` na komputerze stanowiska (agent wypisuje adres
przy starcie; `--screen` otwiera go od razu).

- **Bez logowania:** **Sterowanie** w grze (osie, pedały, przyciski i siła tego stanowiska), **Nakładki** i **Na żywo**.
- **Po zalogowaniu** kontem kursanta: **Jazda** (sesja z własnego planu od razu, szybki przejazd za zgodą instruktora),
  **Moje przejazdy** (analiza, **Na mapie**, **Odtwórz w grze**), **Analiza**, „Moje ustawienia” sterowania, które wczytują się na
  każdym stanowisku, oraz **Ustawienia kierownicy (sprzęt)** – te odblokowuje instruktor (niżej).
- **Wylogowanie:** przycisk na ekranie, instruktor z karty stanowiska, zalogowanie się tej osoby gdzie indziej albo 30 minut bez
  używania ekranu (trwająca jazda się nie liczy).
- **Instruktor** widzi zalogowanego na karcie stanowiska i w zakładce Kursanci. „Uruchom z planu” włącza mu następną sesję
  jednym kliknięciem. Scenariusze są tylko w panelu instruktora.

Gdy instruktor w Analizie kliknie **Pokaż na stanowisku**, ekran przechodzi
do wspólnej analizy: obie strony widzą ten sam przejazd, okrążenie, sekcję i kursor i mogą je zmieniać.
Przejazd pokazywany przez instruktora widać także bez logowania.

**Komunikaty głosowe:** wiadomości instruktora, wezwania do boksu, zmiany ABS/TC i odliczanie startu są
czytane zawsze. Wskazówki po okrążeniu („Zakręt 3: hamuj później.”) to opcja sesji „Więcej opcji →
Wskazówki głosowe po okrążeniu” (domyślnie włączona). Głos neuronowy Microsoft (domyślnie Marek)
wymaga internetu i pakietu `edge-tts` (instalowany przez `START-Stanowisko.bat`); nagrane
frazy są zapamiętywane. Bez internetu agent czyta polskim głosem Windows (`--voice system` wymusza go).
Do wyboru: `marek` (domyślny, polski, męski) i `zofia` (polski, kobiecy) oraz wielojęzyczne `william`, `ava` i `andrew`.
Wielojęzyczne same zgadują język zdania, więc krótkie komunikaty potrafią przekręcić. Wybór na stanowisku
(zapamiętywany): `START-Stanowisko.bat -Voice zofia`. Próbka domyślnego głosu: `docs/probki-glosow`.
Gdy nie ma ani jednego, ani drugiego, karta stanowiska w panelu pokazuje ostrzeżenie „Głos: …”.
Na czas komunikatu agent **ścisza samą grę** (proces `acs.exe` w mikserze Windows) do 25% i płynnie
przywraca głośność po komunikacie – głos przebija się przez silnik, a inne programy się nie zmieniają.
Inny poziom: `START-Stanowisko.bat -Duck 40`; bez ściszania: `-Duck 100`.

**Ekran kierowcy (kiosk):** `http://127.0.0.1:31399/kiosk` na monitorze stanowiska — kursant, scenariusz,
cel, duży czas okrążenia, delta, wskazówki i wiadomości. `START-Stanowisko.bat -Kiosk` otwiera go
automatycznie w Edge przy starcie sesji (przydatne przy osobnym monitorze stanowiska).

**Wyścig:** w „Przygotuj sesję” wybierz „Wyścig na liczbę okrążeń”. Po ostatnim okrążeniu stanowisko
kończy sesję, a panel pokazuje klasyfikację (okrążenia, łączny czas, strata, najlepsze okrążenie). W trybie
grupowym bez skonfigurowanego serwera AC każdy jedzie na swoim stanowisku (wyścig wirtualny, deszcz działa
lokalnie na każdym stanowisku), z serwerem — na wspólnym torze. Na serwerze wyścig zaczyna się rozgrzewką: gdy
wszyscy są w grze, kliknij **Start wyścigu**; kursanci klikają wtedy ikonę kierownicy w menu gry i stają na polach
startowych. Deszcz na wspólnym torze wymaga AssettoServer
(Stanowiska → Pakiety i serwer, [szczegóły](docs/windows-station.md#deszcz-w-sesji-grupowej-assettoserver)).

**Kwalifikacje:** w opcjach grupowego wyścigu zaznacz „Kwalifikacje przed wyścigiem” i podaj czas. Wymagają
wspólnego serwera AC. Po rozgrzewce kliknij **Start kwalifikacji**. Po czasie serwer sam przechodzi do wyścigu,
a miejsca na polach ustala gra. **Zakończ kwalifikacje** zaczyna wyścig wcześniej. Po każdej zmianie etapu
kursanci klikają ikonę kierownicy w menu gry. Okrążenia z rozgrzewki i kwalifikacji nie wchodzą do wyniku wyścigu.

**Kary:** kara to sekundy doliczane do czasu wyścigu. System tylko ją proponuje, a decydujesz Ty: **Daj karę**
albo **Bez kary**. Liczbę sekund możesz zmienić, a własną karę dodać przyciskiem **Dodaj karę**.

| Propozycja | Kiedy | Domyślnie |
| --- | --- | --- |
| Falstart | auto ruszyło z pola przed startem (wspólny serwer i Custom Shaders Patch) | 10 s |
| Ścięcie toru | wyjazd więcej niż dwoma kołami z zyskiem co najmniej 0,15 s; bez wzorca – gdy kierowca prawie nie zwolnił | 3 s |
| Kontakt z autem | jedna propozycja na zdarzenie; wybierasz, kto dostaje karę (wspólny serwer) | 5 s |
| Brak obowiązkowego postoju | przy włączonej opcji „Obowiązkowy postój w boksie”, po ostatnim okrążeniu | 30 s |

Dopóki jakaś propozycja czeka, wynik jest **wstępny**. Po wyścigu kary i wynik są w **Ostatnich sesjach**; karę można
tam także cofnąć. Kursant widzi tylko zatwierdzone kary. Więcej okrążeń zawsze wygrywa z lepszym czasem.

**Kara nałożona przez grę:** za falstart gra sama nakazuje przejazd przez aleję. Panel pokazuje taką karę na karcie sesji,
więc doliczone sekundy byłyby drugą karą. Na AssettoServer zdejmiesz ją przyciskiem **Zdejmij karę gry**; zwykły
`acServer.exe` na to nie pozwala.

**Komentarz w wyścigu:** stanowisko mówi tylko o ważnych zdarzeniach: start kwalifikacji, ich ostatnia minuta, wyścig,
zmiana miejsca (gdy utrzyma się kilka sekund), ostatnie okrążenie i przyznana kara.

Kolejne uruchomienia: `START-Admin.bat` na centrali i `START-Stanowisko.bat` na stanowiskach — instalacja,
ścieżki, adres centrali i token są zapamiętane.

## Zatrzymywanie

Najpierw okna stanowisk (**START-Stanowisko**), potem **centrala** — w każdym naciśnij **Ctrl+C**.
Nie zamykaj okna stanowiska krzyżykiem w trakcie sesji: agent nie zdąży przywrócić `cfg\race.ini`.
Okno centrali można zamknąć także krzyżykiem — port w zaporze i tak się zamknie.
Jeśli tak się stało, zamknij grę i uruchom **`NAPRAW-KONFIGURACJE-AC.bat`**.

## Pliki `.bat`

| Plik | Do czego służy |
| --- | --- |
| `START-Admin.bat` | Centrala: instalacja (za pierwszym razem), panel w sieci lokalnej, port w zaporze na czas pracy (UAC), login i adres IP dla stanowisk. |
| `START-Stanowisko.bat` | Stanowisko: instalacja agenta (Python, `.venv`, głos, nakładki), wykrycie gry i dokumentów, agent i ekran stanowiska z formularzem tokenu i adresu centrali. |
| `PRZYGOTUJ-SCENARIUSZ.bat` | Import toru z Twojej gry (z `ai\fast_lane.ai`), ćwiczenie dla wybranego auta, kursant testowy. Można uruchamiać wielokrotnie dla kolejnych torów/aut. |
| `DEMO-RaceCoach.bat` | Tryb demonstracyjny bez gry: syntetyczne stanowiska, kursanci i nagrania na `http://localhost:8001`. Dobry do obejrzenia wszystkich ekranów, także sesji grupowej. Dane demo są oddzielne od prawdziwych. |
| `NAPRAW-KONFIGURACJE-AC.bat` | Przywraca `cfg\race.ini` i ustawienia pogody CSP (`cfg\extension\weather_fx.ini`) po awaryjnym przerwaniu sesji. |

### Parametry (opcjonalne)

Parametry dopisuje się po nazwie pliku w PowerShell/cmd, np. `.\START-Admin.bat -Port 8002`.

| Parametr `START-Admin.bat` | Znaczenie |
| --- | --- |
| `-Port 8002` | Inny port panelu (gdy 8000 jest zajęty). Na stanowisku wpisz wtedy adres z portem, np. `192.168.50.26:8002`; dla `PRZYGOTUJ-SCENARIUSZ.bat` podaj `-Port 8002`. |
| `-AcServer "C:\RaceCoachServer"` | Zwykle niepotrzebne: serwer włącza się w panelu. Folder własnej instalacji serwera do sesji grupowych na wspólnym torze (z `AssettoServer.exe` — także deszcz). Zapamiętywany. Wyłączenie: `-NoAcServer`. |
| `-AcServerHost 192.168.x.x` | Adres serwera dla stanowisk, gdy automatyczne wykrycie IP wybierze złą kartę sieciową. |
| `-NoFirewall` | Bez otwierania portów w zaporze (np. gdy masz stałą regułę). |
| `-Rebuild` | Wymusza ponowne zbudowanie panelu. |
| `-NoBrowser` | Bez otwierania przeglądarki. |

| Parametr `START-Stanowisko.bat` | Znaczenie |
| --- | --- |
| `-GameDir "D:\...\assettocorsa"` | Folder gry, gdy wykrywanie nie zadziała. Zapamiętywany. |
| `-Documents "D:\...\Assetto Corsa"` | Folder dokumentów AC (z `cfg`). Zapamiętywany. |
| `-Hardware openffboard` / `ffbeast` `-DDControl "C:\sim_soft\wheel-control"` `-MaxStrength 25` | Zdalne profile bazy DD przez projekt `wheel-control` (zapamiętywane). DD Control może działać obok (OpenFFBoard Configurator nie). Bez tego gra używa kierownicy normalnie. |
| `-NoOverlayWindow` | Bez okna nakładek nad grą (i bez instalacji PySide6); zostają aplikacje RaceCoach w grze. |
| `-Kiosk` | Przy starcie sesji otwiera ekran kierowcy w Edge na pełnym ekranie. |
| `-Voice zofia` | Głos komunikatów: `marek` (domyślny), `zofia`, `william`, `ava`, `andrew`, `system`. Zapamiętywany. |
| `-Duck 25` | Głośność gry w % na czas komunikatu głosowego (domyślnie 25; `100` = bez ściszania). |
| `-OverlaySafe` | Okno nakładek rysowane bez GPU – gdy nakładki migają na danej karcie graficznej. |
| `-OverlayWindow` | Nakładki zawsze w oknie nad grą. Domyślnie rysuje je gra, a okno działa, gdy brakuje Custom Shaders Patch. |
| `-KeepVideo` | Nie zmieniaj trybu wyświetlania gry (domyślnie agent uruchamia AC w oknie bez ramki na cały ekran). |
| `-Reinstall` | Ponowna instalacja zależności agenta. |
| `-NoBrowser` | Bez otwierania ekranu stanowiska. |

| Parametr `PRZYGOTUJ-SCENARIUSZ.bat` | Znaczenie |
| --- | --- |
| `-Track ks_vallelunga -Layout club_circuit -Car abarth500` | Bez pytań — identyfikatory folderów z `content\tracks` i `content\cars`. |
| `-Duration 10` | Długość sesji w minutach (domyślnie 15). |
| `-Sections 8` | Liczba sekcji toru (domyślnie 6, równe odcinki). |
| `-Weather 3_clear -Time 14:30` | Pakiet pogody i godzina (08:00–18:00, bez deszczu). |

## Co system potrafi

**Panel instruktora**
- Konta kursantów z hasłami; kursant loguje się osobno i widzi tylko swój plan, próby i zatwierdzony wzorzec.
- Plany szkolenia: kolejne pozycje (ćwiczenia) z celem, kryteriami zaliczenia, terminem i statusem.
- Scenariusze (ćwiczenia): tor/layout, auto, pogoda, pora dnia, temperatura, przyczepność, czas sesji,
  opcjonalny profil bazy DD (kąt obrotu, siła). **Edytuj / Usuń** na karcie scenariusza: bez przejazdów zmiana
  jest w miejscu, a usunięcie trwałe; po pierwszym przejeździe zmiana toru, auta lub warunków tworzy nową rewizję
  (stara trafia do archiwum, otwarte pozycje planów przechodzą na nową), a „usunięcie” archiwizuje — historia,
  rekordy i wzorce się nie zmieniają. Archiwum: „Pokaż archiwalne” → **Przywróć**.
- **Szybki przejazd** (Stanowiska lub Scenariusze): tor, auto, warunki i uczestnicy w jednym oknie, bez zapisywania
  scenariusza. Przejazd jest w historii, analizie i rankingach auta+toru, ale nie zaśmieca listy scenariuszy.
- Stanowiska: stan online, stan gry, wykryte auta/tory, stan bazy DD i kontrolerów, dziennik poleceń.

**Sesja grupowa**
- **Kolizje między autami** (przy przygotowaniu sesji grupowej): wyłączone = tryb ducha, auta przenikają się,
  zostają kolizje z torem. Wymaga AssettoServer i CSP na stanowiskach — centrala dopisuje na czas sesji do
  `cfg\csp_extra_options.ini` serwera skrypt CSP pobierany z panelu (`/api/ac/no-collisions.lua`, więc centrala
  musi działać w sieci – `START-Admin.bat`). Z `acServer.exe` Kunos przygotowanie bez kolizji jest odrzucane.
- **Mapa sesji na żywo**: w Stanowiska → Aktywne sesje mapa toru z kropką i imieniem każdego kierowcy
  (pozycje z telemetrii, ok. 1 raz/s), także w wyścigu wirtualnym.
- **Rywale na minimapie w grze**: niebieskie kropki z imionami pozostałych uczestników w nakładce RaceCoach
  (oknie nad grą). Można to wyłączyć przy przygotowaniu sesji.

**Sesja na stanowisku**
- Przygotowanie → potwierdzenie gotowości → Start → Zakończ; agent sam konfiguruje i uruchamia `acs.exe`,
  sprawdza, czy gra załadowała właściwe auto i tor, a na końcu zamyka grę i przywraca konfigurację.
- Telemetria z pamięci współdzielonej AC (do 100 odczytów/s): prędkość, gaz, hamulec, skręt, pozycja.
- Kolejka offline: gdy zniknie połączenie z centralą, gra działa dalej, a dane są dosłane później.

**Analiza**
- Mapa 2D toru z liniami jazdy dwóch okrążeń, wersjonowane sekcje, zsynchronizowane wykresy.
- Czasy sekcji, delta względem wzorca, prędkości, punkt hamowania.
- Okrążenie wzorcowe ćwiczenia, ocena instruktora (zaliczenie / do powtórzenia + notatka), eksport JSON.
- Kopia bazy: w panelu (opis w „Kopie danych”) albo dla skryptów `.venv\Scripts\python.exe -m racecoach.backup --data .local\live --output .local\backups\kopia.sqlite3`.

**Pogoda i deszcz** (wymaga Custom Shaders Patch z włączonym WeatherFX)
- W scenariuszu wybierasz **niebo** (pakiet pogody z gry, np. `3_clear` = Bezchmurnie,
  `7_heavy_clouds` = Duże zachmurzenie) i **deszcz na starcie** w %. Przy deszczu tor jest od startu mokry.
- **Deszcz i mokra nawierzchnia wymagają CSP z modułem RainFX** (plik `extension\config\rain_fx.ini` w grze). Publiczne
  wersje go nie mają: deszczem nadal sterujesz z panelu, ale zmienia się tylko niebo i światło, a panel
  ostrzega o tym i oznacza zmianę jako „niepewną”.
- Podczas jazdy: **Stanowiska → Zmień warunki** — formularz zaczyna od bieżącego celu sesji (są też gotowe
  ustawienia: Sucho, Mżawka, Deszcz, Ulewa, Mokro bez opadów). Zmiana narasta płynnie przez czas przejścia
  (domyślnie 30 s). Przy sesji widać stan osobno dla każdego stanowiska: „w trakcie przejścia”, „potwierdzono
  w grze” (gra pokazuje żądane wartości), „niepewne” (np. **CSP bez RainFX – zmieniają się tylko
  chmury i światło**) albo „nie udało się”. Analiza przejazdu ostrzega o każdej zmianie warunków.
- Na czas sesji agent instaluje w grze kontroler pogody `extension\weather-controllers\racecoach` i ustawia go
  w `Dokumenty\Assetto Corsa\cfg\extension\weather_fx.ini`. Po zakończeniu przywraca Twój poprzedni kontroler
  (np. Sol). Bez CSP stanowisko odmówi deszczowego scenariusza zamiast jechać na sucho.

**Ograniczenia na jednym komputerze**
- Tylko jedno stanowisko (jeden agent na komputer). Sesje grupowe wymagają drugiego komputera i osobnej
  instalacji serwera AC — obejrzysz je w trybie demo. Deszcz na wspólnym serwerze wymaga AssettoServer.
- Godziny 08:00–18:00.
- Sekcje toru z importu to równe odcinki, nie zakręty — popraw je w JSON (`.local\live\tracks\`),
  zmień `id` i zaimportuj w **Scenariusze → Importuj tor**.

## Gdzie co leży

| Ścieżka | Zawartość |
| --- | --- |
| `.local\live\racecoach.sqlite3` | Baza: konta, plany, próby, telemetria |
| `.local\live\bootstrap.json` | Login i hasło instruktora |
| `.local\live\local-station.json` | Ścieżki gry, ustawienia agenta i serwera AC, hasło kursanta testowego (bez tokenu) |
| `.local\live\station-tokens.key` | Klucz szyfrujący tokeny stanowisk do podglądu w panelu (trzymaj razem z bazą, nie udostępniaj) |
| `.local\live\tracks\*.json` | Wyeksportowane mapy torów |
| `%LOCALAPPDATA%\RaceCoachAgent` | Kolejka offline agenta, kopia `race.ini` na czas sesji, `connection.json` (adres centrali i token zaszyfrowany DPAPI) |
| `.local\racecoach.sqlite3` | Dane trybu demo |

Folder `.local` nie trafia do Git. Żeby zacząć od zera: zatrzymaj oba okna i usuń `.local\live`.

## Problemy

| Objaw | Rozwiązanie |
| --- | --- |
| „Nie znaleziono Pythona / Brak Node.js” | Zainstaluj (tabela wymagań), otwórz nowe okno, uruchom ponownie. |
| Skrypt nie znajduje gry | `START-Stanowisko.bat -GameDir "ścieżka\assettocorsa"` (folder z `acs.exe`). |
| Centrala nie startuje, zajęty port | `START-Admin.bat -Port 8002` i `PRZYGOTUJ-SCENARIUSZ.bat -Port 8002`. |
| Stanowisko nie łączy się z centralą | Na `http://127.0.0.1:31399/ustawienia` sprawdź adres; centrala uruchomiona przez `START-Admin.bat` z potwierdzonym UAC; sieć prywatna; na stanowisku `Invoke-RestMethod http://IP-centrali:8000/api/health`. |
| „Centrala nie zna tego tokenu” / „odrzuciła zapisany token” | Token zmieniony albo stanowisko usunięte: w panelu Stanowiska → Zarządzaj → Pokaż token i wpisz go na `http://127.0.0.1:31399/ustawienia`. |
| Stanowisko offline | Sprawdź okno START-Stanowisko. „Inny agent już działa” — zostało stare okno agenta. |
| „Pozostała kopia konfiguracji…” przy przygotowaniu | Zamknij AC i okno stanowiska, uruchom `NAPRAW-KONFIGURACJE-AC.bat`, potem `START-Stanowisko.bat`. |
| „Na stanowisku brakuje auta lub toru” | Agent widzi tylko zawartość z `content\cars` i `content\tracks` tego folderu gry. |
| Gra startuje, ale brak telemetrii | Steam włączony, AC 64-bit, ten sam użytkownik Windows; sprawdź `-Documents`. |
| Tor nie ma na liście | Tor bez `ai\fast_lane.ai` nie da się wyeksportować automatycznie. |
| „…nie ma Custom Shaders Patch z WeatherFX” | Na karcie stanowiska kliknij „Przygotuj stanowisko”. |
| Auto nie reaguje na kierownicę albo pedały | Na karcie stanowiska „Co działa, a co nie” → Kierownica i pedały podaje powód: urządzenie niepodłączone, oś nieprzypisana albo jedna oś przypisana do dwóch rzeczy. Popraw w „Sterowanie i sprzęt”, zapisz i uruchom jazdę od nowa. |
| Gaz w grze jest wciśnięty, choć pedał jest puszczony, a wciskanie go zmniejsza gaz | Oś działa na odwrót: w „Sterowanie i sprzęt” kliknij przy gazie „Odwróć”, potwierdź w „Sprawdź pedały”, zapisz i uruchom jazdę od nowa. |
| Gaz działa na luzie, a na biegu auto nie rusza | Hamulec jest stale wciśnięty: w „Sterowanie i sprzęt” kliknij przy nim „Odwróć” albo „Ustaw”. Bez pedału sprzęgła agent sam włącza automatyczne sprzęgło. |
| „Ustaw” przypisuje pedał zamiast kierownicy | Wersja sprzed poprawki: zaktualizuj centralę i program stanowiska. |
| „Za duży profil sterowania” | Wersja sprzed poprawki odrzucała pliki z Content Managera: zaktualizuj centralę. |
| „Kontroler pogody RaceCoach nie uruchomił się” | WeatherFX wyłączony albo gra uruchomiona przez Content Managera z innym kontrolerem; sprawdź `cfg\extension\weather_fx.ini` i log CSP. |
| Polskie znaki w oknach jako „krzaki” | Kosmetyka konsoli; działanie nie jest zagrożone. |
| Brak nakładek nad grą | Gra w pełnym ekranie wyłącznym – przełącz na okno/bez ramki albo włącz aplikacje RaceCoach w grze. W oknie AGENT widać, który wariant wybrano. |
| Pusta lista aut i torów w kreatorze | Agent wysyła katalog kilka sekund po starcie; odśwież panel. Okno AGENT: „Wysłano katalog treści gry”. |
| „Tor nie ma linii AI” w kreatorze | Mapy nie da się wygenerować automatycznie; użyj Scenariusze → Importuj tor z przygotowanym plikiem. |
| Delta „—” na pierwszym okrążeniu | Brak wzorca: pierwszy przejazd kursanta tworzy go dopiero po pełnym okrążeniu. |
