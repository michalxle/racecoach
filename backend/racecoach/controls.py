"""Sterowanie Assetto Corsa z panelu: profil stanowiska (sprzęt: osie, przyciski, FFB) i preferencje kursanta.

Profil ma format agenta (``racecoach_agent/controls_profile.py``): ``{"devices": [{name, product_guid}],
"sections": {SEKCJA: {KLUCZ: wartość}}}`` – urządzenia po identyfikatorze produktu, więc profil działa na
każdym stanowisku z takim samym sprzętem. Instruktor edytuje profil stanowiska albo konfigurację wspólną dla
wielu stanowisk (station_configs.py), kursant (i instruktor) – nadpisania kursanta, zapamiętane osobno dla
każdego modelu sprzętu (trainee_devices.py) i nakładane na profil stanowiska przy jego jeździe. Agent zapisuje wynik do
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
from .station_configs import register_station_configs, station_config
from .trainee_devices import hardware, new_wheel, own_at, store

# Plik z Content Managera i Custom Shaders Patch ma ponad sto sekcji; limit chroni tylko przed śmieciami.
MAX_SECTIONS, MAX_KEYS, MAX_DEVICES, MAX_CHARS = 1000, 500, 64, 500_000
NAME_LEN, VALUE_LEN = 120, 1000
AXES = {"STEER": "Kierownica", "THROTTLE": "Gaz", "BRAKES": "Hamulec", "CLUTCH": "Sprzęgło", "HANDBRAKE": "Hamulec ręczny"}
BUTTONS = {
    "GEARUP": "Bieg w górę", "GEARDN": "Bieg w dół", "HANDBRAKE": "Hamulec ręczny (przycisk)", "ABSUP": "ABS +", "ABSDN": "ABS −",
    "TCUP": "Kontrola trakcji +", "TCDN": "Kontrola trakcji −", "BALANCEUP": "Balans hamulców +", "BALANCEDN": "Balans hamulców −",
    "TURBOUP": "Turbo +", "TURBODN": "Turbo −", "ENGINE_BRAKE_UP": "Hamowanie silnikiem +", "ENGINE_BRAKE_DN": "Hamowanie silnikiem −",
    "KERS": "KERS", "DRS": "DRS", "ACTION_HEADLIGHTS": "Światła", "ACTION_HEADLIGHTS_FLASH": "Mignięcie światłami", "ACTION_HORN": "Klakson",
    "GLANCELEFT": "Spojrzenie w lewo", "GLANCERIGHT": "Spojrzenie w prawo", "GLANCEBACK": "Spojrzenie do tyłu",
    "ACTION_CHANGE_CAMERA": "Zmiana kamery", "RACECOACH_PAUSE": "Pauza i powrót do jazdy", "RACECOACH_START": "Wyjazd na tor",
    "RACECOACH_PITS": "Powrót do boksu", "RACECOACH_RESTART": "Sesja od nowa", "RACECOACH_FINISH": "Zakończenie jazdy",
    "RACECOACH_TALK": "Rozmowa z instruktorem (przytrzymaj)"}
GEARS = {**{f"GEAR_{n}": f"Bieg {n}" for n in range(1, 8)}, "GEAR_R": "Wsteczny"}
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
    kind: str = Field(pattern="^(button|axis|pedal)$")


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


def taken(value):
    return bool(value) and value != "-1"


def uses(sections):
    """Zajęte przyciski i klawisze: {co: [(sekcja, klucz, nazwa funkcji)]}. Te same zasady co frontend/src/bindings.ts."""
    found = {}
    for section, name in BUTTONS.items():
        s = sections.get(section) or {}
        if taken(s.get("JOY")) and taken(s.get("BUTTON")):
            helper = s.get("BUTTON_MODIFICATOR")
            found.setdefault((s["JOY"].upper(), s["BUTTON"], helper if taken(helper) else ""), []).append((section, "BUTTON", name))
        try:
            key = int(s.get("KEY") or "-1", 0)
        except ValueError:
            key = -1
        if key > 0:
            found.setdefault(key, []).append((section, "KEY", name))
    shifter = sections.get("SHIFTER") or {}
    if shifter.get("ACTIVE") == "1" and taken(shifter.get("JOY")):
        for gear, name in GEARS.items():
            if taken(shifter.get(gear)):
                found.setdefault((shifter["JOY"].upper(), shifter[gear], ""), []).append(("SHIFTER", gear, name))
    return found


def reject_duplicates(sections):
    """Jeden przycisk albo klawisz może mieć tylko jedną funkcję."""
    for what, owners in uses(sections).items():
        if len(owners) > 1:
            name = f"przycisk {int(what[1]) + 1 if what[1].isdigit() else what[1]}" if isinstance(what, tuple) else "klawisz"
            raise HTTPException(422, f"Jeden {name} może mieć tylko jedną funkcję, a steruje: {', '.join(o[2] for o in owners)}")


def own_bindings_win(merged, overrides):
    """Przycisk wybrany przez kursanta przestaje działać w funkcji, którą miał w profilu stanowiska."""
    own = (overrides or {}).get("sections") or {}
    for owners in uses(merged["sections"]).values():
        mine = [o for o in owners if o[1] in own.get(o[0], {})]
        if mine:
            for section, field, _ in owners:
                if (section, field) not in [o[:2] for o in mine]:
                    merged["sections"][section][field] = "-1"
    return merged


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
    """Sterowanie stanowiska: przypisana konfiguracja, a bez niej własny profil."""
    shared = station_config(db, station_id)
    if shared:
        return shared["profile"]
    row = db.one("SELECT profile FROM station_controls WHERE station_id=?", (station_id,))
    return json.loads(row["profile"]) if row else None


def effective(db, station_id, trainee_id):
    """Sterowanie dla jazdy kursanta na stanowisku albo None (zostaje controls.ini stanowiska)."""
    attached, firmware = hardware(db, station_id)
    base, extra = station_profile(db, station_id), own_at(db, trainee_id, attached, firmware)
    if not base and not extra:
        return None
    extra_here = bindings_for(extra, base, attached)
    result = own_bindings_win(merge(base, extra_here), extra_here)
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
    from .wheel_access import require_access

    def wheel_locked(before, after, current, trainee_id=None):
        """Zapis ustawień bazy: instruktor zawsze, kursant za zgodą, a profil stanowiska z ekranu stanowiska nigdy."""
        if ((before or {}).get("wheel") or None) == (after.get("wheel") or None) or current["role"] in ("instructor", "service"):
            return
        if trainee_id is None:
            raise HTTPException(403, "Ustawienia bazy całego stanowiska zmienia instruktor. Swoje zapiszesz po zalogowaniu się")
        require_access(db, trainee_id)

    def own_profile(station_id):
        shared = station_config(db, station_id)
        if shared:
            raise HTTPException(409, f"To stanowisko korzysta z konfiguracji „{shared['name']}” – zmienia ją instruktor w panelu")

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
        shared = station_config(db, station_id)
        if shared:
            return {"profile": shared["profile"], "source": "config", "updated": shared["updated"], "config": {"id": shared["id"], "name": shared["name"]}}
        row = db.one("SELECT profile,source,updated FROM station_controls WHERE station_id=?", (station_id,))
        return {"profile": json.loads(row["profile"]) if row else None, "source": row["source"] if row else None,
                "updated": row["updated"] if row else None, "config": None}

    @app.put("/api/stations/{station_id}/controls")
    def put_station_controls(station_id: str, body: ControlsProfile, current=Depends(user)):
        if current["role"] not in ("instructor", "station"):
            raise HTTPException(403, "Sterowanie stanowiska zmienia instruktor – kursant zapisuje swoje ustawienia")
        require_row(db, "stations", station_id)
        own_profile(station_id)
        profile = clean(body)
        reject_duplicates(profile["sections"])
        wheel_locked(station_profile(db, station_id), profile, current)
        with db.transaction() as c:
            c.execute("INSERT OR REPLACE INTO station_controls VALUES (?,?,?,?)", (station_id, dump(profile), "panel", time.time()))
            db.audit(current["id"], "controls.station", station_id, conn=c)
        return {"ok": True}

    @app.get("/api/trainees/{trainee_id}/controls")
    def get_trainee_controls(trainee_id: str, station_id: str = "", current=Depends(user)):
        """Ustawienia osoby dla sprzętu tego stanowiska. ``new_wheel``: kierownica, której ta osoba jeszcze nie ustawiała."""
        can_trainee(current, trainee_id)
        station_id = current.get("station_id") or station_id
        attached, firmware = hardware(db, station_id)
        return {"overrides": own_at(db, trainee_id, attached, firmware),
                "new_wheel": new_wheel(db, trainee_id, station_profile(db, station_id), attached)}

    @app.put("/api/trainees/{trainee_id}/controls")
    def put_trainee_controls(trainee_id: str, body: ControlsProfile, station_id: str = "", current=Depends(user)):
        can_trainee(current, trainee_id)
        if not db.one("SELECT user_id FROM trainees WHERE user_id=?", (trainee_id,)):
            raise HTTPException(404, "Nie znaleziono kursanta")
        overrides = clean(body)
        reject_duplicates(overrides["sections"])
        station_id = current.get("station_id") or station_id
        attached, firmware = hardware(db, station_id)
        wheel_locked(own_at(db, trainee_id, attached, firmware), overrides, current, trainee_id)
        with db.transaction() as c:
            store(c, db, trainee_id, overrides, station_profile(db, station_id), attached, firmware)
            db.audit(current["id"], "controls.trainee", trainee_id, conn=c)
        return {"ok": True}

    def command(station_id, kind, payload, current, ttl=30):
        online_idle(station_id)
        with db.transaction() as c:
            if kind == "controls_devices":
                # Podgląd pedałów pyta co chwilę: bez śladu w dzienniku i bez gromadzenia starych odczytów.
                c.execute("DELETE FROM commands WHERE kind='controls_devices' AND station_id=? AND created<?", (station_id, time.time() - 60))
            else:
                db.audit(current["id"], "controls." + kind, station_id, payload, c)
            command_id = enqueue(c, station_id, kind, payload, ttl=ttl)
        return {"command_id": command_id}

    @app.post("/api/stations/{station_id}/controls/import", status_code=202)
    def import_controls(station_id: str, current=Depends(user)):
        if current["role"] not in ("instructor", "station"):
            raise HTTPException(403, "Import sterowania stanowiska wykonuje instruktor")
        own_profile(station_id)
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
        if current["role"] == "trainee":
            require_access(db, current["id"])
        return command(station_id, "controls_wheel", {"role": current["role"]}, current)

    @app.post("/api/stations/{station_id}/controls/wheel/apply", status_code=202)
    def wheel_apply(station_id: str, body: WheelApply, current=Depends(user)):
        if current["role"] == "trainee":
            require_access(db, current["id"])
        if db.one("SELECT id FROM attempts WHERE station_id=? AND status IN ('preparing','ready','running','stopping')", (station_id,)):
            raise HTTPException(409, "Na stanowisku trwa sesja – ustawienia bazy po jej zakończeniu")
        return command(station_id, "controls_wheel_apply", {"role": current["role"], "values": body.values}, current)

    @app.get("/api/commands/{command_id}")
    def command_state(command_id: str, current=Depends(user)):
        row = db.one("SELECT kind,status,result FROM commands WHERE id=?", (command_id,))
        if not row or not row["kind"].startswith("controls_"):
            raise HTTPException(404, "Nie znaleziono polecenia")
        return {"kind": row["kind"], "status": row["status"], "result": json.loads(row["result"] or "{}")}

    register_station_configs(app, db, clean, reject_duplicates, station_profile, ControlsProfile)

    app.state.control_handlers = {"stations": controls_stations, "get_station": get_station_controls, "put_station": put_station_controls,
                                  "import": import_controls, "devices": list_devices, "capture": capture, "command": command_state}
