"""Podsumowanie jazdy, cel na następną i kryteria zaliczenia z liczb.

Zakręty z największą stratą i cel liczy stanowisko (racecoach_agent/coach/session.py: ride_summary) i przysyła z końcem jazdy.
Kryteria centrala sprawdza sama, z zapisanych okrążeń: zmiana zasad zaliczania okrążeń zmienia też ich wynik.
"""
from __future__ import annotations

import json

from fastapi import Depends

from .app import user
from .lap_rules import DRILL, PIT
from .race import attempt_result
from .targets import check


def criteria(db, attempt):
    """Kryteria sesji z planu dla tej próby; [] = sesja spoza planu albo bez kryteriów z liczb."""
    item = db.one("SELECT targets FROM plan_items WHERE id=?", (attempt["plan_item_id"],)) if attempt["plan_item_id"] else None
    targets = json.loads(item["targets"]) if item else []
    if not targets:
        return []
    laps = db.all("SELECT time_ms,valid,outlap,reason,offtracks FROM laps WHERE attempt_id=? ORDER BY lap_no", (attempt["id"],))
    hits = {r["kind"]: r["n"] for r in db.all("SELECT kind,COUNT(*) AS n FROM incidents WHERE attempt_id=? GROUP BY kind", (attempt["id"],))}
    return check(targets, [{"time_ms": l["time_ms"], "valid": bool(l["valid"]), "skip": l["outlap"] or l["reason"] in (PIT, DRILL)} for l in laps],
                 max(hits.get("offtrack", 0), sum(l["offtracks"] for l in laps)),
                 hits.get("contact_wall", 0) + hits.get("contact_car", 0), attempt["reference_ms"])


def met(db, attempt):
    """True/False, gdy sesja ma kryteria z liczb; inaczej None."""
    results = criteria(db, attempt)
    return all(r["done"] for r in results) if results else None


def next_goal(db, trainee_id, scenario):
    """Cel po ostatniej jeździe tym autem na tym torze: wpisany przez instruktora albo z podsumowania."""
    row = db.one("SELECT a.goal,a.summary FROM attempts a JOIN runs r ON r.id=a.run_id WHERE a.trainee_id=? AND a.status IN ('completed','interrupted') "
                 "AND (a.goal IS NOT NULL OR a.summary IS NOT NULL) AND json_extract(r.scenario,'$.track_id')=? "
                 "AND json_extract(r.scenario,'$.layout')=? AND json_extract(r.scenario,'$.car')=? ORDER BY a.created DESC LIMIT 1",
                 (trainee_id, scenario["track_id"], scenario["layout"], scenario["car"]))
    return (row["goal"] or json.loads(row["summary"] or "{}").get("goal") or "") if row else ""


def register_summary(app, db):
    @app.get("/api/attempts/{attempt_id}/summary")
    def attempt_summary(attempt_id: str, current=Depends(user)):
        from .training import can_read_attempt
        attempt = can_read_attempt(db, attempt_id, current, whole=True)
        summary = json.loads(attempt["summary"] or "{}")
        targets = criteria(db, attempt)
        return {"laps": summary.get("laps", 0), "vs": summary.get("vs", ""), "corners": summary.get("corners") or [], "drill": summary.get("drill"),
                "goal": attempt["goal"] or summary.get("goal") or "", "goal_edited": bool(attempt["goal"]), "targets": targets,
                "race": attempt_result(db, attempt),
                "met": all(t["done"] for t in targets) if targets else None,
                # Przed oceną w notatce bywa powód zakończenia jazdy, a nie uwaga instruktora.
                "note": attempt["note"] if json.loads(attempt["result"]).get("decision") else ""}

    app.state.attempt_handlers = {**getattr(app.state, "attempt_handlers", {}), "summary": attempt_summary}
