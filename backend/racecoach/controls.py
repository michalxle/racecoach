"""Sterowanie Assetto Corsa z panelu: profil stanowiska (sprzęt: osie, przyciski, FFB) i preferencje kursanta.

Profil ma format agenta (``racecoach_agent/controls_profile.py``): ``{"devices": [{name, product_guid}],
"sections": {SEKCJA: {KLUCZ: wartość}}}`` – urządzenia po identyfikatorze produktu, więc profil działa na
każdym stanowisku z takim samym sprzętem. Instruktor edytuje profil stanowiska, kursant (i instruktor)
– nadpisania kursanta, nakładane na profil stanowiska przy jego jeździe. Agent zapisuje wynik do
``controls.ini`` przed uruchomieniem gry (AC czyta sterowanie tylko przy starcie) i przywraca plik po sesji.
"""
from __future__ import annotations

import json
import time

from fastapi import Depends, HTTPException
from pydantic import Field

from .app import require_row, user
from .db import dump
from .models import Model

# Plik z Content Managera i Custom Shaders Patch ma ponad sto sekcji; limit chroni tylko przed śmieciami.
MAX_SECTIONS, MAX_KEYS, MAX_DEVICES, MAX_CHARS = 1000, 500, 64, 500_000
NAME_LEN, VALUE_LEN = 120, 1000
AXES = {"STEER": "Kierownica", "THROTTLE": "Gaz", "BRAKES": "Hamulec", "CLUTCH": "Sprzęgło", "HANDBRAKE": "Hamulec ręczny"}
BINDING = {"JOY", "JOY_MODIFICATOR", "AXLE", "BUTTON", "BUTTON_MODIFICATOR", "MIN", "MAX"}


class WheelSettings(Model):
    firmware: str = Field(pattern="^[a-z0-9_-]{1,40}$")
    values: dict[str, int] = Field(default_factory=dict, max_length=80)


class WheelApply(Model):
    values: dict[str, int] = Field(min_length=1, max_length=80)


class ControlsProfile(Model):
    devices: list[dict] = Field(default_factory=list, max_length=MAX_DEVICES)
    sections: dict[str, dict[str, str]] = Field(default_factory=dict)
    # Ustawienia bazy kierownicy (jak w DD Control): surowe wartości firmware; agent sprawdza zakresy i uprawnienia.
    wheel: WheelSettings | None = None


class CaptureIn(Model):
    kind: str = Field(pattern="^(button|axis)$")


def clean(profile: ControlsProfile):
    if len(profile.sections) > MAX_SECTIONS or any(len(v) > MAX_KEYS for v in profile.sections.values()):
        raise HTTPException(422, f"Za duży profil sterowania: {len(profile.sections)} sekcji, dozwolone {MAX_SECTIONS}")
    devices = []
    for d in profile.devices:
        name, guid = str(d.get("name", ""))[:100], str(d.get("product_guid", ""))[:60]
        if guid:
            devices.append({"name": name, "product_guid": guid})
    sections = {}
    for name, values in profile.sections.items():
        key = name.strip().upper()[:NAME_LEN]
        if not key or key == "CONTROLLERS":
            continue
        sections[key] = {k.strip().upper()[:NAME_LEN]: str(v).strip()[:VALUE_LEN] for k, v in values.items() if k.strip()}
    result = {"devices": devices, "sections": sections}
    if profile.wheel and profile.wheel.values:
        result["wheel"] = profile.wheel.model_dump()
    if len(dump(result)) > MAX_CHARS:
        raise HTTPException(422, "Za duży profil sterowania: plik controls.ini stanowiska jest większy niż 500 kB")
    return result


def controllers(state):
    """Kierownice i pedały, które widzi gra na stanowisku; None = starszy program stanowiska tego nie zgłasza."""
    return (state.get("hardware") or {}).get("game_controllers")


def bindings_for(overrides, base, attached):
    """Ustawienia kursanta bez przypisań do sprzętu, którego to stanowisko nie ma – wtedy zostaje mapowanie stanowiska."""
    if not overrides or not attached:
        return overrides
    present = {d["product_guid"].upper() for d in attached}
    sections = {}
    for name, values in (overrides.get("sections") or {}).items():
        joy = values.get("JOY", "-1")
        foreign = joy not in ("", "-1") and joy.upper() not in present
        sections[name] = {k: v for k, v in values.items() if not (foreign and (k in BINDING or k.startswith("GEAR_")))}
    return {**overrides, "sections": sections}


