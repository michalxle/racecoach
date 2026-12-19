"""ABS/TC i wezwanie do boksu w trakcie jazdy: polecenia instruktora i dziennik zmian auta w próbie.

Polecenia trafiają do agenta stanowiska (set_assist, pit_call, pit_cancel); stan na żywo agent podaje
w sygnale życia (``state.car_live``), a zdarzenia (wykonana zmiana, kursant sam zmienił poziom, etapy
pit stopu) zapisuje trwale przez ``/api/agent/attempts/{id}/car-events``. Okrążenia mają numer odcinka
jazdy (stint) i znacznik „mieszane”, gdy w ich trakcie coś się zmieniło – analiza o tym ostrzega.
"""
from __future__ import annotations

import json
import time

from fastapi import Depends, HTTPException

from .app import instructor, require_row, station, user
from .db import dump, uid
from .models import AssistChange, CarEvent, CarEvents, PitCallIn

COMMAND_TTL = 30
ONLINE_S = 12
NAMES = {"abs": "ABS", "tc": "Kontrola trakcji"}


def live_attempt(db, attempt_id):
    """Próba, którą można teraz sterować: trwa, stanowisko online, agent obsługuje sterowanie autem."""
    attempt = require_row(db, "attempts", attempt_id)
    run = require_row(db, "runs", attempt["run_id"])
    if attempt["status"] != "running" or run["status"] != "running":
        raise HTTPException(409, "Sterowanie autem wymaga trwającej jazdy tego kursanta")
    source = require_row(db, "stations", attempt["station_id"])
    state = json.loads(source["state"] or "{}")
    if not source["last_seen"] or time.time() - source["last_seen"] > ONLINE_S:
        raise HTTPException(409, "Stanowisko jest offline")
    if not source["simulated"] and "car.live" not in state.get("capabilities", []):
        raise HTTPException(409, "Agent na stanowisku nie obsługuje sterowania autem w trakcie jazdy – zaktualizuj agenta")
    return attempt, run, source, state


def legal_tyres(db, run, scenario):
    """Mieszanki dozwolone na serwerze sesji grupowej (pusta lista = wszystkie)."""
    if scenario.get("mode", run["mode"]) != "multiplayer":
        return []
    from .server_manager import merge_car_settings
    from .training import station_car_settings
    stations = [a["station_id"] for a in db.all("SELECT station_id FROM attempts WHERE run_id=?", (run["id"],))]
    merged = merge_car_settings([station_car_settings(scenario, s) for s in stations])
    return [t for t in ((merged or {}).get("tyres") or "").split(";") if t]


def normalize_event(raw):
    """Zdarzenie od agenta → wiersz dziennika (pola znane osobno, reszta w detail)."""
    if not isinstance(raw, dict):
        raise HTTPException(422, "Niepoprawne zdarzenie auta")
    known = {k: raw[k] for k in ("kind", "t", "lap_no", "stint", "assist", "stage") if raw.get(k) is not None}
    detail = {k: v for k, v in raw.items() if k not in known}
    try:
        return CarEvent(**known, detail=detail)
    except ValueError as exc:
        raise HTTPException(422, f"Niepoprawne zdarzenie auta: {exc}")


def events_of(db, attempt_id):
    rows = db.all("SELECT kind,assist,stage,lap_no,stint,t,detail,created FROM car_events WHERE attempt_id=? ORDER BY created,t",
                  (attempt_id,))
    for row in rows:
        row["detail"] = json.loads(row["detail"])
    return rows


def lap_car(db, attempt_id, lap):
    """Odcinek, znacznik zmiany i stan auta dla okrążenia z telemetrii (kolumna lap)."""
    row = db.one("SELECT stint,mixed,car FROM laps WHERE attempt_id=? AND lap=? ORDER BY lap_no DESC LIMIT 1", (attempt_id, lap))
    if not row:
        return None
    return {"stint": row["stint"], "mixed": bool(row["mixed"]), "car": json.loads(row["car"]) if row["car"] else None}


def car_text(car):
    parts = []
    if car.get("compound"):
        parts.append(f"opony {car['compound']}")
    for key, label in (("abs", "ABS"), ("tc", "TC")):
        if car.get(key) is not None:
            parts.append(f"{label} {car[key]:g}")
    return ", ".join(parts) or "brak odczytu"


def lap_warnings(db, own_id, own_lap, other_id, other_lap):
    """Ostrzeżenia analizy: okrążenie ze zmianą ustawień albo porównanie okrążeń na innych ustawieniach."""
    warnings = []
    same = (own_id, own_lap) == (other_id, other_lap)
    a, b = lap_car(db, own_id, own_lap), lap_car(db, other_id, other_lap)
    for info, label in ((a, "Analizowane okrążenie"), (None if same else b, "Okrążenie wzorcowe")):
        if info and info["mixed"]:
            warnings.append(f"{label}: w jego trakcie zmieniły się ustawienia auta (pit stop, opony albo ABS/TC)")
    if a and b and a["car"] and b["car"] and not same:
        diff = [k for k in ("compound", "abs", "tc") if a["car"].get(k) != b["car"].get(k)]
        if diff:
            warnings.append(f"Okrążenia na różnych ustawieniach auta: {car_text(a['car'])} wobec {car_text(b['car'])}")
    return warnings


