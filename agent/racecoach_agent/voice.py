"""Komunikaty głosowe trenera na stanowisku.

Krótkie, życzliwe podpowiedzi po okrążeniu („W trzecim zakręcie możesz hamować trochę później.”),
pochwały, odliczanie startu i wiadomości instruktora – czytane w osobnym wątku, żeby gra
i nagrywanie nie czekały na mowę.

Zasady komunikatów:
- mówimy jak trener obok kierowcy: krótko, konkretnie, życzliwie i w formie neutralnej płciowo
  („możesz”, „spróbuj”), bez liczb, które trudno przyswoić w trakcie jazdy,
- jedna myśl na okrążenie; komunikat, który się zestarzał (np. czekał na sieć), jest pomijany,
  a nowsza wskazówka zastępuje starszą, jeszcze nieprzeczytaną,
- liczebniki i czasy po polsku: „w trzecim zakręcie”, „o dwie dziesiąte sekundy”, „za 3 sekundy”.

Głos (od najlepszego):
1. neuronowy głos Microsoft (Zofia albo Marek) przez pakiet ``edge-tts`` – naturalny, wymaga
   internetu; frazy trafiają do pamięci podręcznej (na starcie sesji typowe frazy są nagrywane
   z wyprzedzeniem), więc w trakcie jazdy zwykle nie czekamy na sieć,
2. syntezator Windows (SAPI) z polskim głosem – działa bez internetu. Bez polskiego głosu
   komunikaty są pomijane (angielski głos czytający polski tekst byłby niezrozumiały).
Gdy głos neuronowy zawiedzie (brak sieci lub pakietu), agent przez kilka minut używa syntezatora
Windows i potem próbuje ponownie.
"""
from __future__ import annotations

import hashlib
import logging
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

log = logging.getLogger("racecoach.voice")

# Głosy neuronowe Microsoft (edge-tts): nazwa, tempo, ton. Wolniej i odrobinę niżej brzmi łagodniej
# i jest wyraźniejsze przy hałasie silnika. Marek i Zofia to głosy polskie. William, Ava i Andrew są wielojęzyczne: język
# każdego zdania zgadują same i usługa nie pozwala go narzucić, więc krótkie komunikaty potrafią przeczytać po angielsku.
DEFAULT_VOICE = "marek"
PRESETS = {"marek": ("pl-PL-MarekNeural", "-10%", "-3Hz"),
           "zofia": ("pl-PL-ZofiaNeural", "-12%", "-4Hz"),
           "william": ("en-AU-WilliamMultilingualNeural", "-5%", "-4Hz"),
           "ava": ("en-US-AvaMultilingualNeural", "-6%", "+0Hz"),
           "andrew": ("en-US-AndrewMultilingualNeural", "-6%", "+0Hz")}
VOICES = {name: preset[0] for name, preset in PRESETS.items()}
NEURAL_RETRY_S = 300  # po awarii głosu neuronowego: ile sekund używać syntezatora Windows
TIP_TTL_S = 8         # wskazówka po okrążeniu starsza niż tyle sekund nie jest już aktualna
MESSAGE_TTL_S = 30    # wiadomość instruktora

# ------------------------------------------------------------------ język
ORDINALS = ["pierwszy", "drugi", "trzeci", "czwarty", "piąty", "szósty", "siódmy", "ósmy", "dziewiąty",
            "dziesiąty", "jedenasty", "dwunasty", "trzynasty", "czternasty", "piętnasty", "szesnasty",
            "siedemnasty", "osiemnasty", "dziewiętnasty", "dwudziesty"]
TENTHS = {1: "jedną dziesiątą", 2: "dwie dziesiąte", 3: "trzy dziesiąte", 4: "cztery dziesiąte",
          5: "pięć dziesiątych", 6: "sześć dziesiątych", 7: "siedem dziesiątych", 8: "osiem dziesiątych",
          9: "dziewięć dziesiątych"}


def plural(n, one, few, many):
    """Polska odmiana po liczebniku: 1 sekunda, 2–4 sekundy, 5–21 sekund, 22–24 sekundy…"""
    n = abs(int(n))
    if n == 1:
        return one
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return few
    return many


