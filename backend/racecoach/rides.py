"""Jazda uruchamiana przez kursanta.

Pozycję własnego planu kursant uruchamia sam (scenariusz ustalił instruktor). Szybki przejazd z własnym
autem, torem i warunkami wymaga zgody: instruktor widzi zgłoszenie w panelu i je zatwierdza albo odrzuca.
Instruktor zalogowany na stanowisku uruchamia dowolny scenariusz i szybki przejazd od razu, na swoim koncie.
"""
from __future__ import annotations

import json
import time

from fastapi import Depends, HTTPException

from .accounts import ACTIVE_ATTEMPT
from .db import dump, uid
from .controls import station_profile
from .readiness import trainee_notes
from .training import NO_RAIN, can_rain
from .models import QuickRunCreate, RideDecision, RideNow, RideRequestIn, RideStart, RunCreate
from .trainings import QueueAction, control, current_class, mine

REQUEST_TTL = 1800   # zgłoszenie bez decyzji wygasa po 30 min


def register_rides(app, db):
    from .app import instructor, require_row, user

    def trainee(current=Depends(user)):
        if current["role"] != "trainee" and not current.get("station_id"):
            raise HTTPException(403, "Instruktor uruchamia jazdę w zakładce Stanowiska albo po zalogowaniu na stanowisku")
        return current

    def driving_instructor(current=Depends(trainee)):
        if current["role"] == "trainee":
            raise HTTPException(403, "Ta operacja wymaga uprawnień instruktora")
        return current

    def expire():
        with db.transaction() as c:
            c.execute("UPDATE ride_requests SET status='expired',decided=? WHERE status='pending' AND created<?",
                      (time.time(), time.time() - REQUEST_TTL))

    def blocked(source, trainee_id):
        """Powód, dla którego kursant nie może teraz usiąść na stanowisku (pusty = wolne)."""
        if not source["last_seen"] or time.time() - source["last_seen"] > 12:
            return "offline"
        from .packages_api import installing
        if installing(db, source["id"]):
            return "trwa instalacja"
        if db.one(f"SELECT id FROM attempts WHERE station_id=? AND {ACTIVE_ATTEMPT}", (source["id"],)) \
                or json.loads(source["state"]).get("game") != "idle":
            return "zajęte"
        first = db.one("SELECT trainee_id FROM station_queue WHERE station_id=? ORDER BY created LIMIT 1", (source["id"],))
        return "czeka kolejka" if first and first["trainee_id"] != trainee_id else ""

    def free_station(station_id, trainee_id):
        source = db.one("SELECT * FROM stations WHERE id=? AND archived=0", (station_id,))
        if not source:
            raise HTTPException(404, "Nie znaleziono stanowiska")
        reason = blocked(source, trainee_id)
        if reason:
            raise HTTPException(409, f"Stanowisko „{source['name']}” jest teraz niedostępne: {reason}")
        return source

    def own_active(trainee_id):
        return db.one("SELECT a.id,a.run_id,a.status,r.mode,s.name AS station_name,json_extract(r.scenario,'$.title') AS title "
                      "FROM attempts a JOIN runs r ON r.id=a.run_id JOIN stations s ON s.id=a.station_id "
                      f"WHERE a.trainee_id=? AND a.{ACTIVE_ATTEMPT} ORDER BY a.created DESC LIMIT 1", (trainee_id,))

    def describe(row):
        body = json.loads(row.pop("payload"))
        track = db.one("SELECT name,layout FROM tracks WHERE id=?", (body["track_id"],)) or {"name": body["track_id"], "layout": ""}
        return {**row, "car": body["car"], "track_name": track["name"], "layout": track["layout"], "duration": body["duration"],
                "conditions": body["conditions"], "car_settings": body.get("car_settings")}

    FIELDS = ("q.id,q.trainee_id,u.name AS trainee_name,q.station_id,s.name AS station_name,q.payload,q.status,q.reason,"
              "q.created,q.decided")
    JOINS = "FROM ride_requests q JOIN users u ON u.id=q.trainee_id JOIN stations s ON s.id=q.station_id"

    @app.get("/api/ride")
    def ride_state(current=Depends(trainee)):
        expire()
        return {"stations": [{"id": s["id"], "name": s["name"], "description": s["description"], "blocked": blocked(s, current["id"]),
                              "notes": [] if s["simulated"] else trainee_notes(json.loads(s["state"] or "{}"), station_profile(db, s["id"])),
                              "rain": bool(s["simulated"]) or can_rain(json.loads(s["state"] or "{}")),
                              "sky_only": not s["simulated"] and "weather.rain" not in json.loads(s["state"] or "{}").get("capabilities", [])}
                             for s in db.all("SELECT * FROM stations WHERE archived=0 ORDER BY name")
                             if current.get("station_id") in (None, s["id"])],      # na ekranie stanowiska tylko to stanowisko
                "active": own_active(current["id"]), "queue": mine(db, current["id"]),
                "requests": [describe(r) for r in
                             db.all(f"SELECT {FIELDS} {JOINS} WHERE q.trainee_id=? ORDER BY q.created DESC LIMIT 5", (current["id"],))]}

    @app.post("/api/ride/plan", status_code=201)
    def start_plan_item(body: RideStart, current=Depends(trainee)):
        item = db.one("SELECT i.* FROM plan_items i JOIN plans p ON p.id=i.plan_id WHERE i.id=? AND p.trainee_id=?",
                      (body.plan_item_id, current["id"]))
        if not item:
            raise HTTPException(404, "Nie znaleziono tej sesji w Twoim planie")
        if item["mode"] == "multiplayer":
            raise HTTPException(409, "To sesja grupowa – uruchamia ją instruktor")
        exercise = require_row(db, "exercises", item["exercise_id"])
        if exercise["archived"]:
            raise HTTPException(409, "Scenariusz tej sesji został zmieniony – poproś instruktora o aktualizację planu")
        free_station(body.station_id, current["id"])
        request = RunCreate(exercise_id=exercise["id"], mode="individual", voice=True,
                            participants=[{"trainee_id": current["id"], "station_id": body.station_id, "plan_item_id": item["id"]}])
        return app.state.prepare_run(request, exercise, current, auto_start=True)

    @app.post("/api/ride/stop")
    def stop_own(current=Depends(trainee)):
        active = own_active(current["id"])
        if not active:
            raise HTTPException(409, "Nie masz trwającej jazdy")
        if active["mode"] != "individual":
            raise HTTPException(409, "Sesję grupową kończy instruktor")
        app.state.stop_run(active["run_id"], current)
        return {"ok": True}

    @app.post("/api/ride/queue")
    def own_queue(body: QueueAction, current=Depends(trainee)):
        """Kursant steruje przerwą między swoimi treningami: zaczyna od razu, wstrzymuje albo wznawia odliczanie."""
        if body.action not in ("start", "pause", "resume"):
            raise HTTPException(403, "Kolejkę zmienia instruktor")
        row = current_class(db, current["id"])
        if not row:
            raise HTTPException(409, "Nie masz teraz zajęć z kolejką treningów")
        control(app, db, row["id"], current["id"], body.action, current)
        return {"ok": True}

    # ------------------------------------------------------------ jazda instruktora
    def me_at(station_id, current):
        free_station(station_id, current["id"])
        return [{"trainee_id": current["id"], "station_id": station_id}]

    @app.post("/api/ride/now", status_code=201)
    def start_scenario(body: RideNow, current=Depends(driving_instructor)):
        exercise = require_row(db, "exercises", body.exercise_id)
        if exercise["archived"] or exercise["kind"] != "scenario":
            raise HTTPException(409, "Tego scenariusza już nie ma na liście – wybierz inny")
        request = RunCreate(exercise_id=exercise["id"], mode="individual", voice=True, participants=me_at(body.station_id, current))
        return app.state.prepare_run(request, exercise, current, auto_start=True)

    @app.post("/api/ride/quick", status_code=201)
    def start_quick(body: RideRequestIn, current=Depends(driving_instructor)):
        quick = QuickRunCreate(**body.model_dump(exclude={"station_id"}), mode="individual", voice=True, auto_start=True,
                               participants=me_at(body.station_id, current))
        return app.state.quick_run(quick, current)

    # ------------------------------------------------------------ szybki przejazd za zgodą
    @app.post("/api/ride/requests", status_code=201)
    def request_ride(body: RideRequestIn, current=Depends(trainee)):
        expire()
        require_row(db, "tracks", body.track_id)
        source = free_station(body.station_id, current["id"])
        if body.conditions.rain and not source["simulated"] and not can_rain(json.loads(source["state"] or "{}")):
            raise HTTPException(409, f"{source['name']}: {NO_RAIN}")
        if own_active(current["id"]):
            raise HTTPException(409, "Najpierw zakończ trwającą jazdę")
        row_id = uid()
        with db.transaction() as c:
            if c.execute("SELECT id FROM ride_requests WHERE trainee_id=? AND status='pending'", (current["id"],)).fetchone():
                raise HTTPException(409, "Masz już zgłoszenie czekające na decyzję instruktora")
            c.execute("INSERT INTO ride_requests(id,trainee_id,station_id,payload,status,created) VALUES (?,?,?,?,'pending',?)",
                      (row_id, current["id"], body.station_id, dump(body.model_dump(exclude={"station_id"})), time.time()))
            db.audit(current["id"], "ride.request", row_id, body.model_dump(), c)
        return {"id": row_id}

    @app.delete("/api/ride/requests/{request_id}")
    def cancel_request(request_id: str, current=Depends(trainee)):
        with db.transaction() as c:
            done = c.execute("UPDATE ride_requests SET status='cancelled',decided=? WHERE id=? AND trainee_id=? AND status='pending'",
                             (time.time(), request_id, current["id"])).rowcount
        if not done:
            raise HTTPException(409, "Instruktor już rozpatrzył to zgłoszenie")
        return {"ok": True}

    @app.get("/api/ride/requests")
    def pending(actor=Depends(instructor)):
        expire()
        return [describe(r) for r in db.all(f"SELECT {FIELDS} {JOINS} WHERE q.status='pending' ORDER BY q.created")]

    def decide(request_id, actor, status, reason=""):
        expire()
        with db.transaction() as c:
            # Warunek na status: dwóch instruktorów nie rozpatrzy tego samego zgłoszenia.
            done = c.execute("UPDATE ride_requests SET status=?,reason=?,decided=?,decided_by=? WHERE id=? AND status='pending'",
                             (status, reason, time.time(), actor["id"], request_id)).rowcount
            if not done:
                raise HTTPException(409, "Zgłoszenie jest już rozpatrzone, wycofane albo wygasło")
            db.audit(actor["id"], "ride." + status, request_id, {"reason": reason}, c)
        return require_row(db, "ride_requests", request_id)

    @app.post("/api/ride/requests/{request_id}/approve")
    def approve(request_id: str, actor=Depends(instructor)):
        row = decide(request_id, actor, "approved")
        try:
            free_station(row["station_id"], row["trainee_id"])
            quick = QuickRunCreate(**json.loads(row["payload"]), mode="individual", voice=True, auto_start=True,
                                   participants=[{"trainee_id": row["trainee_id"], "station_id": row["station_id"]}])
            result = app.state.quick_run(quick, actor)
        except Exception:
            # Stanowisko chwilowo zajęte lub offline: zgłoszenie wraca na listę, instruktor widzi powód.
            with db.transaction() as c:
                c.execute("UPDATE ride_requests SET status='pending',decided=NULL,decided_by=NULL WHERE id=?", (request_id,))
            raise
        with db.transaction() as c:
            c.execute("UPDATE ride_requests SET run_id=? WHERE id=?", (result["id"], request_id))
        return result

    @app.post("/api/ride/requests/{request_id}/reject")
    def reject(request_id: str, body: RideDecision, actor=Depends(instructor)):
        decide(request_id, actor, "rejected", body.reason.strip())
        return {"ok": True}
