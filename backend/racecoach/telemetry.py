from __future__ import annotations

import bisect
import hashlib
import json
import time
import zlib

from fastapi import HTTPException

from .db import dump


def store_chunk(db, attempt_id, chunk_id, samples):
    raw = dump(samples).encode()
    checksum = hashlib.sha256(raw).hexdigest()
    with db.transaction() as c:
        previous = c.execute("SELECT checksum FROM telemetry_chunks WHERE attempt_id=? AND chunk_id=?", (attempt_id, chunk_id)).fetchone()
        if previous:
            if previous[0] != checksum:
                raise HTTPException(409, "Ten identyfikator porcji zawiera inne dane")
            return False
        attempt = c.execute("SELECT last_seq,status FROM attempts WHERE id=?", (attempt_id,)).fetchone()
        if not attempt:
            raise HTTPException(404, "Nie znaleziono próby")
        if samples[0]["seq"] <= attempt["last_seq"]:
            raise HTTPException(409, "Porcje telemetrii muszą być wysyłane w kolejności")
        previous_chunk = c.execute("SELECT data FROM telemetry_chunks WHERE attempt_id=? ORDER BY last_seq DESC LIMIT 1", (attempt_id,)).fetchone()
        if previous_chunk:
            previous_sample = json.loads(zlib.decompress(previous_chunk[0]))[-1]
            if samples[0]["t"] < previous_sample["t"] or samples[0]["lap"] < previous_sample["lap"]:
                raise HTTPException(409, "Czas lub numer okrążenia cofnął się między porcjami; rozpocznij nową próbę")
        c.execute("INSERT INTO telemetry_chunks VALUES (?,?,?,?,?,?,?,?)", (attempt_id, chunk_id, samples[0]["seq"], samples[-1]["seq"], len(samples), checksum, zlib.compress(raw), time.time()))
        c.execute("UPDATE attempts SET last_seq=? WHERE id=?", (samples[-1]["seq"], attempt_id))
    return True


def load_samples(db, attempt_id):
    rows = db.all("SELECT data FROM telemetry_chunks WHERE attempt_id=? ORDER BY first_seq", (attempt_id,))
    result = []
    for row in rows:
        result.extend(json.loads(zlib.decompress(row["data"])))
    return result


def interpolate(samples, progress):
    positions = [p["progress"] for p in samples]
    i = bisect.bisect_left(positions, progress)
    if i == 0:
        return samples[0]
    if i == len(samples):
        return samples[-1]
    a, b = samples[i - 1], samples[i]
    ratio = (progress - a["progress"]) / max(1e-12, b["progress"] - a["progress"])
    keys = ("t", "x", "y", "z", "speed", "throttle", "brake", "steer", "rpm")
    return {**a, **{k: a[k] + (b[k] - a[k]) * ratio for k in keys}, "progress": progress}


def assign_wrapped_tails(samples):
    """Przenosi koniec okrążenia z już przewiniętą pozycją do następnego okrążenia.

    W AC zero linii toru (normalizedCarPosition) leży kilka metrów przed linią pomiaru czasu,
    więc pozycja wraca do 0 kilka klatek przed zwiększeniem licznika okrążeń. Granicą okrążenia
    w analizie jest przewinięcie pozycji; przesuwany jest tylko ogon (do zmiany numeru okrążenia),
    żeby wyjazd z boksu przed linią startu nie został pocięty.
    """
    result = list(samples)
    start = 0
    while start < len(result):
        end = start
        while end < len(result) and result[end]["lap"] == result[start]["lap"]:
            end += 1
        wrap = None
        for i in range(start + 1, end):
            if result[i - 1]["progress"] > .95 and result[i]["progress"] < .05:
                wrap = i
        if wrap is not None and all(p["progress"] < .05 for p in result[wrap:end]):
            for i in range(wrap, end):
                result[i] = {**result[i], "lap": result[i]["lap"] + 1}
        start = end
    return result


def trim_head(points):
    """Usuwa początek okrążenia sprzed linii pomiaru (pola startowe za linią, wyjazd z boksu).

    Po starcie wyścigu na serwerze auto stoi za linią (pozycja ~0,97) w tym samym okrążeniu AC,
    które po przejechaniu linii trwa dalej od 0. Bez obcięcia takie okrążenie nie jest monotoniczne
    i nie nadaje się do analizy. Obcinany jest tylko krótki fragment w całości przed linią.
    """
    for i in range(1, len(points)):
        if points[i - 1]["progress"] > .9 and points[i]["progress"] < .1:
            head = points[:i]
            if all(p["progress"] > .9 for p in head) and len(head) < len(points) - 10:
                return points[i:]
            break
    return points