def corner_in(n):
    """„w trzecim zakręcie” (miejscownik); powyżej 20 – „w zakręcie numer 21”."""
    if 1 <= n <= len(ORDINALS):
        word = ORDINALS[n - 1]
        return f"w {word[:-1] + 'ym' if word.endswith('y') else word + 'm'} zakręcie"
    return f"w zakręcie numer {n}"


def corner_of(n):
    """„trzeciego zakrętu” (dopełniacz)."""
    if 1 <= n <= len(ORDINALS):
        word = ORDINALS[n - 1]
        return f"{word[:-1] if word.endswith('y') else word}ego zakrętu"
    return f"zakrętu numer {n}"


def corner_name(n):
    """„trzeci zakręt” (biernik = mianownik)."""
    return f"{ORDINALS[n - 1]} zakręt" if 1 <= n <= len(ORDINALS) else f"zakręt numer {n}"


def seconds(value_ms):
    """Różnica czasu do powiedzenia po „o”: „kilka setnych sekundy”, „dwie dziesiąte sekundy”, „1,4 sekundy”."""
    value = abs(value_ms) / 1000
    tenths = int(value * 10 + 0.5)   # zaokrąglenie „szkolne” (0,95 → 1,0), bez pułapek round() na float
    if tenths == 0:
        return "kilka setnych sekundy"
    if tenths < 10:
        return TENTHS[tenths] + " sekundy"
    if tenths == 10:
        return "sekundę"
    if value < 9.95:
        rounded = round(value, 1)
        if rounded == int(rounded):
            n = int(rounded)
            return "sekundę" if n == 1 else f"{n} {plural(n, 'sekundę', 'sekundy', 'sekund')}"
        return f"{rounded:.1f}".replace(".", ",") + " sekundy"
    n = int(round(value))
    return f"{n} {plural(n, 'sekundę', 'sekundy', 'sekund')}"


def countdown_phrase(n):
    n = int(n)
    return f"Start za {n} {plural(n, 'sekundę', 'sekundy', 'sekund')}. Powodzenia!"


# Wskazówki trenera (coach._explain) → podpowiedź w trakcie jazdy. Dwa warianty każdej frazy,
# na zmianę w kolejnych okrążeniach, żeby trener nie brzmiał jak automat.
HINTS = [
    (r"hamujesz\b.*za wcześnie", ("{Cin} spróbuj zahamować odrobinę później, tam jest jeszcze czas.",
                                  "{Cin} masz jeszcze zapas, spokojnie hamuj odrobinę później.")),
    (r"za późne hamowanie", ("{Cin} spróbuj zacząć hamować odrobinę wcześniej, wniesiesz więcej prędkości.",
                             "{Cin} zahamuj chwilę wcześniej, łatwiej utrzymasz prędkość w zakręcie.")),
    (r"w apeksie o \d+ km/h wolniej", ("{Cin} spróbuj puścić hamulec trochę wcześniej, przejedziesz go szybciej.",
                                       "{Cin} wcześniej zwolnij hamulec i wnieś więcej prędkości.")),
    (r"pełny gaz ok\. \d+ m później", ("Na wyjściu z {of} spróbuj wcześniej wejść na gaz.",
                                       "Na wyjściu z {of} gaz może przyjść trochę wcześniej, śmiało.")),
    (r"brak pełnego gazu", ("Na wyjściu z {of} wyprostuj koła i spokojnie daj pełny gaz.",
                            "Na wyjściu z {of} śmiało dodaj pełny gaz.")),
    (r"tracisz na całej długości", ("{Name} spróbuj przejechać trochę płynniej.",
                                    "{Name} – spokojniej i płynniej, czas przyjdzie sam.")),
]
FIRST_LAP = "Pierwsze okrążenie zapisane. Od następnego podpowiem, gdzie szukać czasu."
INVALID_LAP = ("To okrążenie się nie liczy, auto wyjechało poza tor. Następne będzie lepsze.",
               "Okrążenie nieważne, było poza torem. Spokojnie, jedziemy dalej.")