def problems(profile, attached):
    """Co w zapisanym sterowaniu nie zadziała na tym stanowisku (lista zdań)."""
    sections = (profile or {}).get("sections") or {}
    bound = {a: sections[a] for a in AXES if sections.get(a, {}).get("JOY", "-1") not in ("", "-1")
             and sections[a].get("AXLE", "-1") not in ("", "-1")}
    if not bound and (sections.get("HEADER") or {}).get("INPUT_METHOD", "WHEEL") != "WHEEL":
        return []      # stanowisko z klawiaturą albo padem
    present = {d["product_guid"].upper() for d in attached}
    names = {d["product_guid"]: d["name"] for d in profile.get("devices") or []}
    found = []
    absent = {}
    for axis, values in bound.items():
        if values["JOY"].upper() not in present:
            absent.setdefault(names.get(values["JOY"], "nieznane urządzenie"), []).append(AXES[axis])
    found += [f"Nie podłączono „{name}” ({', '.join(axes)})" for name, axes in absent.items()]
    free = [AXES[a] for a in ("STEER", "THROTTLE", "BRAKES") if a not in bound]
    if free and any(a in sections for a in ("STEER", "THROTTLE", "BRAKES")):
        found.append("Nieprzypisane: " + ", ".join(free))
    used = {}
    for axis, values in bound.items():
        used.setdefault((values["JOY"], values["AXLE"]), []).append(AXES[axis])
    found += [f"Ta sama oś steruje: {', '.join(axes)}" for axes in used.values() if len(axes) > 1]
    return found


def merge(base, overrides):
    result = {"devices": list((base or {}).get("devices") or []),
              "sections": {n: dict(v) for n, v in ((base or {}).get("sections") or {}).items()}}
    for device in (overrides or {}).get("devices") or []:
        if not any(d["product_guid"] == device["product_guid"] for d in result["devices"]):
            result["devices"].append(device)
    for name, values in ((overrides or {}).get("sections") or {}).items():
        result["sections"].setdefault(name, {}).update(values)
    return result


def station_profile(db, station_id):
    row = db.one("SELECT profile FROM station_controls WHERE station_id=?", (station_id,))
    return json.loads(row["profile"]) if row else None


def trainee_overrides(db, trainee_id):
    row = db.one("SELECT overrides FROM trainee_controls WHERE trainee_id=?", (trainee_id,))
    return json.loads(row["overrides"]) if row else None


def effective(db, station_id, trainee_id):
    """Sterowanie dla jazdy kursanta na stanowisku albo None (zostaje controls.ini stanowiska)."""
    base, extra = station_profile(db, station_id), trainee_overrides(db, trainee_id)
    if not base and not extra:
        return None
    station = db.one("SELECT state FROM stations WHERE id=?", (station_id,))
    result = merge(base, bindings_for(extra, base, controllers(json.loads(station["state"] or "{}")) if station else None))
    # Bez profilu stanowiska agent nakłada ustawienia kursanta na obecne controls.ini stanowiska.
    result["partial"] = not (base or {}).get("sections")
    result["wheel"] = (base or {}).get("wheel")
    result["wheel_trainee"] = (extra or {}).get("wheel")   # osobno: agent ogranicza, co może zmienić kursant
    return result


def store_import(c, station_id, result):
    """Wynik polecenia controls_import (w transakcji zapisu wyniku polecenia)."""
    profile = result.get("profile")
    if isinstance(profile, dict):
        profile = clean(ControlsProfile(devices=(profile.get("devices") or [])[:MAX_DEVICES], sections=profile.get("sections") or {}))
        row = c.execute("SELECT profile FROM station_controls WHERE station_id=?", (station_id,)).fetchone()
        wheel = json.loads(row["profile"]).get("wheel") if row else None
        if wheel:
            profile = {**profile, "wheel": wheel}   # import z gry nie kasuje ustawień bazy
        c.execute("INSERT OR REPLACE INTO station_controls VALUES (?,?,?,?)",
                  (station_id, dump(profile), "import", time.time()))