def split_laps(samples):
    samples = assign_wrapped_tails(samples)
    groups = {}
    for index, current in enumerate(samples):
        if index:
            before = samples[index - 1]
            gap = current["progress"] + 1 - before["progress"]
            if current["lap"] == before["lap"] + 1 and before["progress"] > .95 and current["progress"] < .05 and 0 < gap < .05 and current["t"] - before["t"] < .5:
                fraction = (1 - before["progress"]) / gap
                boundary = {**before, "t": before["t"] + fraction * (current["t"] - before["t"]), "progress": 1.0}
                groups.setdefault(before["lap"], []).append(boundary)
                groups.setdefault(current["lap"], []).append({**boundary, "lap": current["lap"], "progress": 0.0})
        groups.setdefault(current["lap"], []).append(current)
    result = []
    for lap, points in sorted(groups.items()):
        points = trim_head(points)
        monotonic = all(b["progress"] >= a["progress"] - .0001 for a, b in zip(points, points[1:]))
        gap = max((b["t"] - a["t"] for a, b in zip(points, points[1:])), default=0)
        position_gap = max((b["progress"] - a["progress"] for a, b in zip(points, points[1:])), default=0)
        time_ordered = all(b["t"] >= a["t"] for a, b in zip(points, points[1:]))
        complete = len(points) > 10 and points[0]["progress"] <= .002 and points[-1]["progress"] >= .998 and monotonic and time_ordered and points[-1]["t"] > points[0]["t"]
        data_ok = complete and gap <= .5 and position_gap <= .04
        usable = data_ok and all(p["valid"] for p in points)
        result.append({"lap": lap, "duration": points[-1]["t"] - points[0]["t"], "complete": complete,
                       "usable": usable, "data_ok": data_ok, "samples": len(points), "max_gap": gap,
                       "validity": "telemetry_only", "points": points})
    return result


def select_lap(laps, number=None, any_usable=False):
    """Okrążenie do analizy: wskazane albo najszybsze zaliczone. Z ``any_usable`` (gdy zaliczonego nie ma) także
    najszybsze niezaliczone – kursant widzi, gdzie traci, choć czas się nie liczy. Wyjazdowego nie wybieramy nigdy."""
    usable = [lap for lap in laps if lap["usable"]]
    if number is not None:
        found = next((lap for lap in usable if lap["lap"] == number), None)
        if found:
            return found
        raise HTTPException(422, "Wybrane okrążenie jest niepełne albo ma niewiarygodne dane")
    usable = [lap for lap in usable if not lap.get("outlap")]
    usable = [lap for lap in usable if lap.get("counted", True)] or (usable if any_usable else [])
    if not usable:
        raise HTTPException(422, "Brak pełnego okrążenia z ciągłymi danymi do porównania")
    return min(usable, key=lambda lap: lap["duration"])


def section_metrics(points, section):
    start, end = section["start"], section["end"]
    a, b = interpolate(points, start), interpolate(points, end)
    inside = [a] + [p for p in points if start < p["progress"] < end] + [b]
    # Two consecutive samples above threshold reduce noise from a single reading.
    braking = next((p["progress"] for p, q in zip(inside, inside[1:]) if p["brake"] >= .05 and q["brake"] >= .05), None)
    return {"duration": b["t"] - a["t"], "entry_speed": a["speed"], "min_speed": min(p["speed"] for p in inside),
            "exit_speed": b["speed"], "brake_start": braking, "peak_brake": max(p["brake"] for p in inside)}


