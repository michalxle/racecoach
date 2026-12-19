"""Droga do boksu po wezwaniu instruktora: linia alei serwisowej z plików toru.

Tor AC ma w ``ai/pit_lane.ai`` linię alei serwisowej (format jak ``ai/fast_lane.ai``: nagłówek 4 × int32 –
wersja, liczba punktów, …; na punkt x, y, z, odległość od początku, numer; dalej liczba i po 18 × float
szczegółów, w nich odległość linii od lewej [5] i prawej [6] krawędzi jezdni).

Linia alei zaczyna się i kończy na torze, kilkaset metrów przed zjazdem i za wyjazdem. Zjazd do alei to pierwszy
punkt, w którym linia wychodzi poza krawędź jezdni – od niego liczymy odległość, a minimapa pokazuje tylko
odcinek poza torem. Początek linii (dojazd) zostaje dla strzałek na asfalcie, które prowadzą z toru w aleję.
"""
from __future__ import annotations

import math
import struct
from pathlib import Path

MAX_POINTS = 600      # linia dla aplikacji w grze (strzałki w alei)
MAP_POINTS = 120      # linia dla minimapy w nakładkach
DEFAULT_BORDER = 6.0  # połowa szerokości jezdni, gdy plik toru jej nie podaje
GAP_M = 25.0          # krótszy powrót na jezdnię nie kończy alei (np. skrzyżowanie z drogą dojazdową)
MIN_LANE_M = 60.0     # krótszy odcinek poza jezdnią to nie aleja serwisowa
PAST_ENTRY_M = 80.0
MAX_START_M = 60.0    # linia alei zaczyna się na torze; dalej = plik skopiowany z innego toru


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


def read_borders(path, count):
    """Odległość linii od lewej i prawej krawędzi jezdni w każdym punkcie albo None (plik bez szczegółów)."""
    try:
        data = Path(path).read_bytes()
        offset = 16 + count * 20
        if struct.unpack_from("<i", data, offset)[0] != count:
            return None
        return [struct.unpack_from("<2f", data, offset + 4 + i * 72 + 20) for i in range(count)]
    except (OSError, struct.error):
        return None


def off_track(pit, fast, borders):
    """Dla każdego punktu alei: (czy leży poza jezdnią, odległość od linii toru, indeks punktu toru)."""
    result, near = [], None
    count = len(fast)
    for point in pit:
        # Pierwszy punkt szukany na całym torze, następne w pobliżu poprzedniego (tor może biec obok siebie).
        span = range(count) if near is None else (j % count for j in range(near - 12, near + 25))
        near = min(span, key=lambda j: (fast[j][0] - point[0]) ** 2 + (fast[j][2] - point[2]) ** 2)
        a, b = fast[near - 1], fast[(near + 1) % count]
        fx, fz, ox, oz = b[0] - a[0], b[2] - a[2], point[0] - fast[near][0], point[2] - fast[near][2]
        lateral = (fx * oz - fz * ox) / (math.hypot(fx, fz) or 1)   # + = w prawo od kierunku jazdy
        left, right = borders[near] if borders else (DEFAULT_BORDER, DEFAULT_BORDER)
        result.append((lateral > right if lateral > 0 else -lateral > left, math.hypot(ox, oz), near))
    return result


def lane_span(flags, pit):
    """Najdłuższy odcinek alei poza jezdnią (pierwszy, ostatni indeks); krótkie przerwy nie dzielą alei."""
    spans, start, last = [], None, None
    for i, out in enumerate(flags):
        if out:
            if start is None or math.dist(pit[last][:3:2], pit[i][:3:2]) > GAP_M:
                if start is not None:
                    spans.append((start, last))
                start = i
            last = i
    if start is not None:
        spans.append((start, last))
    if not spans:
        return None
    best = max(spans, key=lambda s: pit[s[1]][3] - pit[s[0]][3] or s[1] - s[0])
    return best if sum(math.dist(a[:3], b[:3]) for a, b in zip(pit[best[0]:best[1]], pit[best[0] + 1:best[1] + 1])) >= MIN_LANE_M else None


def pit_guide(game_dir, track, layout=""):
    """Dane drogi do boksu dla sesji albo None (tor bez alei serwisowej lub z plikiem alei innego toru)."""
    folder = track_folder(game_dir, track, layout) / "ai"
    pit, fast = read_ai(folder / "pit_lane.ai"), read_ai(folder / "fast_lane.ai")
    if len(pit) < 5 or len(fast) < 10:
        return None
    total = fast[-1][3] or sum(math.dist((a[0], a[2]), (b[0], b[2])) for a, b in zip(fast, fast[1:]))
    if total <= 0:
        return None
    points = off_track(pit, fast, read_borders(folder / "fast_lane.ai", len(fast)))
    if points[0][1] > MAX_START_M:
        return None
    span = lane_span([p[0] for p in points], pit)
    if span is None:
        return None
    first, last = span
    approach, lane = thin(pit[:first], MAX_POINTS // 2), thin(pit[first:last + 1], MAX_POINTS)
    path, small = approach + lane, thin(pit[first:last + 1], MAP_POINTS)
    return {"entry_progress": round(fast[points[first][2]][3] / total, 5), "length_m": round(total, 1),
            "entry_index": len(approach) + 1,   # od 1 – czyta to Lua
            "x": [round(p[0], 2) for p in path], "y": [round(p[1], 2) for p in path], "z": [round(p[2], 2) for p in path],
            "map": {"x": [round(p[0], 1) for p in small], "z": [round(p[2], 1) for p in small]}}


def entry_distance(guide, progress):
    """Metry po linii toru do wjazdu do alei z bieżącej pozycji (0..1)."""
    if not guide:
        return None
    ahead = (guide["entry_progress"] - (progress or 0.0)) % 1.0 * guide["length_m"]
    # Tuż za zjazdem gra jeszcze nie zgłasza alei – bez tego licznik pokazałby całe okrążenie.
    return 0 if guide["length_m"] - ahead < PAST_ENTRY_M else round(ahead)
