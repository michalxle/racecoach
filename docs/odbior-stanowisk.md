# Protokół odbioru na prawdziwych stanowiskach

Testy automatyczne zastępują grę, serwer i urządzenia obiektami testowymi. Ten protokół sprawdza to,
czego one nie potwierdzą: zachowanie Assetto Corsa, CSP, AssettoServer, sieci i sprzętu.
Wypełniaj kolumnę **Wynik** (✅ / ⚠️ / ❌) i **Uwagi** (co dokładnie widać, zrzut, fragment logu).
Jeden wypełniony egzemplarz na każde wydanie, które idzie na zajęcia.

## 0. Wersje i konfiguracja

| Pozycja | Wartość |
| --- | --- |
| Data, osoby | |
| Commit RaceCoach (`git rev-parse --short HEAD`) | |
| Windows i Python (centrala / stanowisko 2) | |
| Assetto Corsa, CSP (wersja z Content Managera) | |
| RainFX aktywny? (panel: odczyt „rain_fx” przy zmianie pogody) | |
| AssettoServer (wersja z pierwszej linii logu) | |
| Auto, tor/layout, wersja geometrii toru w RaceCoach | |
| Baza DD i firmware, pedały | |
| Sieć (domowa / hotspot / uczelniana) | |

## 1. Jedno stanowisko, sucho

| # | Krok | Oczekiwane | Wynik | Uwagi |
| --- | --- | --- | --- | --- |
| 1.1 | `START-Admin.bat` i `START-Stanowisko.bat`, przygotuj trening indywidualny | Stanowisko „Gotowe do startu”; Start uruchamia AC z właściwym autem i torem | | |
| 1.2 | 3 pełne okrążenia | Czasy w panelu = czasy w AC (±0,01 s); wyjazd z boksu oznaczony jako nieważny | | |
| 1.3 | Analiza → okrążenie 2 vs 3 | Przejścia sekcji zgadzają się z mapą; linia jazdy na torze | | |
| 1.4 | Zakończ | Gra zamknięta, `cfg\race.ini` przywrócony, próba zapisana | | |
| 1.5 | Ostrzeżenia analizy | „Warunki startowe” bez ostrzeżenia albo z konkretną przyczyną | | |

## 2. Jedno stanowisko, deszcz (CSP WeatherFX)

| # | Krok | Oczekiwane | Wynik | Uwagi |
| --- | --- | --- | --- | --- |
| 2.1 | Scenariusz z deszczem 40%, start | Agent nie zgłasza błędu; w próbie `conditions_confirmation` = `verified` (RainFX aktywny) albo `uncertain` z przyczyną | | |
| 2.2 | W grze: krople, mokra nawierzchnia | Widoczny deszcz; przy RainFX auto wyraźnie traci przyczepność | | |
| 2.3 | Zmień warunki → „Sucho”, przejście 30 s | Panel: „w trakcie przejścia”, po ~30 s „potwierdzono w grze”; odczyt gry ≈ cel | | |
| 2.4 | Zmień warunki → „Mokro bez opadów” | Brak kropel, nawierzchnia dalej mokra; stan „potwierdzono w grze” | | |
| 2.5 | Wyłącz RainFX w CSP, powtórz 2.1 | Stan „niepewne – CSP nie ma działającego RainFX”, nigdy „potwierdzono” | | |
| 2.6 | Analiza tej próby | Ostrzeżenie o zmianach warunków podczas jazdy | | |

## 3. Dwa stanowiska, wspólny AssettoServer

Centrala: `START-Admin.bat -AcServer "C:\RaceCoachServer"`. Stanowisko 2: `START-Stanowisko.bat` z adresem centrali.