def register_controls(app, db):
    from .training import enqueue

    def can_trainee(current, trainee_id):
        if current["role"] != "instructor" and current["id"] != trainee_id:
            raise HTTPException(403, "Kursant może zmieniać tylko swoje ustawienia sterowania")

    def online_idle(station_id):
        source = require_row(db, "stations", station_id)
        if source["simulated"]:
            raise HTTPException(409, "Stanowisko demonstracyjne nie ma prawdziwego sterowania")
        if not source["last_seen"] or time.time() - source["last_seen"] > 12:
            raise HTTPException(409, "Stanowisko jest offline")
        return source

    @app.get("/api/controls/stations")
    def controls_stations(current=Depends(user)):
        """Stanowiska do wyboru na stronie Sterowanie (także dla kursanta)."""
        rows = db.all("SELECT id,name,simulated,last_seen,state FROM stations WHERE archived=0 ORDER BY name")
        return [{"id": r["id"], "name": r["name"], "simulated": bool(r["simulated"]), "controllers": controllers(json.loads(r["state"] or "{}")),
                 "online": bool(r["last_seen"]) and time.time() - r["last_seen"] < 12} for r in rows]

    @app.get("/api/stations/{station_id}/controls")
    def get_station_controls(station_id: str, current=Depends(user)):
        require_row(db, "stations", station_id)
        row = db.one("SELECT profile,source,updated FROM station_controls WHERE station_id=?", (station_id,))
        return {"profile": json.loads(row["profile"]) if row else None, "source": row["source"] if row else None,
                "updated": row["updated"] if row else None}

    @app.put("/api/stations/{station_id}/controls")
    def put_station_controls(station_id: str, body: ControlsProfile, current=Depends(user)):
        if current["role"] != "instructor":
            raise HTTPException(403, "Sterowanie stanowiska zmienia instruktor – kursant zapisuje swoje ustawienia")
        require_row(db, "stations", station_id)
        profile = clean(body)
        with db.transaction() as c:
            c.execute("INSERT OR REPLACE INTO station_controls VALUES (?,?,?,?)", (station_id, dump(profile), "panel", time.time()))
            db.audit(current["id"], "controls.station", station_id, conn=c)
        return {"ok": True}

    @app.get("/api/trainees/{trainee_id}/controls")
    def get_trainee_controls(trainee_id: str, current=Depends(user)):
        can_trainee(current, trainee_id)
        return {"overrides": trainee_overrides(db, trainee_id)}

    @app.put("/api/trainees/{trainee_id}/controls")
    def put_trainee_controls(trainee_id: str, body: ControlsProfile, current=Depends(user)):
        can_trainee(current, trainee_id)
        if not db.one("SELECT user_id FROM trainees WHERE user_id=?", (trainee_id,)):
            raise HTTPException(404, "Nie znaleziono kursanta")
        overrides = clean(body)
        with db.transaction() as c:
            c.execute("INSERT OR REPLACE INTO trainee_controls VALUES (?,?,?)", (trainee_id, dump(overrides), time.time()))
            db.audit(current["id"], "controls.trainee", trainee_id, conn=c)
        return {"ok": True}

    def command(station_id, kind, payload, current, ttl=30):
        online_idle(station_id)
        with db.transaction() as c:
            command_id = enqueue(c, station_id, kind, payload, ttl=ttl)
            db.audit(current["id"], "controls." + kind, station_id, payload, c)
        return {"command_id": command_id}

    @app.post("/api/stations/{station_id}/controls/import", status_code=202)
    def import_controls(station_id: str, current=Depends(user)):
        if current["role"] != "instructor":
            raise HTTPException(403, "Import sterowania stanowiska wykonuje instruktor")
        return command(station_id, "controls_import", {}, current)

    @app.post("/api/stations/{station_id}/controls/devices", status_code=202)
    def list_devices(station_id: str, current=Depends(user)):
        return command(station_id, "controls_devices", {}, current)

    @app.post("/api/stations/{station_id}/controls/capture", status_code=202)
    def capture(station_id: str, body: CaptureIn, current=Depends(user)):
        busy = db.one("SELECT id FROM attempts WHERE station_id=? AND status IN ('preparing','ready','running','stopping')", (station_id,))
        if busy:
            raise HTTPException(409, "Na stanowisku trwa sesja – mapowanie po jej zakończeniu")
        return command(station_id, "controls_capture", {"kind": body.kind, "timeout": 10}, current, ttl=40)

    @app.post("/api/stations/{station_id}/controls/wheel", status_code=202)
    def wheel(station_id: str, current=Depends(user)):
        return command(station_id, "controls_wheel", {"role": current["role"]}, current)

    @app.post("/api/stations/{station_id}/controls/wheel/apply", status_code=202)
    def wheel_apply(station_id: str, body: WheelApply, current=Depends(user)):
        if db.one("SELECT id FROM attempts WHERE station_id=? AND status IN ('preparing','ready','running','stopping')", (station_id,)):
            raise HTTPException(409, "Na stanowisku trwa sesja – ustawienia bazy po jej zakończeniu")
        return command(station_id, "controls_wheel_apply", {"role": current["role"], "values": body.values}, current)

    @app.get("/api/commands/{command_id}")
    def command_state(command_id: str, current=Depends(user)):
        row = db.one("SELECT kind,status,result FROM commands WHERE id=?", (command_id,))
        if not row or not row["kind"].startswith("controls_"):
            raise HTTPException(404, "Nie znaleziono polecenia")
        return {"kind": row["kind"], "status": row["status"], "result": json.loads(row["result"] or "{}")}
