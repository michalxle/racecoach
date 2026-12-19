"""Czas jazdy z karty scenariusza: zapowiedź ostatniej minuty, dokończenie okrążenia i koniec sesji.

Zegar liczy samą jazdę: rusza, gdy auto pierwszy raz ruszy, i stoi w czasie pauzy. Zegar gry biegnie także w menu i zaczyna
się od nowa po przeładowaniu w boksie, dlatego nie nadaje się do zakończenia sesji."""
from __future__ import annotations

import time

LAST_MINUTE_S = 60
FINISH_LAP_S = 300        # najdłuższe czekanie na dokończenie okrążenia…
LAP_MARGIN = 1.3          # …a na długich torach najlepsze okrążenie z zapasem


class RideClock:
    def __init__(self, minutes, clock=time.monotonic):
        self.limit = minutes * 60
        self.clock = clock
        self.driven = 0.0
        self.last = None
        self.moved = self.warned = False
        self.over_at = self.lap = None

    def update(self, driving, speed, lap, stopped_in_pits, best_ms=None):
        """"minute" – została minuta, "over" – czas minął, "end" – można kończyć; poza tym "".
        ``driving``: gra działa (bez pauzy), ``lap``: numer okrążenia, ``stopped_in_pits``: auto stoi w boksie."""
        now = self.clock()
        elapsed, self.last = now - (self.last if self.last is not None else now), now
        if self.over_at is not None:
            wait = max(FINISH_LAP_S, LAP_MARGIN * (best_ms or 0) / 1000)
            return "end" if lap != self.lap or stopped_in_pits or now - self.over_at >= wait else ""
        if not driving:
            return ""
        self.moved = self.moved or speed > 5
        if not self.moved:
            return ""
        self.driven += min(elapsed, 1.0)
        if self.driven >= self.limit:
            self.over_at, self.lap = now, lap
            return "over"
        if not self.warned and self.limit > 2 * LAST_MINUTE_S and self.limit - self.driven <= LAST_MINUTE_S:
            self.warned = True
            return "minute"
        return ""
