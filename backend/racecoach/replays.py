"""Odtwarzanie zapisanego przejazdu w Assetto Corsie na wybranym stanowisku (wymaga Custom Shaders Patch).

Panel zleca stanowisku ``replay_start``; agent pobiera nagranie, uruchamia grę na tym samym torze i z tym samym
autem, a aplikacja RaceCoach w grze prowadzi auto po zapisanej trasie. Nie powstaje próba ani nowe wyniki.
"""
from __future__ import annotations

import json
import time

from fastapi import Depends, HTTPException

from .accounts import ACTIVE_ATTEMPT, PUBLIC_NAME
from .app import require_row, station, user
from .db import dump
from .models import ReplayCamera, ReplayStart
from .telemetry import load_samples

STEP_S = .04            # 25 próbek na sekundę; między nimi gra rysuje gładką krzywą
MAX_POINTS = 60000
COLUMNS = {"x": "x", "y": "y", "z": "z", "v": "speed", "s": "steer", "g": "throttle", "b": "brake", "gear": "gear",
           "rpm": "rpm", "lap": "lap", "q": "progress"}
ATTITUDE = ("h", "p", "r")


def replay_data(samples, lap=None, start_s=None):
    """Kolumny próbek dla gry, przerzedzone do 25 na sekundę. ``start_s``: od której sekundy nagrania zacząć."""
    if lap is not None:
        samples = [s for s in samples if s["lap"] == lap]
    # Postój przed wyjazdem z boksu i po jeździe nie ma czego pokazać; zostają 2 s przed ruszeniem.
    moving = [i for i, s in enumerate(samples) if s["speed"] > 5]
    if not moving:
        raise HTTPException(409, "W tym nagraniu auto stoi – wybierz inne okrążenie")
    first, last = samples[moving[0]]["t"] - 2, samples[moving[-1]]["t"] + 2
    samples = [s for s in samples if first <= s["t"] <= last]
    if len(samples) < 20:
        raise HTTPException(409, "Ten przejazd nie ma zapisanej trasy do odtworzenia")
    step = max(STEP_S, (samples[-1]["t"] - samples[0]["t"]) / MAX_POINTS)
    chosen, due = [], samples[0]["t"]
    for s in samples:
        if s["t"] >= due:
            chosen.append(s)
            due = max(due + step, s["t"] + step / 2)
    start = chosen[0]["t"]
    data = {"t": [round(s["t"] - start, 3) for s in chosen]}
    for key, name in COLUMNS.items():
        data[key] = [round(s.get(name) or 0, 4) for s in chosen]
    if all(key in s for s in chosen for key in ATTITUDE):
        data.update({key: [s[key] for s in chosen] for key in ATTITUDE})
    if start_s is not None:
        data["from"] = round(min(max(0.0, start_s - start), max(0.0, data["t"][-1] - 1)), 2)
    return data


