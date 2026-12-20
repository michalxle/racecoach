"""Wykrywanie ukończonych okrążeń i wyjazdów poza tor z kolejnych odczytów Shared Memory."""

from __future__ import annotations

from dataclasses import dataclass, field

from .snapshot import AC_LIVE, AcSnapshot

# Zasada AC (ALLOWED_TYRES_OUT=2): więcej niż 2 koła poza torem = wyjazd.
MAX_TYRES_OUT = 2
# Ile odczytów czekać na aktualizację iLastTime po zmianie completedLaps.
LAST_TIME_WAIT_SAMPLES = 5


# Kiedy okrążenie się nie liczy – te same zasady ma centrala (lap_rules.py); tu dają wynik od razu na ekranie.
DEFAULT_RULES = {"offtrack": True, "tyres_out": MAX_TYRES_OUT, "kerb": False, "kerb_limit": 0, "wall": False, "car": False}


def lap_verdict(facts, rules):
    """(czy okrążenie się liczy, powód). Wyjazd z boksu i pit stop nie liczą się nigdy."""
    rules = {**DEFAULT_RULES, **(rules or {})}
    if facts.get("pit"):
        return False, "boks"
    if facts.get("drill"):
        return False, "ćwiczenie zakrętu"     # auto wracało przed zakręt, więc czas okrążenia nic nie znaczy
    if rules["offtrack"] and facts.get("tyres_out", 0) > rules["tyres_out"]:
        return False, "poza torem"
    if rules["wall"] and facts.get("wall"):
        return False, "uderzenie w barierę"
    if rules["car"] and facts.get("car"):
        return False, "kontakt z autem"
    if rules["kerb"] and facts.get("kerb", 0) > rules["kerb_limit"]:
        return False, "jazda po tarce"
    return True, ""


@dataclass
class LapEvent:
    lap_no: int
    time_ms: int
    valid: bool
    offtracks: int
    reason: str = ""  # dlaczego nieważne: "poza torem", "boks"
    outlap: bool = False  # wyjazd z boksu na początku sesji – nie jest okrążeniem wyścigu
    facts: dict = field(default_factory=dict)   # co się wydarzyło na okrążeniu (do oceny według zasad)


class LapTracker:
    def __init__(self, rules: dict | None = None) -> None:
        self.rules = {**DEFAULT_RULES, **(rules or {})}
        self.reset()

    def note(self, kind: str) -> None:
        """Kontakt z barierą/autem albo najazd na tarkę na bieżącym okrążeniu."""
        self._facts[kind] = self._facts.get(kind, 0) + 1

    @property
    def outlap(self) -> bool:
        """Bieżące okrążenie to wyjazd z boksu na początku sesji."""
        return self._lap_outlap

    def reset(self) -> None:
        self._completed: int | None = None
        self._segment: int | None = None
        self._last_ms_seen = 0
        self._pending: int | None = None   # numer okrążenia czekający na iLastTime
        self._pending_wait = 0
        self._facts: dict = {}
        self._lap_offtracks = 0
        self._lap_outlap = False
        self._was_out = False
        self.lap_no = 0
        self.lap_from_pit = False   # bieżące okrążenie zaczęło się w boksie / alei serwisowej

    def update(self, s: AcSnapshot) -> tuple[list[LapEvent], int]:
        """Zwraca (ukończone okrążenia, liczba nowych wyjazdów poza tor)."""
        laps: list[LapEvent] = []
        new_offtracks = 0
        if s.status != AC_LIVE:
            return laps, 0

        if self._completed is None or s.completed_laps < self._completed or s.segment != self._segment:
            # pierwszy odczyt albo nowa sesja w grze (np. start wyścigu po rozgrzewce): niedokończone
            # okrążenie poprzedniej sesji przepada, kolejne liczą się od nowa
            self._completed = s.completed_laps
            self._segment = s.segment
            self._last_ms_seen = s.last_ms
            self._pending = None
            self._start_lap(s, first=True)
            return laps, 0

        # wyjazdy poza tor w trakcie okrążenia
        if s.tyres_out > self._facts.get("tyres_out", 0):
            self._facts["tyres_out"] = s.tyres_out
        out = s.tyres_out > MAX_TYRES_OUT
        if out and not self._was_out:
            self._lap_offtracks += 1
            new_offtracks += 1
        self._was_out = out
        if s.in_pit_lane or s.in_pit:
            self._facts["pit"] = True
            self.lap_from_pit = True

        if s.completed_laps > self._completed and self._pending is None:
            self._pending = s.completed_laps
            self._pending_wait = 0
            self._finished_flags = (self._facts, self._lap_offtracks, self._lap_outlap)
            self._completed = s.completed_laps
            # nowe okrążenie zaczyna się od zera
            self._start_lap(s)

        if self._pending is not None:
            self._pending_wait += 1
            if s.last_ms != self._last_ms_seen or self._pending_wait >= LAST_TIME_WAIT_SAMPLES:
                facts, offtracks, outlap = self._finished_flags
                valid, reason = lap_verdict(facts, self.rules)
                if s.last_ms > 0:
                    self.lap_no += 1
                    laps.append(LapEvent(self.lap_no, s.last_ms, valid, offtracks, reason, outlap, dict(facts)))
                self._last_ms_seen = s.last_ms
                self._pending = None
        return laps, new_offtracks

    def _start_lap(self, s: AcSnapshot, first: bool = False) -> None:
        self._facts = {}
        self._lap_offtracks = 0
        self.lap_from_pit = s.in_pit or s.in_pit_lane
        self._lap_outlap = first and self.lap_from_pit
        if self._lap_outlap:
            self._facts["pit"] = True  # okrążenie wyjazdowe z boksu
        self._was_out = s.tyres_out > MAX_TYRES_OUT