def check_setup(values, items):
    """Tylko ustawienia, które to auto udostępnia w menu setupu, w zakresie podanym przez grę."""
    if not values:
        return
    known = {i["name"]: i for i in items}
    if not known:
        raise HTTPException(409, "Gra nie podała listy ustawień auta (potrzebny Custom Shaders Patch na stanowisku)")
    for name, value in values.items():
        item = known.get(name)
        if not item or item.get("readonly"):
            raise HTTPException(422, f"To auto nie ma regulowanego ustawienia {name}")
        if not item["min"] <= value <= item["max"]:
            raise HTTPException(422, f"{item.get('label') or name}: dozwolone wartości od {item['min']} do {item['max']}")


def register_live_car(app, db):
    from .training import enqueue, station_car_settings

    @app.post("/api/agent/attempts/{attempt_id}/car-events")
    def car_events(attempt_id: str, body: CarEvents, source=Depends(station)):
        record = require_row(db, "attempts", attempt_id)
        if record["station_id"] != source["id"]:
            raise HTTPException(403, "Próba należy do innego stanowiska")
        events = [normalize_event(e) for e in body.events]
        with db.transaction() as c:
            for event in events:
                c.execute("INSERT INTO car_events VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (uid(), attempt_id, event.kind, event.assist, event.stage, event.lap_no, event.stint, event.t,
                           dump(event.detail), time.time()))
        return {"ok": True, "stored": len(events)}

    @app.get("/api/attempts/{attempt_id}/car-events")
    def attempt_car_events(attempt_id: str, actor=Depends(user)):
        from .training import can_read_attempt
        can_read_attempt(db, attempt_id, actor, whole=True)
        return events_of(db, attempt_id)

    @app.post("/api/attempts/{attempt_id}/assist", status_code=202)
    def assist(attempt_id: str, body: AssistChange, actor=Depends(instructor)):
        attempt, run, source, state = live_attempt(db, attempt_id)
        scenario = json.loads(run["scenario"])
        settings = station_car_settings(scenario, attempt["station_id"]) or {}
        locked = settings.get(body.assist)
        if locked in ("off", "on"):
            what = "wyłączony" if locked == "off" else "wymuszony"
            raise HTTPException(409, f"{NAMES[body.assist]} jest {what} w ustawieniach auta tej sesji. Do zmiany na żywo "
                                     "ustaw „fabryczne” (regulowane) w scenariuszu albo u kierowcy")
        live = state.get("car_live") or {}
        assists = live.get("assists") or {}
        if not source["simulated"] and live and assists.get("available") is False:
            raise HTTPException(409, "Stanowisko nie może zmieniać ABS/TC: " + (assists.get("reason") or "brak sterowania klawiaturą gry"))
        request_id = uid()
        with db.transaction() as c:
            command = enqueue(c, attempt["station_id"], "set_assist", {"run_id": run["id"], "attempt_id": attempt_id,
                                                                       "request_id": request_id, **body.model_dump()}, ttl=COMMAND_TTL)
            db.audit(actor["id"], "car.assist", attempt_id, {"request_id": request_id, **body.model_dump()}, c)
        return {"command_id": command, "request_id": request_id, "state": "queued"}

    @app.post("/api/attempts/{attempt_id}/pit", status_code=202)
    def pit(attempt_id: str, body: PitCallIn, actor=Depends(instructor)):
        attempt, run, source, state = live_attempt(db, attempt_id)
        scenario = json.loads(run["scenario"])
        allowed = legal_tyres(db, run, scenario)
        if body.tyres and allowed and body.tyres.lower() not in {t.lower() for t in allowed}:
            raise HTTPException(422, f"Mieszanka {body.tyres} nie jest dozwolona na serwerze tej sesji (dozwolone: {', '.join(allowed)})")
        # Mieszanki auta znane agentowi (data/tyres.ini albo poznane z gry): inna nazwa to pomyłka.
        known = [c.get("short") for c in (state.get("car_live") or {}).get("compounds") or [] if c.get("short")]
        if body.tyres and known and body.tyres.lower() not in {k.lower() for k in known}:
            raise HTTPException(422, f"To auto nie ma mieszanki {body.tyres} (dostępne: {', '.join(known)})")
        tank = (state.get("car_live") or {}).get("max_fuel") or next(
            (i["max"] for i in (state.get("car_live") or {}).get("setup") or [] if i["name"] == "FUEL"), None)
        if body.fuel and tank and body.fuel > int(tank):
            raise HTTPException(422, f"Bak tego auta mieści {int(tank)} l, a podano {body.fuel} l")
        if "COMPOUND" in body.setup or "FUEL" in body.setup:
            raise HTTPException(422, "Opony i paliwo wybierz w osobnych polach wezwania, nie w ustawieniach auta")
        check_setup(body.setup, (state.get("car_live") or {}).get("setup") or [])
        request = {**body.model_dump(), "note": " ".join(body.note.split()), "id": uid()}
        with db.transaction() as c:
            command = enqueue(c, attempt["station_id"], "pit_call", {"run_id": run["id"], "attempt_id": attempt_id, **request},
                              ttl=COMMAND_TTL)
            db.audit(actor["id"], "car.pit_call", attempt_id, request, c)
        return {"command_id": command, "request_id": request["id"], "state": "queued"}

    @app.post("/api/attempts/{attempt_id}/pit/cancel", status_code=202)
    def pit_cancel(attempt_id: str, actor=Depends(instructor)):
        attempt, run, _, _ = live_attempt(db, attempt_id)
        with db.transaction() as c:
            command = enqueue(c, attempt["station_id"], "pit_cancel", {"run_id": run["id"], "attempt_id": attempt_id},
                              ttl=COMMAND_TTL)
            db.audit(actor["id"], "car.pit_cancel", attempt_id, conn=c)
        return {"command_id": command, "state": "queued"}
