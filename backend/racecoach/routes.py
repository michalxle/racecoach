from __future__ import annotations

import json
import time

from fastapi import Depends, HTTPException

from .accounts import PUBLIC_NAME
from .app import station
from .db import dump
from .models import CommandResult, Heartbeat

TERMINAL = {"succeeded", "failed", "rejected", "unknown", "expired"}
TRANSITIONS = {
    "queued": {"accepted", "running", "succeeded", "failed", "rejected", "unknown"},
    "accepted": {"running", "succeeded", "failed", "rejected", "unknown"},
    "running": {"succeeded", "failed", "rejected", "unknown"},
}


def expire_commands(db):
    """Expire centrally even if an agent is offline; preserve uncertain reservations."""
    with db.transaction() as c:
        expired = c.execute("SELECT * FROM commands WHERE status IN ('queued','accepted','running') AND expires<?", (time.time(),)).fetchall()
        for row in expired:
            result = {"error": "Minął termin wykonania; rzeczywisty stan wymaga uzgodnienia"}
            c.execute("UPDATE commands SET status='expired',result=? WHERE id=?", (dump(result), row["id"]))
            payload = json.loads(row["payload"])
            if row["kind"] in ("prepare_session", "start_session", "stop_session"):
                c.execute("UPDATE attempts SET status='attention' WHERE id=? AND status NOT IN ('completed','interrupted')", (payload.get("attempt_id"),))
                if row["kind"] == "start_session":
                    settle_start(c, payload.get("run_id"))
                else:
                    c.execute("UPDATE runs SET status='attention' WHERE id=? AND status NOT IN ('completed','interrupted')", (payload.get("run_id"),))
            if row["kind"] == "set_weather":
                c.execute("UPDATE weather_changes SET state='expired',updated=? WHERE command_id=? AND state IN ('requested','accepted')",
                          (time.time(), row["id"]))
            db.audit("system", "command.expired", row["id"], result, c)


def settle_start(c, run_id):
    """Stan sesji po odpowiedzi jednego stanowiska na uruchomienie gry.

    Nieudany start jednej gry nie zmienia stanu całej sesji: pozostali jadą, a instruktor nadal nimi steruje.
    """
    driving = c.execute("SELECT 1 FROM attempts WHERE run_id=? AND status='running' LIMIT 1", (run_id,)).fetchone()
    waiting = c.execute("SELECT 1 FROM commands WHERE kind='start_session' AND json_extract(payload,'$.run_id')=? "
                        "AND status IN ('queued','accepted','running') LIMIT 1", (run_id,)).fetchone()
    c.execute("UPDATE runs SET status=? WHERE id=? AND status IN ('starting','running')",
              ("running" if driving else "starting" if waiting else "attention", run_id))