VOID_LAP = {"uderzenie w barierę": "To okrążenie się nie liczy, był kontakt z barierą.",
            "kontakt z autem": "To okrążenie się nie liczy, był kontakt z innym autem.",
            "jazda po tarce": "To okrążenie się nie liczy, było za dużo jazdy po tarkach."}
BETTER = {
    "session": ("Świetnie, najlepsze okrążenie sesji! Szybciej o {d}.", "Brawo, nowy najlepszy czas sesji! Szybciej o {d}."),
    "pb": ("Brawo, nowy rekord osobisty! Szybciej o {d}.", "Rekord osobisty poprawiony o {d}. Tak trzymaj!"),
    "exercise": ("Świetne okrążenie, szybciej od wzorca o {d}!", "Brawo, wzorzec pobity o {d}!"),
    "record": ("Rewelacja, szybciej niż rekord grupy o {d}!", "Rekord grupy pobity o {d}. Gratulacje!"),
}
SOURCE_BY_LABEL = {"najlepsze w sesji": "session", "rekord osobisty": "pb", "wzorzec ćwiczenia": "exercise",
                   "rekord grupy": "record"}


def _fill(template, corner):
    if not corner:
        # Bez numeru zakrętu: ogólna forma („Możesz hamować trochę później.”).
        text = template.replace("{Cin} ", "").replace("Na wyjściu z {of}", "Na wyjściu z zakrętu") \
            .replace("{Name} przejedź", "Przejedź zakręt").replace("{Name} – ", "W zakręcie ")
        return text[:1].upper() + text[1:]
    text = template.format(Cin=corner_in(corner), of=corner_of(corner), Name=corner_name(corner))
    return text[:1].upper() + text[1:]


def short_tip(line, variant=0):
    """Wskazówka trenera → krótka, życzliwa podpowiedź do przeczytania."""
    corner = line.get("corner")
    text = str(line.get("text", ""))
    for pattern, templates in HINTS:
        if re.search(pattern, text, re.I):
            return _fill(templates[variant % len(templates)], corner)
    # Nieznany format: tylko pierwsze zdanie, bez numeru zakrętu i straty z nagłówka.
    text = re.sub(r"^Zakręt \d+,\s*", "", text)
    text = re.sub(r"strata [\d,.]+ s\s*[–-]?\s*", "", text).strip(" –-")
    text = text.split(". ")[0].rstrip(".")
    if not text:
        return ""
    return f"{corner_in(corner).capitalize()}: {text}." if corner else text[:1].upper() + text[1:] + "."


def lap_phrase(tips):
    """Co powiedzieć po okrążeniu (albo None, gdy nie ma nic wartego przerwania jazdy)."""
    if not tips or tips.get("insufficient") or tips.get("outlap"):
        return None
    if tips.get("drill"):
        rep = tips["drill"]
        text = rep["text"].replace("ok. ", "około ").replace(" km/h", " kilometrów na godzinę").replace(" m ", " metrów ")
        return (f"Ocena {rep['score']}. " if rep["score"] else "") + text
    variant = int(tips.get("lap_no") or 0)
    summary = str(tips.get("summary", ""))
    if tips.get("valid") is False or "Okrążenie nieważne" in summary:
        reason = tips.get("reason", "poza torem")
        return INVALID_LAP[variant % 2] if reason == "poza torem" else VOID_LAP.get(reason)
    delta = tips.get("delta_ms")
    if summary.startswith("Lepiej") and delta is not None:
        source = SOURCE_BY_LABEL.get(str(tips.get("vs", "")), "exercise")
        return BETTER[source][variant % 2].format(d=seconds(delta))
    if summary.startswith("Pierwsze pełne okrążenie"):
        return FIRST_LAP
    lines = tips.get("lines") or []
    if lines:
        return short_tip(lines[0], variant) or None
    return None


def message_phrase(text):
    text = " ".join(str(text).split())
    return f"Instruktor mówi: {text}" if text else ""


# ------------------------------------------------------------------ ABS/TC i pit stop z panelu instruktora
ASSIST_WORDS = {"abs": ("ABS", "wyłączony", "zwiększony", "zmniejszony"),
                "tc": ("Kontrola trakcji", "wyłączona", "zwiększona", "zmniejszona")}
