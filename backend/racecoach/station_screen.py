"""Ekran stanowiska: przejazdy i analiza dla osoby przy stanowisku oraz wspólna analiza z instruktorem.

Ekran otwiera się na komputerze stanowiska (agent podaje go pod http://127.0.0.1:31399/stanowisko
i przekazuje zapytania do centrali z tokenem stanowiska). Stanowisko widzi:
- przejazdy, które odbyły się na nim,
- wzorce ćwiczeń (to samo, co kursant widzi jako wzorzec),
- przejazdy, które instruktor właśnie pokazuje we wspólnej analizie,
- sterowanie w grze: swoje (stanowiska) i wybranej osoby. Ustawienia bazy DD wymagają zgody instruktora dla tej osoby
  (``wheel_access``). Na ekranie nikt się nie loguje: kto siedzi przy stanowisku, ten wybiera osobę z listy.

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
from .accounts import ARCHIVED, PUBLIC_NAME, require_trainee
from .controls import CaptureIn, ControlsProfile, WheelApply, WheelRead
from .models import OverlayLayout, ReplayStart, ReviewUpdate
from .wheel_access import access, ask

PSEUDO = {"id": "station-screen", "role": "instructor"}
SCREEN = {"id": "station-screen", "role": "station"}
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
                "people": db.all(f"SELECT u.id,{PUBLIC_NAME} AS name FROM trainees t JOIN users u ON u.id=t.user_id "
                                 f"WHERE NOT {ARCHIVED} ORDER BY u.name"),
                "driving": bool(active), "attempts": rows, "exercises": exercises, "carNames": cars}

    @app.get("/api/agent/station/tracks")
    def station_tracks(source=Depends(station)):
        """Obrysy torów do powtórki na mapie (lista przejazdów ich nie zawiera, bo ważą dziesiątki kB)."""
        from .training import decode_track
        return [decode_track(r) for r in db.all(
            "SELECT * FROM tracks WHERE id IN (SELECT DISTINCT json_extract(r.scenario,'$.track_key') FROM runs r "
            "JOIN attempts a ON a.run_id=r.id WHERE a.station_id=? OR a.id IN (SELECT attempt_id FROM exercise_references))", (source["id"],))]

    # ------------------------------------------------------------ powtórki
    @app.get("/api/agent/station/runs/{run_id}/replay")
    def station_run_replay(run_id: str, source=Depends(station)):
        from .extras import replay
        from .routes import shared_session
        run = require_row(db, "runs", run_id)
        own = {a["id"] for a in db.all("SELECT id FROM attempts WHERE run_id=? AND station_id=?", (run_id, source["id"]))}
        seen = own or {a["id"] for a in db.all("SELECT id FROM attempts WHERE run_id=?", (run_id,))
                       if a["id"] in shared(source["id"]) or db.one("SELECT 1 FROM exercise_references WHERE attempt_id=?", (a["id"],))}
        if not seen:
            raise HTTPException(403, "Ta sesja nie odbyła się na tym stanowisku")
        scenario = json.loads(run["scenario"])
        together = own and shared_session(scenario) and scenario.get("show_rivals", True)
        return replay(db, run_id, 2.0, None if together else seen)

    def same_station(source, station_id):
        if station_id != source["id"]:
            raise HTTPException(403, "Ekran stanowiska steruje tylko swoim stanowiskiem")

    @app.get("/api/agent/station/replay/stations")
    def station_replay_stations(source=Depends(station)):
        return [s for s in app.state.replay_handlers["stations"](actor=PSEUDO) if s["id"] == source["id"]]

    @app.post("/api/agent/station/attempts/{attempt_id}/replay", status_code=202)
    def station_replay_start(attempt_id: str, body: ReplayStart, source=Depends(station)):
        same_station(source, body.station_id)
        visible(source, attempt_id)
        return app.state.replay_handlers["start"](attempt_id, body, actor=PSEUDO)

    def own_command(source, command_id):
        if not db.one("SELECT 1 FROM commands WHERE id=? AND station_id=?", (command_id, source["id"])):
            raise HTTPException(404, "Nie znaleziono polecenia tego stanowiska")

    @app.get("/api/agent/station/replay/commands/{command_id}")
    def station_replay_status(command_id: str, source=Depends(station)):
        own_command(source, command_id)
        return app.state.replay_handlers["status"](command_id, actor=PSEUDO)

    @app.post("/api/agent/station/stations/{station_id}/replay/stop", status_code=202)
    def station_replay_stop(station_id: str, source=Depends(station)):
        same_station(source, station_id)
        return app.state.replay_handlers["stop"](station_id, actor=PSEUDO)

    # ------------------------------------------------------------ sterowanie
    def controls(name, *args, actor=SCREEN, **kwargs):
        return app.state.control_handlers[name](*args, current=actor, **kwargs)

    def person(trainee_id):
        """Osoba wybrana na ekranie. Dostaje uprawnienia kursanta, więc baza DD działa u niej tylko za zgodą instruktora."""
        require_trainee(db, trainee_id)
        return {"id": trainee_id, "role": "trainee"}

    @app.get("/api/agent/station/controls/stations")
    def station_controls_list(source=Depends(station)):
        return [s for s in controls("stations") if s["id"] == source["id"]]

    @app.get("/api/agent/station/commands/{command_id}")
    def station_command(command_id: str, source=Depends(station)):
        own_command(source, command_id)
        return controls("command", command_id)

    @app.get("/api/agent/station/stations/{station_id}/controls")
    def station_controls(station_id: str, source=Depends(station)):
        same_station(source, station_id)
        return controls("get_station", station_id)

    @app.put("/api/agent/station/stations/{station_id}/controls")
    def station_controls_save(station_id: str, body: ControlsProfile, source=Depends(station)):
        same_station(source, station_id)
        return controls("put_station", station_id, body)

    @app.get("/api/agent/station/trainees/{trainee_id}/controls")
    def station_trainee_controls(trainee_id: str, source=Depends(station)):
        return controls("get_trainee", trainee_id, actor=person(trainee_id))

    @app.put("/api/agent/station/trainees/{trainee_id}/controls")
    def station_trainee_controls_save(trainee_id: str, body: ControlsProfile, source=Depends(station)):
        return controls("put_trainee", trainee_id, body, actor=person(trainee_id))

    @app.post("/api/agent/station/stations/{station_id}/controls/import", status_code=202)
    def station_controls_import(station_id: str, source=Depends(station)):
        same_station(source, station_id)
        return controls("import", station_id)

    @app.post("/api/agent/station/stations/{station_id}/controls/devices", status_code=202)
    def station_controls_devices(station_id: str, source=Depends(station)):
        same_station(source, station_id)
        return controls("devices", station_id)

    @app.post("/api/agent/station/stations/{station_id}/controls/capture", status_code=202)
    def station_controls_capture(station_id: str, body: CaptureIn, source=Depends(station)):
        same_station(source, station_id)
        return controls("capture", station_id, body)

    @app.post("/api/agent/station/stations/{station_id}/controls/wheel", status_code=202)
    def station_wheel(station_id: str, body: WheelRead, source=Depends(station)):
        same_station(source, station_id)
        return controls("wheel", station_id, actor=person(body.trainee_id or ""))

    @app.post("/api/agent/station/stations/{station_id}/controls/wheel/apply", status_code=202)
    def station_wheel_apply(station_id: str, body: WheelApply, source=Depends(station)):
        same_station(source, station_id)
        return controls("wheel_apply", station_id, body, actor=person(body.trainee_id or ""))

    @app.get("/api/agent/station/trainees/{trainee_id}/wheel-access")
    def station_wheel_access(trainee_id: str, source=Depends(station)):
        require_trainee(db, trainee_id)
        return access(db, trainee_id)

    @app.post("/api/agent/station/trainees/{trainee_id}/wheel-access")
    def station_wheel_request(trainee_id: str, source=Depends(station)):
        return ask(db, trainee_id, source["name"])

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
