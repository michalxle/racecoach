"""Droga do boksu po wezwaniu instruktora: linia alei serwisowej z plików toru.

Tor AC ma w ``ai/pit_lane.ai`` linię alei serwisowej (ten sam format co ``ai/fast_lane.ai``: nagłówek
4 × int32 – wersja, liczba punktów, …; potem na punkt x, y, z, odległość od początku, numer). Linia biegnie
w kierunku jazdy: pierwszy punkt to wjazd do alei, ostatni – wyjazd. Pozycja wjazdu na linii toru
(0..1, jak ``normalizedCarPosition``) to najbliższy punkt ``fast_lane.ai`` – z niej agent liczy,
ile metrów zostało do zjazdu.
"""
from __future__ import annotations

import math
import struct
from pathlib import Path

MAX_POINTS = 600      # linia dla aplikacji w grze (strzałki w alei)
MAP_POINTS = 120      # linia dla minimapy w nakładkach


def read_ai(path):
    """Punkty (x, y, z, odległość) z pliku .ai albo [] (brak pliku, inny format)."""
    try:
        data = Path(path).read_bytes()
        _, count, _, _ = struct.unpack_from("<4i", data)
        if not 2 <= count <= 200_000 or len(data) < 16 + count * 20:
            return []
        return [struct.unpack_from("<4f", data, 16 + i * 20) for i in range(count)]
    except (OSError, struct.error):
        return []


def track_folder(game_dir, track, layout=""):
    base = Path(game_dir) / "content/tracks" / track
    return base / layout if layout else base


def thin(points, limit):
    if len(points) <= limit:
        return list(points)
    step = len(points) / limit
    chosen = [points[int(i * step)] for i in range(limit)]
    return chosen + [points[-1]] if chosen[-1] is not points[-1] else chosen


def pit_guide(game_dir, track, layout=""):
    """Dane drogi do boksu dla sesji albo None (tor bez pit_lane.ai lub fast_lane.ai)."""
    folder = track_folder(game_dir, track, layout) / "ai"
    pit, fast = read_ai(folder / "pit_lane.ai"), read_ai(folder / "fast_lane.ai")
    if len(pit) < 5 or len(fast) < 10:
        return None
    total = fast[-1][3] or sum(math.dist((a[0], a[2]), (b[0], b[2])) for a, b in zip(fast, fast[1:]))
    if total <= 0:
        return None
    ex, _, ez, _ = pit[0]
    nearest = min(range(len(fast)), key=lambda i: (fast[i][0] - ex) ** 2 + (fast[i][2] - ez) ** 2)
    path = thin(pit, MAX_POINTS)
    small = thin(pit, MAP_POINTS)
    return {"entry_progress": round(fast[nearest][3] / total, 5), "length_m": round(total, 1),
            "x": [round(p[0], 2) for p in path], "y": [round(p[1], 2) for p in path], "z": [round(p[2], 2) for p in path],
            "map": {"x": [round(p[0], 1) for p in small], "z": [round(p[2], 1) for p in small]}}


def entry_distance(guide, progress):
    """Metry po linii toru do wjazdu do alei z bieżącej pozycji (0..1)."""
    if not guide:
        return None
    ahead = (guide["entry_progress"] - (progress or 0.0)) % 1.0
    return round(ahead * guide["length_m"])