PIT_REMIND_PHRASE = "Przypominam: na tym okrążeniu zjeżdżamy do boksu."
MANUAL_PIT_PHRASE = "Zapraszamy do boksu na tym okrążeniu."
PIT_DRIVE_THROUGH_PHRASE = "Nie było postoju w boksie. Przy następnym zjeździe zatrzymaj się na swoim stanowisku."
PIT_STOPPED_PHRASE = "Jesteś w boksie. Wybierz w menu to, o co prosił instruktor."
PIT_DONE_PHRASE = "Pit stop zrobiony. Na wyjeździe spokojnie rozgrzej opony."
PIT_MISMATCH_PHRASE = "Uwaga: w aucie jest inna mieszanka opon, niż prosił instruktor."
PIT_SERVICE_PHRASE = "Świetnie, zostań w boksie. Za kilkanaście sekund ruszysz dalej."
PIT_SERVICED_PHRASE = "Gotowe, wszystko zrobione. Możesz spokojnie wyjeżdżać z boksu."


def assist_phrase(assist, action, state):
    """Zapowiedź zmiany ABS/TC – kursant nie może być zaskoczony innym zachowaniem auta."""
    if assist not in ASSIST_WORDS or state != "applied":
        return ""
    name, off, up, down = ASSIST_WORDS[assist]
    return f"{name} {dict(off=off, up=up, down=down).get(action, '')}.".replace(" .", ".")


# Grupy ustawień auta: do powiedzenia jednym słowem, niezależnie od liczby kół i pozycji w menu gry.
SETUP_WORDS = [(r"^PRESSURE", "ciśnienie opon"), (r"^CAMBER", "pochylenie kół"), (r"^TOE", "zbieżność"),
               (r"^WING", "skrzydła"), (r"^ARB", "stabilizatory"), (r"^SPRING|^PROGRESSIVE|^HELPER", "sprężyny"),
               (r"^ROD_LENGTH|^RIDE|HEIGHT", "wysokość auta"), (r"^DAMP|^BUMP|^REBOUND|^PACKER", "amortyzatory"),
               (r"BIAS|BRAKE", "hamulce"), (r"^DIFF", "dyferencjał"), (r"GEAR|FINAL", "przełożenia"),
               (r"^ENGINE_LIMITER", "ogranicznik obrotów")]


def setup_words(names):
    """Zmieniane grupy ustawień, bez powtórzeń („ciśnienie opon” dla czterech kół)."""
    words = []
    for name in names:
        word = next((text for pattern, text in SETUP_WORDS if re.search(pattern, name)), "inne ustawienia auta")
        if word not in words:
            words.append(word)
    return words


def and_list(parts):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " i " + parts[-1]


def litres(n):
    return f"{n} {'litra' if int(n) == 1 else 'litrów'}"   # „zatankujemy do 36 litrów” (dopełniacz)


def pit_work(request):
    """Co zrobi obsługa: najpierw opony i paliwo, potem najwyżej dwie grupy ustawień z nazwy."""
    parts = []
    if request.get("tyres"):
        parts.append(f"założymy opony {request['tyres']}")
    if request.get("refuel"):
        parts.append("zatankujemy do pełna")
    elif request.get("fuel"):
        parts.append(f"zatankujemy do {litres(request['fuel'])}")
    words = setup_words(request.get("setup") or {})
    if words:
        parts.append("zmienimy " + (and_list(words) if len(words) <= 2 else "kilka ustawień auta"))
    if request.get("repair"):
        parts.append("naprawimy auto")
    return parts


