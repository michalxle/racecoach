"""Filtr kontaktów zgłaszanych przez aplikację Lua RaceCoach Ghost (``ac.onCarCollision``).

CSP zgłasza kolizję także przy najechaniu na tarkę, trawę albo żwir. Lua oznacza każdą kolizję nie
z autem jako „bariera”, więc bez filtra kontakty z barierą pojawiały się w tych samych miejscach co
wyjazdy poza tor. Agent czyta fizykę 100 razy na sekundę, więc rozstrzyga tutaj, w Pythonie: kontakt
z barierą liczy się tylko przy wyraźnym uderzeniu w krótkim oknie po zgłoszeniu:

- przyrost uszkodzeń auta (``physics.damage``, w AC carDamage) albo
- szczyt przeciążenia poziomego powyżej progu (uderzenie, nie hamowanie) albo
- nagły spadek prędkości bez hamowania.

Zgłoszenia tego samego rodzaju blisko w czasie i miejscu (jedno uderzenie to często seria zdarzeń)
są łączone w jedno. Kontakty z innym autem nie wymagają progu uderzenia, ale też są łączone.
Progi są stałymi modułu do strojenia na stanowisku.
"""
from __future__ import annotations

import math
import time
from collections import deque

IMPACT_G = 3.5        # szczyt przeciążenia poziomego [g]; mocne hamowanie auta drogowego/GT to ok. 1–2 g
DROP_KMH = 15.0       # spadek prędkości w DROP_WINDOW_S bez hamowania
DROP_WINDOW_S = 0.3
BRAKE_LIMIT = 0.3     # powyżej tego pedału spadek prędkości przypisujemy hamowaniu
DAMAGE_MIN = 0.01     # przyrost sumy uszkodzeń
WINDOW_S = 0.5        # obserwacja po zgłoszeniu
BEFORE_S = 0.3        # prędkość i uszkodzenia sprzed zgłoszenia
DEDUPE_S = 2.0
DEDUPE_M = 30.0
HISTORY_S = 2.0


class ContactFilter:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.history = deque()   # (t, speed_kmh, g_poziome, hamulec, suma_uszkodzeń)
        self.pending = []        # (t0, zdarzenie)
        self.recent = []         # (t, kind, x, z) – zgłoszone, do łączenia duplikatów
        self.rejected = 0        # odrzucone (tarki, trawa, żwir) – do diagnostyki

    def feed(self, speed_kmh, acc_x, acc_z, brake, damage, now=None):
        """Odczyt fizyki z pętli agenta (``physics.acceleration`` w g, ``physics.damage`` – 5 stref)."""
        now = self.clock() if now is None else now
        total = sum(float(d) for d in damage) if damage is not None else 0.0
        self.history.append((now, float(speed_kmh), math.hypot(float(acc_x), float(acc_z)), float(brake), total))
        while self.history and now - self.history[0][0] > HISTORY_S:
            self.history.popleft()

    def add(self, events, now=None):
        now = self.clock() if now is None else now
        for event in events:
            self.pending.append((now, event))

    def take(self, now=None):
        """Potwierdzone kontakty (po upływie okna obserwacji)."""
        now = self.clock() if now is None else now
        ready = [(t0, e) for t0, e in self.pending if now - t0 >= WINDOW_S]
        self.pending = [(t0, e) for t0, e in self.pending if now - t0 < WINDOW_S]
        out = []
        for t0, event in ready:
            if event.get("kind") == "contact_wall" and not self.impact(t0):
                self.rejected += 1
                continue
            if self.duplicate(t0, event):
                continue
            self.recent.append((t0, event.get("kind"), event.get("x", 0.0), event.get("z", 0.0)))
            out.append(event)
        self.recent = [r for r in self.recent if now - r[0] <= DEDUPE_S + WINDOW_S]
        return out

    def impact(self, t0):
        before = [h for h in self.history if t0 - BEFORE_S <= h[0] <= t0]
        after = [h for h in self.history if t0 <= h[0] <= t0 + WINDOW_S]
        if not after:
            return False
        # Uszkodzenia sprzed zgłoszenia (ściśle wcześniej): gra może je zapisać w tej samej klatce co kolizję.
        earlier = [h[4] for h in before if h[0] < t0]
        damage_before = min(earlier) if earlier else after[0][4]
        if max(h[4] for h in after) - damage_before > DAMAGE_MIN:
            return True
        if max(h[2] for h in self.history if t0 - .05 <= h[0] <= t0 + WINDOW_S) >= IMPACT_G:
            return True
        speed_before = max((h[1] for h in before), default=after[0][1])
        quick = [h for h in after if h[0] <= t0 + DROP_WINDOW_S]
        braking = max((h[3] for h in before + quick), default=0.0) > BRAKE_LIMIT
        drop = speed_before - min(h[1] for h in quick) if quick else 0.0
        return drop >= DROP_KMH and not braking

    def duplicate(self, t0, event):
        for t, kind, x, z in self.recent:
            if kind == event.get("kind") and abs(t0 - t) <= DEDUPE_S and \
                    math.hypot(event.get("x", 0.0) - x, event.get("z", 0.0) - z) <= DEDUPE_M:
                return True
        return False