def register_routes(app, db):
    @app.post("/api/agent/heartbeat")
    def heartbeat(body: Heartbeat, source=Depends(station)):
        with db.transaction() as c:
            c.execute("UPDATE stations SET last_seen=?,state=? WHERE id=?", (time.time(), dump(body.model_dump()), source["id"]))
        from .weather import record_heartbeat
        record_heartbeat(db, source["id"], body.weather)
        from .race import note_stage, station_race
        note_stage(db, source["id"], body.coach)
        from .extras import record_race_progress
        record_race_progress(app, db, source["id"], body.telemetry)
        row = db.one("SELECT content,overlay,max_strength FROM stations WHERE id=?", (source["id"],))
        # Agent porównuje skrót katalogu i wysyła go ponownie, gdy centrala go nie ma (np. nowa baza).
        return {"server_time": time.time(), "content_hash": json.loads(row["content"] or "{}").get("hash"),
                "overlay": json.loads(row["overlay"] or "{}"), "rivals": rivals(db, source["id"]),
                "max_strength": row["max_strength"], "race": station_race(app, db, source["id"])}

    @app.get("/api/agent/commands")
    def poll_commands(source=Depends(station)):
        expire_commands(db)
        with db.transaction() as c:
            rows = c.execute("SELECT * FROM commands WHERE station_id=? AND status IN ('queued','accepted','running') ORDER BY created LIMIT 20", (source["id"],)).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload"]), "result": json.loads(row["result"])} for row in rows]

    @app.post("/api/agent/commands/{command_id}/result")
    def command_result(command_id: str, body: CommandResult, source=Depends(station)):
        apply_command_result(db, source["id"], command_id, body.status, body.result,
                             getattr(app.state, "server_manager", None))
        return {"ok": True}

    from .training import register_training_routes
    register_training_routes(app, db)
    from .content import register_content_routes
    register_content_routes(app, db)
    from .coaching import register_coaching_routes, register_overlay_routes
    register_coaching_routes(app, db)
    register_overlay_routes(app, db)
    from .lap_rules import register_lap_rules
    register_lap_rules(app, db)
    from .agent_update import register_agent_update
    register_agent_update(app, db)
    from .packages_api import register_packages
    register_packages(app, db)
    from .extras import register_extras
    register_extras(app, db)
    from .race import register_race
    register_race(app, db)
    from .station_screen import register_station_screen
    register_station_screen(app, db)
    from .live_car import register_live_car
    register_live_car(app, db)
    from .replays import register_replays
    register_replays(app, db)
    from .controls import register_controls
    register_controls(app, db)
    from .wheel_access import register_wheel_access
    register_wheel_access(app, db)


def shared_session(scenario):
    """Czy kierowcy jadą w jednej sesji gry (wspólny serwer). Wyścig wirtualny i jazda indywidualna to
    osobne sesje na każdym stanowisku – tam inni kierowcy nie istnieją w grze, więc nie ma ich na minimapie."""
    return scenario.get("mode") == "multiplayer" and not scenario.get("virtual_race")


def rivals(db, station_id):
    """Pozycje pozostałych uczestników tej samej sesji gry (do minimapy w grze), z ostatniego heartbeatu."""
    own = db.one("SELECT a.run_id,r.scenario FROM attempts a JOIN runs r ON r.id=a.run_id WHERE a.station_id=? "
                 "AND a.status IN ('ready','running') ORDER BY a.created DESC LIMIT 1", (station_id,))
    if not own:
        return []
    scenario = json.loads(own["scenario"])
    if not scenario.get("show_rivals", True) or not shared_session(scenario):
        return []
    result = []
    for other in db.all(f"SELECT a.station_id,{PUBLIC_NAME} AS name,s.state,s.last_seen FROM attempts a JOIN users u ON u.id=a.trainee_id "
                        "JOIN stations s ON s.id=a.station_id WHERE a.run_id=? AND a.station_id!=? AND a.status='running'",
                        (own["run_id"], station_id)):
        live = json.loads(other["state"]).get("telemetry") or {}
        if other["last_seen"] and time.time() - other["last_seen"] < 5 and live.get("x") is not None and live.get("z") is not None:
            result.append({"name": other["name"], "x": live["x"], "z": live["z"], "progress": live.get("progress"),
                           "lap": live.get("lap")})
    return result


