"""Postęp kursanta na jednym torze w jednym aucie: jeden punkt = jedna jazda.

Suche i mokre osobno, tak jak w rankingu. Tempo i powtarzalność liczą się z zaliczonych okrążeń, incydenty ze wszystkich pełnych.
"""
from __future__ import annotations

from statistics import mean, median

from fastapi import Depends, HTTPException, Query

from .app import user
from .coaching import COMBO, COND
from .lap_rules import DRILL, PIT

MIN_LAPS = 3        # z dwóch okrążeń nie widać powtarzalności


def progress(db, trainee_id, track, layout, car, cond):
    rows = db.all(f"SELECT a.id,a.created,json_extract(r.scenario,'$.title') AS title,l.time_ms,l.valid,l.offtracks FROM laps l "
                  f"JOIN attempts a ON a.id=l.attempt_id JOIN runs r ON r.id=a.run_id WHERE a.trainee_id=? AND {COMBO[0]}=? AND {COMBO[1]}=? "
                  f"AND {COMBO[2]}=? AND {COND}=? AND l.outlap=0 AND l.reason NOT IN (?,?) ORDER BY a.created,l.lap_no",
                  (trainee_id, track, layout, car, cond, PIT, DRILL))
    rides = {}
    for row in rows:
        rides.setdefault(row["id"], []).append(row)
    contacts = {r["attempt_id"]: r["n"] for r in db.all(
        "SELECT i.attempt_id,COUNT(*) AS n FROM incidents i JOIN attempts a ON a.id=i.attempt_id WHERE a.trainee_id=? "
        "AND i.kind IN ('contact_wall','contact_car') GROUP BY i.attempt_id", (trainee_id,))}
    out = []
    for attempt_id, laps in rides.items():
        times = [l["time_ms"] for l in laps if l["valid"]]
        middle = median(times) if times else None
        out.append({"attempt_id": attempt_id, "date": laps[0]["created"], "title": laps[0]["title"] or "", "laps": len(laps), "valid": len(times),
                    "best_ms": min(times, default=None), "median_ms": None if middle is None else round(middle),
                    # Średnie odchylenie od mediany: o tyle zwykle różni się okrążenie od typowego.
                    "spread_ms": round(mean(abs(t - middle) for t in times)) if len(times) >= MIN_LAPS else None,
                    "incidents": round((sum(l["offtracks"] for l in laps) + contacts.get(attempt_id, 0)) / len(laps) * 10, 1)})
    return out


def register_progress(app, db):
    @app.get("/api/trainees/{trainee_id}/progress")
    def trainee_progress(trainee_id: str, track: str = Query(max_length=100), car: str = Query(max_length=100), layout: str = Query("", max_length=100),
                         cond: str = Query("dry", pattern="^(dry|wet)$"), current=Depends(user)):
        if current["role"] == "trainee" and current["id"] != trainee_id:
            raise HTTPException(403, "Brak dostępu do postępów innego kursanta")
        return progress(db, trainee_id, track, layout, car, cond)
