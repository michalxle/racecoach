"""Wyścig widziany ze stanowiska: etap sesji gry, ścięcia toru z zyskiem i obowiązkowy postój.

Stanowisko tylko zgłasza zdarzenia. Propozycje kar i decyzje instruktora obsługuje centrala (backend: race.py).
"""
from __future__ import annotations

import time

from .laps import MAX_TYRES_OUT

PRACTICE, QUALIFY, RACE = 0, 1, 2     # typy sesji w pamięci gry
STAGES = {PRACTICE: "practice", QUALIFY: "qualify", RACE: "race"}
BACK_S = 1.0             # tyle auto musi jechać po torze, żeby uznać wyjazd za skończony
MIN_OUT_S = .3           # krótszy wyjazd to dotknięcie linii
GAIN_MS = 150            # zysk wobec wzorca, od którego wyjazd wygląda na ścięcie
KEPT = .95               # bez wzorca: prędkość, która prawie nie spadła w trakcie wyjazdu
MOVING_KMH, STOPPED_KMH = 20, 1


class CutWatch:
    """Wyjazd więcej niż dwoma kołami, który dał czas. Wyjazd ze stratą nie jest przewinieniem."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.reset()

    def reset(self):
        self.out = None

    def update(self, snap, delta_ms, lap_no, racing):
        """Zwraca {"progress", "gain_ms"} po powrocie na tor, jeżeli kierowca zyskał."""
        now = self.clock()
        if not racing or snap.in_pit or snap.in_pit_lane:
            self.reset()
            return None
        off = snap.tyres_out > MAX_TYRES_OUT
        if self.out is None:
            if off:
                self.out = {"since": now, "last": now, "progress": snap.spline, "delta": delta_ms, "lap": lap_no,
                            "speed": snap.speed_kmh, "slowest": snap.speed_kmh}
            return None
        out = self.out
        out["slowest"] = min(out["slowest"], snap.speed_kmh)
        if off:
            out["last"] = now
            return None
        if now - out["last"] < BACK_S:
            return None
        self.reset()
        if out["last"] - out["since"] < MIN_OUT_S:
            return None
        found = {"progress": round(min(1, max(0, out["progress"])), 4), "gain_ms": None}
        if out["delta"] is not None and delta_ms is not None and out["lap"] == lap_no:
            gain = int(out["delta"] - delta_ms)
            return {**found, "gain_ms": gain} if gain >= GAIN_MS else None
        # Bez wzorca albo przez linię mety różnicy nie ma z czym porównać: liczy się, czy kierowca zwolnił.
        return found if out["speed"] >= MOVING_KMH and out["slowest"] >= out["speed"] * KEPT else None


class StopWatch:
    """Postój w boksie na okrążeniu wyścigu. Przed pierwszym ruszeniem auto też stoi w boksie, więc się nie liczy."""

    def __init__(self):
        self.moved = False
        self.lap = self.done = False

    def update(self, snap, racing):
        if not racing:
            self.moved = False
        elif not (snap.in_pit or snap.in_pit_lane):
            self.moved = self.moved or snap.speed_kmh > MOVING_KMH
        elif self.moved and snap.in_pit and snap.speed_kmh < STOPPED_KMH:
            self.mark()

    def mark(self):
        self.lap = self.done = True

    def take_lap(self):
        found, self.lap = self.lap, False
        return found


class RaceFeed:
    """Kolejność i różnice z centrali oraz komentarz: tylko ważne zdarzenia."""

    FRESH_S = 5.0        # starszych danych nie pokazujemy (przerwa w połączeniu)
    HOLD_S = 4.0         # nowe miejsce musi się utrzymać, zanim o nim powiemy

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.data, self.received = None, None
        self.said = self.candidate = self.candidate_at = None
        self.penalties = None

    def receive(self, data, attempt_id):
        """Zwraca listę zdarzeń: ("position", miejsce, lepiej) i ("penalty", kara)."""
        if not data or data.get("attempt_id") != attempt_id:
            self.data = None
            return []
        now = self.clock()
        self.data, self.received = data, now
        events = []
        if data.get("stage") != "race":
            self.said = self.candidate = None
            return events
        known = {p["id"]: p["seconds"] for p in data.get("penalties") or []}
        for p in data.get("penalties") or []:
            if (self.penalties or {}).get(p["id"]) != p["seconds"]:
                events.append(("penalty", p))
        self.penalties = known
        position = data.get("position")
        if position is None:
            return events
        if position != self.candidate:
            self.candidate, self.candidate_at = position, now
        if self.said is None or (position != self.said and now - self.candidate_at >= self.HOLD_S):
            if self.said is not None:
                events.append(("position", position, position < self.said))
            # Pierwsza kolejność po starcie też musi się ustalić, ale jej nie ogłaszamy.
            if self.said is not None or now - self.candidate_at >= self.HOLD_S:
                self.said = position
        return events

    def state(self):
        if self.data is None or self.clock() - self.received > self.FRESH_S:
            return None
        return self.data