def apply_command_result(db, station_id, command_id, status, result, server_manager=None):
    auto_start = None
    with db.transaction() as c:
        raw = c.execute("SELECT * FROM commands WHERE id=? AND station_id=?", (command_id, station_id)).fetchone()
        if not raw:
            raise HTTPException(404, "Nie znaleziono polecenia tego stanowiska")
        row = dict(raw)
        if row["status"] == status:
            if json.loads(row["result"]) != result:
                raise HTTPException(409, "Powtórzony wynik polecenia zawiera inne dane")
            return
        if row["status"] in TERMINAL or status not in TRANSITIONS.get(row["status"], set()):
            raise HTTPException(409, "Niedozwolona zmiana stanu polecenia")
        if time.time() > row["expires"]:
            raise HTTPException(409, "Polecenie wygasło; wymagane uzgodnienie stanu")
        payload = json.loads(row["payload"])
        if row["kind"] == "prepare_session" and status == "succeeded" and result.get("verified") is not True:
            raise HTTPException(422, "Agent nie potwierdził weryfikacji scenariusza")
        if row["kind"] in ("prepare_session", "start_session") and status == "succeeded":
            run = c.execute("SELECT status FROM runs WHERE id=?", (payload["run_id"],)).fetchone()
            permitted = ("preparing", "ready") if row["kind"] == "prepare_session" else ("starting", "running")
            if not run or run["status"] not in permitted:
                raise HTTPException(409, "Sesja została anulowana lub wymaga uzgodnienia; spóźniony start nie jest przyjmowany")
            profile = payload["scenario"].get("hardware_profile")
            if profile:
                hardware = result.get("hardware", {}).get("actual", {}) if row["kind"] == "prepare_session" else result.get("actual", {}).get("hardware", {})
                if any(hardware.get(k) != profile[k] for k in ("degrees", "strength")):
                    raise HTTPException(422, "Agent nie potwierdził profilu sprzętu wymaganego w ćwiczeniu")
        if row["kind"] == "start_session" and status == "succeeded":
            expected = payload["scenario"]
            actual = result.get("actual", {})
            if any(actual.get(k) != expected.get(k) for k in ("track_id", "layout", "car")):
                raise HTTPException(422, "Gra nie potwierdziła oczekiwanego toru, layoutu i auta")
            if actual.get("simulated") != bool(db.one("SELECT simulated FROM stations WHERE id=?", (station_id,))["simulated"]):
                raise HTTPException(422, "Niezgodność trybu demonstracyjnego")
        if row["kind"] == "hardware_profile" and status == "succeeded":
            actual = result.get("actual", {})
            if any(actual.get(k) != payload[k] for k in ("degrees", "strength")):
                raise HTTPException(422, "Profil nie został potwierdzony odczytem zwrotnym")
        c.execute("UPDATE commands SET status=?,result=? WHERE id=?", (status, dump(result), command_id))
        if row["kind"] == "set_weather":
            from .weather import record_command_result
            record_command_result(c, command_id, status, result)
        if row["kind"] == "controls_import" and status == "succeeded":
            from .controls import store_import
            store_import(c, station_id, result)
        if row["kind"] in ("prepare_session", "start_session") and status in TERMINAL:
            attempt_id, run_id = payload["attempt_id"], payload["run_id"]
            if status != "succeeded":
                c.execute("UPDATE attempts SET status='failed' WHERE id=?", (attempt_id,))
                if row["kind"] == "start_session":
                    settle_start(c, run_id)
                else:
                    c.execute("UPDATE runs SET status='attention' WHERE id=?", (run_id,))
            elif row["kind"] == "prepare_session":
                c.execute("UPDATE attempts SET status='ready' WHERE id=? AND status='preparing'", (attempt_id,))
                remaining = c.execute("SELECT COUNT(*) FROM commands WHERE kind='prepare_session' AND json_extract(payload,'$.run_id')=? AND status!='succeeded'", (run_id,)).fetchone()[0]
                if not remaining:
                    c.execute("UPDATE runs SET status='ready' WHERE id=? AND status='preparing'", (run_id,))
                    if payload["scenario"].get("auto_start"):
                        auto_start = run_id
            else:
                c.execute("UPDATE attempts SET status='running',config=? WHERE id=?", (dump(result.get("actual", {})), attempt_id))
                settle_start(c, run_id)
                item = c.execute("SELECT plan_item_id FROM attempts WHERE id=?", (attempt_id,)).fetchone()[0]
                if item:
                    # Powtórka zaliczonego treningu nie zmienia jego statusu.
                    c.execute("UPDATE plan_items SET before=status,status='running' WHERE id=? AND status NOT IN ('passed','running')", (item,))
        if row["kind"] != "controls_devices":
            db.audit(station_id, "command." + status, command_id, result, c)
    if auto_start:
        # Kolejka stanowiska: po gotowości start bez drugiego kliknięcia.
        from .training import autostart
        autostart(db, auto_start, server_manager)
