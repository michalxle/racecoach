"""Ekran stanowiska: przejazdy i analiza dla osoby przy stanowisku oraz wspólna analiza z instruktorem.

Ekran otwiera się na komputerze stanowiska (agent podaje go pod http://127.0.0.1:31399/stanowisko
i przekazuje zapytania do centrali z tokenem stanowiska). Stanowisko widzi:
- przejazdy, które odbyły się na nim,
- wzorce ćwiczeń (to samo, co kursant widzi jako wzorzec),
- przejazdy, które instruktor właśnie pokazuje we wspólnej analizie.

Wspólna analiza to wspólny stan wyboru (przejazd, okrążenie, wzorzec, sekcja, pozycja kursora):
zmienia go instruktor w panelu albo osoba przy stanowisku, a druga strona podąża za zmianą.
"""
from __future__ import annotations

import json
import threading
import time

from fastapi import Depends, HTTPException

from .app import instructor, require_row, station
from .db import LIGHT_SCENARIO, dump
from .lap_rules import best_times
from .models import OverlayLayout, ReviewUpdate

PSEUDO = {"id": "station-screen", "role": "instructor"}
REVIEW_FIELDS = ("attempt_id", "reference_id", "lap", "reference_lap", "section", "progress")


class Reviews:
    """Stan wspólnej analizy każdego stanowiska (w pamięci centrali; po restarcie zaczyna się od nowa)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.items = {}

    def get(self, station_id):
        with self.lock:
            return dict(self.items.get(station_id) or {"active": False, "v": 0})

    def update(self, station_id, patch, by):
        with self.lock:
            current = self.items.get(station_id) or {"active": False, "v": 0}
            current = {**current, **{k: v for k, v in patch.items() if k in REVIEW_FIELDS or k == "active"}}
            current.update(v=current.get("v", 0) + 1, by=by, updated=time.time())
            self.items[station_id] = current
            return dict(current)


def register_station_screen(app, db):
    reviews = Reviews()
    app.state.reviews = reviews

    def shared(station_id):
        """Przejazdy pokazywane teraz we wspólnej analizie tego stanowiska."""
        review = reviews.get(station_id)
        if not review.get("active"):
            return set()
        return {review.get("attempt_id"), review.get("reference_id")} - {None}

    def visible(source, attempt_id):
        record = require_row(db, "attempts", attempt_id)
        if record["station_id"] == source["id"] or attempt_id in shared(source["id"]):
            return record
        if db.one("SELECT 1 FROM exercise_references WHERE attempt_id=?", (attempt_id,)):
            return record
        raise HTTPException(403, "Ten przejazd nie jest dostępny na tym stanowisku")

    def handler(name):
        return app.state.attempt_handlers[name]

    # ------------------------------------------------------------ dane ekranu
    @app.get("/api/agent/station/data")
    def station_data(source=Depends(station)):
        ids = shared(source["id"])
        marks = ",".join("?" * len(ids))
        query = ("SELECT a.*,u.name AS trainee_name,s.name AS station_name,COALESCE(json_extract(r.scenario,'$.title'),e.title) "
                 "AS exercise_title,r.mode," + LIGHT_SCENARIO + " FROM attempts a JOIN users u ON u.id=a.trainee_id "
                 "JOIN stations s ON s.id=a.station_id JOIN runs r ON r.id=a.run_id JOIN exercises e ON e.id=r.exercise_id "
                 "WHERE a.station_id=? OR a.id IN (SELECT attempt_id FROM exercise_references)"
                 + (f" OR a.id IN ({marks})" if ids else "") + " ORDER BY a.created DESC LIMIT 200")
        rows = db.all(query, (source["id"], *ids))
        for row in rows:
            for key in ("config", "result", "scenario"):
                row[key] = json.loads(row[key])
            row["scenario"].pop("connection", None)
            row["sample_count"] = db.one("SELECT COALESCE(SUM(count),0) AS n FROM telemetry_chunks WHERE attempt_id=?",
                                         (row["id"],))["n"]
            row["best"], row["void"] = best_times(db, row["id"])
        current = db.one("SELECT a.trainee_id,u.name FROM attempts a JOIN users u ON u.id=a.trainee_id WHERE a.station_id=? "
                         "ORDER BY a.created DESC LIMIT 1", (source["id"],))
        active = db.one("SELECT id FROM attempts WHERE station_id=? AND status IN ('preparing','ready','running','stopping') "
                        "LIMIT 1", (source["id"],))
        exercises = db.all("SELECT e.id,e.title,e.car,e.track_id FROM exercises e")
        for exercise in exercises:
            exercise["reference"] = db.one("SELECT attempt_id,lap FROM exercise_references WHERE exercise_id=?", (exercise["id"],))
        from .content import merged_content
        cars = {c["id"]: c["name"] for c in merged_content(db)["cars"]}
        return {"station": {"id": source["id"], "name": source["name"]},
                "trainee": {"id": current["trainee_id"], "name": current["name"]} if current else None,
                "driving": bool(active), "attempts": rows, "exercises": exercises, "carNames": cars}

    @app.get("/api/agent/station/attempts/{attempt_id}/laps")
    def station_laps(attempt_id: str, source=Depends(station)):
        visible(source, attempt_id)
        return handler("laps")(attempt_id, actor=PSEUDO)

    @app.get("/api/agent/station/attempts/{attempt_id}/analysis")
    def station_analysis(attempt_id: str, reference_id: str | None = None, lap: int | None = None,
                         reference_lap: int | None = None, source=Depends(station)):
        visible(source, attempt_id)
        if reference_id:
            visible(source, reference_id)
        return handler("analysis")(attempt_id, reference_id=reference_id, lap=lap, reference_lap=reference_lap, actor=PSEUDO)

    @app.get("/api/agent/station/attempts/{attempt_id}/incidents")
    def station_incidents(attempt_id: str, source=Depends(station)):
        visible(source, attempt_id)
        return handler("incidents")(attempt_id, current=PSEUDO)

    @app.get("/api/agent/station/attempts/{attempt_id}/coach")
    def station_coach(attempt_id: str, source=Depends(station)):
        visible(source, attempt_id)
        return handler("coach")(attempt_id, current=PSEUDO)

    @app.get("/api/agent/station/attempts/{attempt_id}/export")
    def station_export(attempt_id: str, source=Depends(station)):
        visible(source, attempt_id)
        return handler("export")(attempt_id, actor=PSEUDO)

    # ------------------------------------------------------------ wspólna analiza
    @app.get("/api/agent/station/review")
    def station_review(source=Depends(station)):
        return reviews.get(source["id"])

    @app.post("/api/agent/station/review")
    def station_review_update(body: ReviewUpdate, source=Depends(station)):
        patch = body.model_dump(exclude_unset=True)
        patch.pop("active", None)  # rozpoczęcie i zakończenie wspólnej analizy należy do instruktora
        for key in ("attempt_id", "reference_id"):
            if patch.get(key):
                visible(source, patch[key])
        return reviews.update(source["id"], patch, "station")

    @app.get("/api/stations/{station_id}/review")
    def instructor_review(station_id: str, actor=Depends(instructor)):
        require_row(db, "stations", station_id)
        return reviews.get(station_id)

    @app.post("/api/stations/{station_id}/review")
    def instructor_review_update(station_id: str, body: ReviewUpdate, actor=Depends(instructor)):
        require_row(db, "stations", station_id)
        patch = body.model_dump(exclude_unset=True)
        for key in ("attempt_id", "reference_id"):
            if patch.get(key):
                require_row(db, "attempts", patch[key])
        if patch.get("active") is True and not reviews.get(station_id).get("active"):
            db.audit(actor["id"], "review.start", station_id, {"attempt_id": patch.get("attempt_id")})
        return reviews.update(station_id, patch, "instructor")

    # ------------------------------------------------------------ układ nakładek ze stanowiska
    @app.get("/api/agent/station/overlay")
    def station_overlay(source=Depends(station)):
        return json.loads(require_row(db, "stations", source["id"])["overlay"] or "{}")

    @app.post("/api/agent/station/overlay")
    def station_overlay_update(body: OverlayLayout, source=Depends(station)):
        layout = {**body.model_dump(), "id": time.time()}
        with db.transaction() as c:
            c.execute("UPDATE stations SET overlay=? WHERE id=?", (dump(layout), source["id"]))
        return layout