def pit_phrase(request):
    if request.get("auto"):
        # Obsługę robi agent: kursant tylko zjeżdża i staje, niczego nie wybiera.
        parts = [PIT_SHORT_PHRASE]
        work = pit_work(request)
        if work:
            text = and_list(work)
            parts.append(text[0].upper() + text[1:] + ".")
        note = " ".join(str(request.get("note") or "").split()).rstrip(".!")
        if note:
            parts.append(note[0].upper() + note[1:] + ".")
        return " ".join(parts)
    parts = [MANUAL_PIT_PHRASE]
    if request.get("tyres"):
        parts.append(f"W menu boksu wybierz opony {request['tyres']}.")
    if request.get("refuel"):
        parts.append("Zatankuj auto.")
    if request.get("repair"):
        parts.append("Wybierz też naprawę.")
    note = " ".join(str(request.get("note") or "").split())
    if note:
        note = note.rstrip(".!")
        parts.append(note[0].upper() + note[1:] + ".")
    return " ".join(parts)


def pit_done_phrase(result):
    return PIT_MISMATCH_PHRASE if (result or {}).get("tyres") == "mismatch" else PIT_DONE_PHRASE


PIT_SHORT_PHRASE = "Zapraszamy do boksu na tym okrążeniu. Zatrzymaj się na swoim stanowisku, resztą zajmiemy się my."


def pack_phrases():
    """Frazy nagrywane raz w centrali i rozsyłane do stanowisk, żeby trener mówił także bez internetu."""
    extra = [PIT_SHORT_PHRASE, "Wezwanie do boksu odwołane. Jedź dalej.", *VOID_LAP.values()]
    extra += [t.format(d=seconds(tenth * 100)) for texts in BETTER.values() for t in texts for tenth in range(0, 11)]
    extra += [message_phrase(t) for t in ("Zjedź do boksu", "Ostatnie okrążenie", "Świetnie, utrzymaj tempo", "Płynniej na wyjściu z zakrętów")]
    return list(dict.fromkeys(session_phrases(range(1, 21), race=True) + extra))


def session_phrases(corners=range(1, 9), race=False):
    """Typowe frazy sesji – nagrywane z wyprzedzeniem, żeby w trakcie jazdy nie czekać na sieć."""
    phrases = [FIRST_LAP, *INVALID_LAP, START_PHRASE, FINISH_PHRASE, TARGETS_PHRASE, GO_PHRASE, LAST_MINUTE_PHRASE, TIME_OVER_PHRASE, DRILL_OVER_PHRASE, END_PHRASE, PIT_REMIND_PHRASE,
               PIT_DRIVE_THROUGH_PHRASE, PIT_STOPPED_PHRASE, PIT_DONE_PHRASE, PIT_MISMATCH_PHRASE,
               PIT_SERVICE_PHRASE, PIT_SERVICED_PHRASE, MANUAL_PIT_PHRASE]
    phrases += [assist_phrase(a, action, "applied") for a in ASSIST_WORDS for action in ("off", "up", "down")]
    for n in corners:
        for _, templates in HINTS:
            phrases += [_fill(t, n) for t in templates]
    for count in (3, 5, 10):
        phrases.append(countdown_phrase(count))
    if race:
        phrases += RACE_PHRASES + [position_phrase(n, better) for n in range(1, 13) for better in (True, False)]
        phrases += [penalty_phrase({"title": title, "seconds": s}) for title, s in (("Falstart", 10), ("Ścięcie toru", 3), ("Kontakt z autem", 5),
                                                                                   ("Brak obowiązkowego postoju", 30))]
    return list(dict.fromkeys(phrases))


START_PHRASE = "Cześć! Nagrywanie ruszyło. Powodzenia na torze."
FINISH_PHRASE = "Meta! Dobra robota."
TARGETS_PHRASE = "Brawo! Wszystkie kryteria tej sesji są spełnione."
LAST_MINUTE_PHRASE = "Została ostatnia minuta jazdy."
TIME_OVER_PHRASE = "Czas minął. Dokończ to okrążenie, potem zakończymy sesję."
DRILL_OVER_PHRASE = "Czas minął. Dokończ tę próbę, potem zakończymy sesję."
END_PHRASE = "Koniec jazdy. Dobra robota!"
GO_PHRASE = "Start!"
QUALIFY_PHRASE = "Kwalifikacje rozpoczęte. Liczy się najlepsze czyste okrążenie."
QUALIFY_MINUTE_PHRASE = "Została ostatnia minuta kwalifikacji."
RACE_PHRASE = "Czas na wyścig. Kliknij ikonę kierownicy i czekaj na światła."
LAST_LAP_PHRASE = "Ostatnie okrążenie."
PENALTY_CLEARED_PHRASE = "Instruktor zdjął karę. Jedź dalej."
RACE_PHRASES = [QUALIFY_PHRASE, QUALIFY_MINUTE_PHRASE, RACE_PHRASE, LAST_LAP_PHRASE, PENALTY_CLEARED_PHRASE]