def register_replays(app, db):
    from .training import can_read_attempt, enqueue

    def state_of(source):
        return json.loads(source["state"] or "{}")

    def blocked(source, actor):
        """Powód, dla którego stanowisko nie może teraz odtworzyć przejazdu (pusty = może)."""
        if not source["last_seen"] or time.time() - source["last_seen"] > 12:
            return "offline"
        if db.one(f"SELECT id FROM attempts WHERE station_id=? AND {ACTIVE_ATTEMPT}", (source["id"],)):
            return "trwa jazda"
        from .packages_api import installing
        if installing(db, source["id"]):
            return "trwa instalacja"
        state = state_of(source)
        if state.get("replay"):
            return "odtwarza przejazd"
        if state.get("game") != "idle":
            return "zajęte"
        if "replay.csp" not in state.get("capabilities", []):
            return "brak Custom Shaders Patch"
        # Stanowisko zarezerwowane w kolejce należy do następnej osoby; instruktor decyduje sam.
        first = db.one("SELECT trainee_id FROM station_queue WHERE station_id=? ORDER BY created LIMIT 1", (source["id"],))
        return "czeka kolejka" if first and actor["role"] != "instructor" and first["trainee_id"] != actor["id"] else ""

    def can_stop(source, actor):
        replay = state_of(source).get("replay")
        if not replay or actor["role"] == "instructor":
            return bool(replay)
        row = db.one("SELECT trainee_id FROM attempts WHERE id=?", (replay.get("attempt_id"),))
        return bool(row) and row["trainee_id"] == actor["id"]

    @app.get("/api/replay/stations")
    def replay_stations(actor=Depends(user)):
        rows = db.all("SELECT * FROM stations WHERE archived=0 AND simulated=0 ORDER BY name")
        return [{"id": s["id"], "name": s["name"], "blocked": blocked(s, actor), "can_stop": can_stop(s, actor),
                 "cameras": bool((state_of(s).get("replay") or {}).get("cameras")),
                 "attempt_id": (state_of(s).get("replay") or {}).get("attempt_id") if can_stop(s, actor) else None} for s in rows]

    @app.post("/api/attempts/{attempt_id}/replay", status_code=202)
    def start_replay(attempt_id: str, body: ReplayStart, actor=Depends(user)):
        record = can_read_attempt(db, attempt_id, actor, whole=True)
        if record["status"] not in ("completed", "interrupted", "failed"):
            raise HTTPException(409, "Odtworzyć można zakończony przejazd")
        source = db.one("SELECT * FROM stations WHERE id=? AND archived=0", (body.station_id,))
        if not source:
            raise HTTPException(404, "Nie znaleziono stanowiska")
        reason = blocked(source, actor)
        if reason:
            raise HTTPException(409, f"Stanowisko „{source['name']}” nie może teraz odtworzyć przejazdu: {reason}")
        samples = replay_data(load_samples(db, attempt_id), body.lap, body.start_s)
        scenario = json.loads(require_row(db, "runs", record["run_id"])["scenario"])
        required = {f"track:{scenario['track_id']}:{scenario['layout']}", "car:" + scenario["car"]}
        if not required.issubset(state_of(source).get("catalog", [])):
            raise HTTPException(409, "Stanowisko nie ma toru albo auta z tego przejazdu")
        driver = db.one(f"SELECT {PUBLIC_NAME} AS name FROM users u WHERE u.id=?", (record["trainee_id"],))["name"]
        game = {k: scenario[k] for k in ("track_id", "layout", "car", "conditions")}
        game.update(mode="individual", duration=180, title=scenario.get("title", ""))
        with db.transaction() as c:
            if c.execute("SELECT id FROM commands WHERE station_id=? AND kind='replay_start' AND status IN ('queued','accepted','running')",
                         (source["id"],)).fetchone():
                raise HTTPException(409, "To stanowisko już uruchamia odtwarzanie")
            command = enqueue(c, source["id"], "replay_start", {"attempt_id": attempt_id, "lap": body.lap, "start_s": body.start_s, "scenario": game,
                                                               "driver": driver, "seconds": samples["t"][-1]}, ttl=150)
            db.audit(actor["id"], "replay.start", attempt_id, body.model_dump(), c)
        return {"command_id": command, "seconds": samples["t"][-1]}

    @app.get("/api/replay/commands/{command_id}")
    def replay_status(command_id: str, actor=Depends(user)):
        """Stan uruchamiania: panel pokazuje powód, gdy stanowisko nie wystartowało."""
        row = db.one("SELECT c.status,c.result,c.payload FROM commands c WHERE c.id=? AND c.kind='replay_start'", (command_id,))
        if not row:
            raise HTTPException(404, "Nie znaleziono polecenia")
        can_read_attempt(db, json.loads(row["payload"])["attempt_id"], actor, whole=True)
        return {"status": row["status"], "error": json.loads(row["result"]).get("error")}

    @app.post("/api/stations/{station_id}/replay/stop", status_code=202)
    def stop_replay(station_id: str, actor=Depends(user)):
        source = require_row(db, "stations", station_id)
        if not can_stop(source, actor):
            raise HTTPException(409, "To stanowisko nie odtwarza teraz Twojego przejazdu")
        with db.transaction() as c:
            command = enqueue(c, station_id, "replay_stop", {}, ttl=60)
            db.audit(actor["id"], "replay.stop", station_id, conn=c)
        return {"command_id": command}

    @app.post("/api/stations/{station_id}/replay/camera", status_code=202)
    def set_camera(station_id: str, body: ReplayCamera, actor=Depends(user)):
        source = require_row(db, "stations", station_id)
        if not can_stop(source, actor):
            raise HTTPException(409, "To stanowisko nie odtwarza teraz Twojego przejazdu")
        if not state_of(source)["replay"].get("cameras"):
            raise HTTPException(409, f"{source['name']}: zaktualizuj program stanowiska, żeby zmieniać kamerę z panelu")
        with db.transaction() as c:
            command = enqueue(c, station_id, "replay_camera", body.model_dump(), ttl=20)
        return {"command_id": command}

    app.state.replay_handlers = {"stations": replay_stations, "stop": stop_replay, "camera": set_camera}

    @app.get("/api/agent/replays/{command_id}")
    def agent_replay(command_id: str, source=Depends(station)):
        """Nagranie dla stanowiska – tylko do zleconego mu odtwarzania."""
        row = db.one("SELECT payload FROM commands WHERE id=? AND station_id=? AND kind='replay_start' AND status IN "
                     "('queued','accepted','running')", (command_id, source["id"]))
        if not row:
            raise HTTPException(404, "Nie znaleziono zleconego odtwarzania")
        payload = json.loads(row["payload"])
        return replay_data(load_samples(db, payload["attempt_id"]), payload["lap"], payload.get("start_s"))
