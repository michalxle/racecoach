"""Ćwiczenie jednego odcinka toru: kolejne próby i ocena 1–5 wobec wzorca.

Auto wraca przed zakręt samo (aplikacja Lua, CSP), a gdy gra na to nie pozwala, kursant jedzie całe okrążenia. Tutaj nie ma to
znaczenia: próba zaczyna się wjazdem na odcinek i kończy wyjazdem z niego. Ocena składa się z czasu (40%), punktu hamowania,
najniższej prędkości i miejsca pełnego gazu (po 20%); wyjazd poza tor daje najwyżej 2.
"""
from __future__ import annotations

from .coach import BRAKE_ON, THROTTLE_FULL

# Progi ocen 5, 4, 3, 2 (dalej 1): strata czasu w % odcinka, metry różnicy hamowania, km/h mniej w zakręcie, metry później z gazem.
LIMITS = {"time": (1, 2.5, 5, 9), "brake": (5, 12, 22, 35), "speed": (2, 5, 9, 15), "throttle": (5, 15, 30, 50)}
WEIGHTS = {"time": 4, "brake": 2, "speed": 2, "throttle": 2}
MIN_SAMPLES = 15
MAX_GAP = 0.02          # skok pozycji w próbie = powrót auta albo przerwa w danych
MAX_REPS = 200


def grade(kind, value):
    return next((5 - i for i, limit in enumerate(LIMITS[kind]) if value <= limit), 1)


def _at(points, s, key):
    for a, b in zip(points, points[1:]):
        if a["s"] <= s <= b["s"]:
            return a[key] + (b[key] - a[key]) * (s - a["s"]) / ((b["s"] - a["s"]) or 1)
    return points[0][key] if s < points[0]["s"] else points[-1][key]


def measure(points, start, end):
    """Czas odcinka i miejsca: początek hamowania, najniższa prędkość, pełny gaz za nią."""
    inside = [p for p in points if start <= p["s"] <= end]
    if len(inside) < 3:
        return None
    slow = min(range(len(inside)), key=lambda i: inside[i]["v"])
    braking = next((p["s"] for p in inside[:slow + 1] if p["b"] >= BRAKE_ON), None)
    throttle = next((p["s"] for p in inside[slow:] if p["g"] >= THROTTLE_FULL), None)
    return {"ms": _at(points, end, "t") - _at(points, start, "t"), "brake": braking, "speed": inside[slow]["v"], "throttle": throttle}


def trace_points(trace):
    points = [{"s": i / trace.n, "t": trace.t[i], "v": trace.v[i], "g": trace.g[i], "b": trace.b[i]} for i in range(trace.n)]
    return points + [{**points[0], "s": 1.0, "t": float(trace.time_ms)}]


def assess(own, target, length, offtrack=False):
    """(ocena 1–5, jedno zdanie) próby wobec wzorca."""
    loss = own["ms"] - target["ms"]
    values = {"time": loss / target["ms"] * 100 if target["ms"] else 0, "speed": target["speed"] - own["speed"]}
    if target["brake"] is not None:
        values["brake"] = 99 if own["brake"] is None else abs(own["brake"] - target["brake"]) * length
    if target["throttle"] is not None:
        values["throttle"] = 99 if own["throttle"] is None else (own["throttle"] - target["throttle"]) * length
    grades = {k: grade(k, v) for k, v in values.items()}
    score = round(sum(grades[k] * WEIGHTS[k] for k in grades) / sum(WEIGHTS[k] for k in grades))
    if offtrack:
        return min(score, 2), "Wyjazd poza tor. Zwolnij wcześniej i zmieść się w zakręcie."
    if score == 5:
        return score, "Bardzo dobrze, tak trzymaj."
    worst = min((k for k in ("brake", "speed", "throttle") if k in grades), key=lambda k: grades[k])
    if grades[worst] == 5:
        return score, "Jedź płynniej i bliżej linii wzorca."
    if worst == "brake":
        if own["brake"] is None:
            return score, "Zacznij hamować przed zakrętem, jak na wzorcu."
        meters = round(abs(own["brake"] - target["brake"]) * length)
        return score, f"Hamuj ok. {meters} m {'później' if own['brake'] < target['brake'] else 'wcześniej'}."
    if worst == "speed":
        return score, f"Przejedź środek zakrętu o ok. {round(values['speed'])} km/h szybciej."
    if own["throttle"] is None:
        return score, "Dodaj pełny gaz na wyjściu."
    return score, f"Dodaj pełny gaz ok. {round(values['throttle'])} m wcześniej."


class DrillTracker:
    def __init__(self, drill, reference=None, length=0):
        self.name, self.start, self.end = drill["name"], float(drill["start"]), float(drill["end"])
        self.length = reference.len_m if reference else float(length or 0)
        self.target = measure(trace_points(reference), self.start, self.end) if reference else None
        self.fixed = self.target is not None      # bez wzorca celem jest najlepsza własna próba
        self.reps = []
        self.points, self.offtrack = [], False

    def update(self, snap, t):
        """Kolejny odczyt; zwraca zakończoną próbę albo None. ``t`` to zegar stanowiska w ms – czas okrążenia cofa się z autem."""
        s = snap.spline
        before = self.points[-1]["s"] if self.points else None
        if before is not None and (s < before - .0005 or s - before > MAX_GAP):
            self.points, self.offtrack, before = [], False, None      # auto wróciło przed zakręt: próba od nowa
        if not self.start - MAX_GAP <= s <= self.end + MAX_GAP:
            self.points, self.offtrack = [], False
            return None
        if before is not None and s <= before:
            return None
        if s >= self.start:
            self.offtrack = self.offtrack or snap.tyres_out > 2
        self.points.append({"s": s, "t": float(t), "v": snap.speed_kmh, "g": snap.gas, "b": snap.brake})
        if s < self.end:
            return None
        points, offtrack, self.points, self.offtrack = self.points, self.offtrack, [], False
        if points[0]["s"] > self.start + .002 or len(points) < MIN_SAMPLES:
            return None
        return self._finish(points, offtrack)

    def _finish(self, points, offtrack):
        own = measure(points, self.start, self.end)
        if own is None or len(self.reps) >= MAX_REPS:
            return None
        rep = {"n": len(self.reps) + 1, "time_ms": round(own["ms"]), "offtrack": offtrack, "score": None, "delta_ms": None}
        if self.target is None:
            rep["text"] = "Wyjazd poza tor. Ta próba nie będzie wzorem." if offtrack else "Pierwsza próba zapisana. Następne porównamy z najlepszą."
        else:
            rep["score"], rep["text"] = assess(own, self.target, self.length, offtrack)
            rep["delta_ms"] = round(own["ms"] - self.target["ms"])
        if not self.fixed and not offtrack and (self.target is None or own["ms"] < self.target["ms"]):
            self.target = own
        self.reps.append(rep)
        return rep

    def summary(self):
        return {"name": self.name, "vs_reference": self.fixed, "reps": list(self.reps)}