def analyze(current, reference, sections, length):
    values = []
    accumulated = 0.0
    for section in sections:
        own = section_metrics(current["points"], section)
        target = section_metrics(reference["points"], section)
        delta = own["duration"] - target["duration"]
        accumulated += delta
        values.append({**section, "current": own, "reference": target, "delta": delta, "accumulated": accumulated,
                       "brake_difference_m": (own["brake_start"] - target["brake_start"]) * length
                       if own["brake_start"] is not None and target["brake_start"] is not None else None})
    def plot(lap):
        points = lap["points"]
        stride = max(1, len(points) // 1600)
        chosen = points[::stride]
        if chosen[-1] is not points[-1]:
            chosen.append(points[-1])
        return [{**p, "t": p["t"] - points[0]["t"], "distance": p["progress"] * length} for p in chosen]
    return {"sections": values, "current": plot(current), "reference": plot(reference),
            "duration": current["duration"], "reference_duration": reference["duration"],
            "delta": current["duration"] - reference["duration"],
            # Suma delt sekcji (telemetria); może się różnić od delta o błąd granicy okrążenia, gdy
            # duration pochodzi z czasu gry (training.timed_laps).
            "telemetry_delta": current.get("telemetry_duration", current["duration"])
            - reference.get("telemetry_duration", reference["duration"]),
            "time_source": current.get("time_source", "telemetry"),
            "lap": current["lap"], "reference_lap": reference["lap"],
            "quality": {"current_samples": current["samples"], "reference_samples": reference["samples"],
                        "max_gap": max(current["max_gap"], reference["max_gap"]), "validity": "telemetry_only"}}


def lap_coverage(lap):
    points = lap["points"]
    return (points[-1]["progress"] - points[0]["progress"]) if points else 0.0


def pick_single_lap(laps, number=None):
    """Okrążenie do analizy bez porównania: wskazane (także niepełne lub nieważne), inaczej najszybsze
    pełne, a gdy żadnego nie ma – to z największym przejechanym fragmentem toru."""
    if number is not None:
        found = next((lap for lap in laps if lap["lap"] == number), None)
        if found is None:
            raise HTTPException(422, "Nie ma takiego okrążenia w tej próbie")
        return found
    complete = [lap for lap in laps if lap["complete"] and not lap.get("outlap")] or [lap for lap in laps if lap["complete"]]
    if complete:
        return min(complete, key=lambda lap: lap["duration"])
    candidates = [lap for lap in laps if len(lap["points"]) > 10]
    if not candidates:
        raise HTTPException(422, "Za mało danych z jazdy do analizy (żaden fragment okrążenia nie ma ciągłych odczytów)")
    return max(candidates, key=lap_coverage)


def forward_points(points):
    """Punkty z rosnącą pozycją na torze (bez cofnięć np. po obrocie albo powrocie do boksu)."""
    result = []
    for p in points:
        if not result or p["progress"] >= result[-1]["progress"] - .0001:
            result.append(p)
    return result


def analyze_single(lap, sections, length):
    """Analiza jednego okrążenia bez wzorca: wykresy, sekcje przejechane w całości, czas i jakość danych.

    Kształt odpowiedzi jak w ``analyze`` (wzorzec = to samo okrążenie, delta 0), z ``single=True``, żeby
    panel ukrył elementy porównania. Sekcje spoza przejechanego fragmentu są pomijane.
    """
    points = forward_points(lap["points"])
    lo, hi = (points[0]["progress"], points[-1]["progress"]) if points else (0.0, 0.0)
    values = []
    for section in sections:
        if section["start"] < lo - .002 or section["end"] > hi + .002:
            continue
        own = section_metrics(points, section)
        values.append({**section, "current": own, "reference": own, "delta": 0.0, "accumulated": 0.0,
                       "brake_difference_m": None})
    stride = max(1, len(points) // 1600)
    chosen = points[::stride]
    if chosen and chosen[-1] is not points[-1]:
        chosen.append(points[-1])
    plot = [{**p, "t": p["t"] - points[0]["t"], "distance": p["progress"] * length} for p in chosen]
    duration = points[-1]["t"] - points[0]["t"] if points else 0.0
    if lap["complete"]:
        duration = lap["duration"]
    return {"sections": values, "current": plot, "reference": plot, "duration": duration,
            "reference_duration": duration, "delta": 0.0, "telemetry_delta": 0.0,
            "time_source": lap.get("time_source", "telemetry"), "lap": lap["lap"], "reference_lap": lap["lap"],
            "single": True, "partial": not lap["complete"], "valid": lap.get("counted", all(p.get("valid", True) for p in lap["points"])), "outlap": bool(lap.get("outlap")),
            "reason": lap.get("reason", ""),
            "coverage": [round(lo, 4), round(hi, 4)],
            "quality": {"current_samples": lap["samples"], "reference_samples": lap["samples"],
                        "max_gap": lap["max_gap"], "validity": "telemetry_only"}}