| # | Krok | Oczekiwane | Wynik | Uwagi |
| --- | --- | --- | --- | --- |
| 3.1 | Sesja grupowa, sucho, kolizje włączone | Oba stanowiska gotowe; panel „Serwer AC działa”; obie gry na jednym serwerze | | |
| 3.2 | Jazda | Mapa sesji w panelu pokazuje obu kierowców; w nakładce gry niebieska kropka drugiego kierowcy | | |
| 3.3 | Kontakt aut | Auta się zderzają | | |
| 3.4 | Nowa sesja, kolizje **wyłączone** | Auta przenikają się; kolizje z barierą zostają; okrążenia RaceCoach liczą się normalnie | | |
| 3.5 | Sesja z deszczem 40% | Start dopiero po „Serwer AC działa”; w obu grach deszcz | | |
| 3.6 | Zmień warunki w trakcie | Serwer „potwierdzono”, każde stanowisko osobno: „potwierdzono w grze” albo „niepewne” z przyczyną | | |
| 3.7 | Zamknij AC na stanowisku 2 w trakcie zmiany | Stanowisko 2 „brak odpowiedzi”/„niepewne”; stanowisko 1 nadal poprawne; analiza ostrzega | | |
| 3.8 | Wyścig na 1 okrążenie (start z boksu) | Wyjazd z boksu nie kończy wyścigu; koniec po pierwszym pełnym okrążeniu | | |
| 3.9 | Kwalifikacje 2 min i wyścig na 2 okr. | Po czasie wyścig rusza sam; pola według kwalifikacji; okrążenia kwalifikacji poza wynikiem | | |
| 3.10 | Ruszenie z pola przed startem | Propozycja „Falstart” w panelu; zapisz, czy gra nałożyła własną karę | | |
| 3.11 | Kontakt dwóch aut w wyścigu | Jedna propozycja z nazwiskami obu kierowców | | |
| 3.12 | Zatwierdzenie kary w trakcie jazdy | Kara w okienku „Wyścig” i komunikat głosowy tylko na tym stanowisku | | |
| 3.13 | Po zakończeniu | `cfg\server_cfg.ini`, `extra_cfg.yml`, `csp_extra_options.ini` serwera przywrócone | | |

## 4. Wyścig wirtualny (bez serwera)

| # | Krok | Oczekiwane | Wynik | Uwagi |
| --- | --- | --- | --- | --- |
| 4.1 | Centrala bez `-AcServer`, sesja grupowa, wyścig 3 okr. | Etykieta „Wyścig wirtualny”; każdy jedzie u siebie | | |
| 4.2 | Zmień warunki | Polecenie trafia do obu stanowisk naraz; stan osobno dla każdego | | |
| 4.3 | Klasyfikacja | Liczba okrążeń bez wyjazdu z boksu; kolejność wg czasu łącznego | | |

## 5. Awarie i odzyskiwanie

| # | Krok | Oczekiwane | Wynik | Uwagi |
| --- | --- | --- | --- | --- |
| 5.1 | Odłącz sieć stanowiska na 1 min w trakcie jazdy | Gra działa; panel „offline”; po powrocie telemetria dosłana | | |
| 5.2 | Odłącz USB bazy/pedałów | Czytelny błąd w karcie stanowiska | | |
| 5.3 | Zamknij AC krzyżykiem | Próba przerwana; `NAPRAW-KONFIGURACJE-AC.bat` przywraca konfigurację | | |
| 5.4 | Restart agenta | Nakładki i plik `reference.json` bez danych poprzedniej sesji | | |
| 5.5 | Restart centrali w trakcie sesji | Stan sesji odtworzony albo jawnie „wymaga uwagi”; serwer AC nie zostaje bez właściciela | | |

## 6. Szkolenie i uprawnienia

| # | Krok | Oczekiwane | Wynik | Uwagi |
| --- | --- | --- | --- | --- |
| 6.1 | Zmień użyty scenariusz (warunki) | Nowa rewizja; okno wyboru pozycji planów do przeniesienia | | |
| 6.2 | Oceń starą próbę jako „zaliczona” | Pozycja planu w nowej wersji **nie** zmienia statusu; komunikat o innej wersji | | |
| 6.3 | Ustaw wzorzec (okrążenie 3) i zaloguj się jako inny kursant | Kursant widzi tylko okrążenie wzorcowe, bez pozostałych okrążeń i eksportu całej próby | | |
| 6.4 | Wyloguj instruktora ze strony Stanowiska, zaloguj kursanta | Kursant trafia na Pulpit, bez pustego ekranu | | |

## Podsumowanie

| | |
| --- | --- |
| Liczba ❌ / ⚠️ | |
| Decyzja (gotowe do zajęć / poprawki) | |
| Podpisy | |