def position_phrase(position, better):
    if position == 1:
        return "Prowadzisz w wyścigu."
    if position > len(ORDINALS):
        place = f"miejsce numer {position}"
    else:
        word = ORDINALS[position - 1]
        place = (word[:-1] + "e" if word.endswith("y") else word + "e") + " miejsce"
    return f"Awans na {place}." if better else f"Spadek na {place}."


def penalty_phrase(penalty):
    n = int(penalty["seconds"])
    reason = penalty.get("reason") if penalty.get("title") == "Kara instruktora" else penalty.get("title")
    return f"Kara: {n} {plural(n, 'sekunda', 'sekundy', 'sekund')}. {reason}".rstrip(" .") + "."


def cache_name(voice, text):
    _, rate, pitch = PRESETS.get(voice, ("", "", ""))
    return hashlib.sha1(f"{voice}|{rate}|{pitch}|{text}".encode("utf-8")).hexdigest()[:20] + ".mp3"


class Speaker:
    def __init__(self, data_dir=None, voice=DEFAULT_VOICE, runner=None, duck=0.25):
        self.queue = queue.Queue(maxsize=5)
        # Ściszanie gry na czas komunikatu (duck = poziom głośności gry, 1 = bez ściszania).
        self.ducker = None
        if runner is None and os.name == "nt" and duck < 1:
            from .ducking import Ducker, SharedDucker
            self.ducker = SharedDucker(Ducker(data_dir, duck))
        self.enabled = False
        self.voice = voice if voice in VOICES or voice == "system" else DEFAULT_VOICE
        self.cache = Path(data_dir) / "voice-cache" if data_dir else None
        self.neural_failed_at = None
        self.no_polish_voice = False
        self.runner = runner or self._speak
        self.talking = set()          # kto rozmawia (hold): trener milczy, żeby nie zagłuszać instruktora
        self.generation = {}          # klucz → numer najnowszego komunikatu (nowsza wskazówka zastępuje starszą)
        self.lock = threading.Lock()
        self.engine = "unknown"      # neural / windows / none – do panelu (sygnał życia)
        self.has_edge = False
        self.fallbacks = {}
        if runner is None and self.voice in VOICES:
            import importlib.util
            self.has_edge = importlib.util.find_spec("edge_tts") is not None
            if not self.has_edge:
                log.warning("Brak pakietu edge-tts – komunikaty głosowe syntezatorem Windows. Naturalny głos: "
                            "pip install -e \"./agent[voice]\" (wymaga internetu przy pierwszym użyciu frazy)")
        threading.Thread(target=self._loop, daemon=True, name="voice").start()
        if runner is None and os.name == "nt":
            threading.Thread(target=self._check, daemon=True, name="voice-check").start()

    def _check(self):
        """Przy starcie: czy jest czym mówić (głos neuronowy i/lub polski głos Windows) – bez mówienia."""
        polish = self._has_polish_sapi()
        self.no_polish_voice = not polish
        recorded = self.cache is not None and self.cache.is_dir() and next(self.cache.glob("*.mp3"), None) is not None
        self.engine = "neural" if (self.has_edge or recorded) and self.voice in VOICES else "windows" if polish else "none"
        if self.engine == "none":
            log.warning("Brak głosu: nie ma pakietu edge-tts ani polskiego głosu Windows – komunikaty nie będą czytane")
        elif self.engine == "neural" and not polish:
            log.info("Głos neuronowy (wymaga internetu); bez internetu komunikatów nie będzie – brak polskiego głosu Windows")

    @staticmethod
    def _has_polish_sapi():
        script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "if ($s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'pl-PL' }) { exit 0 } else { exit 3 }")
        try:
            return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                  creationflags=0x08000000, timeout=20, check=False).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def status(self):
        """Stan głosu dla panelu: silnik i ewentualny problem."""
        problem = ""
        if self.engine == "none":
            problem = "brak głosu: zainstaluj pakiet edge-tts (START-Stanowisko.bat) albo polski głos Windows"
        elif self._neural_paused():
            problem = ("głos neuronowy chwilowo niedostępny (internet)" +
                       ("" if not self.no_polish_voice else " i brak polskiego głosu Windows – komunikaty pomijane"))
        return {"engine": self.engine, "problem": problem}

    def say(self, text, ttl=None, key=None, always=False, fallback=None):
        """Kolejkuje komunikat. ttl – po ilu sekundach przestaje być aktualny; key – nowszy komunikat
        o tym samym kluczu unieważnia starszy, jeszcze nieprzeczytany. always – polecenia instruktora
        (wiadomość, zjazd do boksu, zmiana ABS/TC, odliczanie) są czytane także bez wskazówek głosowych sesji."""
        if not (self.enabled or always) or not text:
            return
        with self.lock:
            number = self.generation.get(key, 0) + 1 if key else 0
            if key:
                self.generation[key] = number
        text = str(text)
        if fallback:
            self.fallbacks = {text: fallback}      # wystarczy ostatni komunikat tego rodzaju
        if len(text) > 240:   # długa wiadomość: cięcie na granicy słowa, nie w połowie wyrazu
            text = text[:240].rsplit(" ", 1)[0].rstrip(",;:–-") + "…"
        item = (text, time.monotonic() + ttl if ttl else None, key, number)
        try:
            self.queue.put_nowait(item)
        except queue.Full:
            log.debug("Kolejka mowy pełna – pomijam: %s", text)

    def say_at(self, when, text, ttl=1.5):
        """Komunikat o czasie ściennym ``when`` (np. „Start!” na sygnał)."""
        timer = threading.Timer(max(0.0, when - time.time()), self.say, args=(text,), kwargs={"ttl": ttl, "always": True})
        timer.daemon = True
        timer.start()
        return timer

    def hold(self, who):
        self.talking.add(who)
        if self.ducker is not None:
            self.ducker.duck(who)

    def release(self, who):
        self.talking.discard(who)
        if self.ducker is not None:
            self.ducker.restore(who)

    def current(self, item):
        _, expires, key, number = item
        if expires is not None and time.monotonic() > expires:
            return False
        with self.lock:
            return not key or self.generation.get(key) == number

    def _loop(self):
        while True:
            item = self.queue.get()
            while self.talking:
                time.sleep(.1)
            if not self.current(item):
                log.debug("Komunikat nieaktualny – pomijam: %s", item[0])
                continue
            if self.ducker is not None:
                self.ducker.duck()        # gra ciszej, żeby komunikat przebił się przez silnik
            try:
                self.runner(item[0])
            except Exception as exc:  # brak syntezatora nie może przerwać sesji
                log.warning("Komunikat głosowy niedostępny: %s", exc)
            finally:
                if self.ducker is not None and self.queue.empty():
                    time.sleep(.3)            # kolejny komunikat tuż po – bez podgłaśniania pomiędzy
                    if self.queue.empty():
                        self.ducker.restore()

    def prepare(self, phrases):
        """Nagrywa frazy głosem neuronowym z wyprzedzeniem (w tle, bez blokowania jazdy)."""
        if os.name != "nt" or self.voice not in VOICES or self.cache is None or self._neural_paused():
            return None

        def one(text):
            if self._neural_paused():
                return
            try:
                self._neural_file(text)
            except Exception as exc:
                self.neural_failed_at = time.monotonic()   # bez sieci: nie próbujemy kolejnych fraz
                log.info("Przygotowanie fraz głosowych przerwane: %s", exc)

        def work():
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="voice-prepare") as pool:
                list(pool.map(one, phrases))
        thread = threading.Thread(target=work, daemon=True, name="voice-prepare")
        thread.start()
        return thread

    # ------------------------------------------------------------------ silniki
    def _speak(self, text):
        if os.name != "nt":
            return
        if self.voice in VOICES and self.cache is not None and (not self._neural_paused() or self.recorded(text)):
            try:
                self._play_mp3(self._neural_file(text))
                self.engine = "neural"
                return
            except Exception as exc:
                self.neural_failed_at = time.monotonic()
                log.warning("Głos neuronowy niedostępny (%s) – używam syntezatora Windows", exc)
        # Bez sieci nie nagramy nowej frazy, ale krótsza wersja tego samego komunikatu może już być nagrana.
        shorter = self.fallbacks.get(text)
        if shorter and self.no_polish_voice and self.recorded(shorter):
            self._play_mp3(self._neural_file(shorter))
            return
        if self.no_polish_voice:
            return
        if self._speak_sapi(text) == 3:
            self.no_polish_voice = True
            log.warning("Brak polskiego głosu Windows (Ustawienia → Czas i język → Mowa) – komunikaty głosowe "
                        "pominięte. Zainstaluj polski głos albo pakiet edge-tts: pip install -e \"./agent[voice]\"")

    def recorded(self, text):
        """Czy fraza jest już nagrana (paczka z centrali albo wcześniejsze użycie)."""
        path = self.cache / cache_name(self.voice, text) if self.cache else None
        return bool(path and path.exists() and path.stat().st_size > 0)

    def _neural_paused(self):
        return self.neural_failed_at is not None and time.monotonic() - self.neural_failed_at < NEURAL_RETRY_S

    def _neural_file(self, text):
        """Plik mp3 z frazą: z pamięci podręcznej albo nagrany teraz głosem neuronowym."""
        target = self.cache / cache_name(self.voice, text)
        if target.exists() and target.stat().st_size > 0:
            return target
        import edge_tts  # pakiet opcjonalny: pip install -e "./agent[voice]"
        self.cache.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.stem + f".{threading.get_ident()}.part")
        name, rate, pitch = PRESETS[self.voice]
        edge_tts.Communicate(text, name, rate=rate, pitch=pitch, connect_timeout=4, receive_timeout=10).save_sync(str(temporary))
        temporary.replace(target)
        self._trim_cache()
        return target

    def _trim_cache(self, keep=1500):
        try:
            files = sorted(self.cache.glob("*.mp3"), key=lambda p: p.stat().st_mtime)
        except FileNotFoundError:   # równoległe przygotowanie fraz właśnie usunęło plik
            return
        for old in files[:-keep]:
            old.unlink(missing_ok=True)

    @staticmethod
    def _play_mp3(path):
        """Odtwarzanie mp3 przez Windows MCI (bez dodatkowych pakietów); czeka na koniec frazy."""
        import ctypes

        mci = ctypes.windll.winmm.mciSendStringW
        alias = "racecoach_voice"

        def send(command):
            error = mci(command, None, 0, None)
            if error:
                raise RuntimeError(f"MCI {error}: {command.split()[0]}")

        mci(f"close {alias}", None, 0, None)   # pozostałość po przerwanym odtwarzaniu
        send(f'open "{path}" type mpegvideo alias {alias}')
        try:
            send(f"play {alias} wait")
        finally:
            mci(f"close {alias}", None, 0, None)

    @staticmethod
    def _speak_sapi(text, output=None):
        """Syntezator Windows z polskim głosem. Kod wyjścia 3 = brak polskiego głosu (nic nie powiedziano).
        ``output`` – plik WAV zamiast głośników (testy)."""
        safe = text.replace("'", "''")
        target = "$s.SetOutputToWaveFile('" + str(output).replace("'", "''") + "'); " if output else ""
        script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'pl-PL' } | "
                  "Sort-Object { $_.VoiceInfo.Name -notmatch 'Paulina' } | Select-Object -First 1; "
                  "if (-not $v) { exit 3 }; $s.SelectVoice($v.VoiceInfo.Name); $s.Rate = 0; $s.Volume = 100; "
                  + target + "$s.Speak('" + safe + "'); $s.Dispose()")
        return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                              creationflags=0x08000000, timeout=20, check=False).returncode
