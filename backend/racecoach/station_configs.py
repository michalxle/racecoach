"""Konfiguracje stanowisk: nazwany zestaw sterowania i ustawień bazy DD, który instruktor przypisuje wielu stanowiskom.

Stanowisko z konfiguracją korzysta z niej zamiast z własnego profilu, więc jedna zmiana dotyczy wszystkich naraz. Limit mocy bazy
zostaje osobny dla każdego stanowiska i pilnuje go program stanowiska. Ustawienia bazy trafiają do wolnych stanowisk od razu,
a sterowanie w grze przy następnej jeździe.
"""
import json
import sqlite3
import time

from fastapi import Depends, HTTPException
from pydantic import Field

from .accounts import ACTIVE_ATTEMPT
from .db import dump, uid
from .models import Model


class ConfigCreate(Model):
    name: str = Field(min_length=2, max_length=60)
    station_id: str | None = Field(default=None, max_length=64)      # na wzór obecnych ustawień stanowiska
    config_id: str | None = Field(default=None, max_length=64)       # kopia innej konfiguracji


class ConfigRename(Model):
    name: str = Field(min_length=2, max_length=60)


class ConfigAssign(Model):
    config_id: str | None = Field(default=None, max_length=64)


def station_config(db, station_id):
    """Konfiguracja przypisana stanowisku ({"id", "name", "profile", "updated"}) albo None."""
    row = db.one("SELECT c.id,c.name,c.profile,c.updated FROM station_configs c JOIN stations s ON s.config_id=c.id WHERE s.id=?", (station_id,))
    return {**row, "profile": json.loads(row["profile"])} if row else None


def register_station_configs(app, db, clean, reject_duplicates, station_profile, ControlsProfile):
    from .app import instructor, require_row
    from .training import enqueue

    def apply_base(c, station_id):
        """Ustawienia bazy DD od razu na wolnym stanowisku; zajęte i wyłączone dostaną je przy następnej jeździe."""
        wheel = (station_profile(db, station_id) or {}).get("wheel")
        row = db.one("SELECT state,last_seen,simulated FROM stations WHERE id=?", (station_id,))
        state = json.loads(row["state"] or "{}")
        hardware = state.get("hardware") or {}
        if not wheel or row["simulated"] or time.time() - (row["last_seen"] or 0) > 12 or state.get("game") != "idle" \
                or not hardware.get("connected") or hardware.get("firmware_id") != wheel["firmware"] \
                or db.one(f"SELECT 1 FROM attempts WHERE station_id=? AND {ACTIVE_ATTEMPT}", (station_id,)):
            return
        enqueue(c, station_id, "controls_wheel_apply", {"role": "instructor", "values": wheel["values"]}, ttl=30)

    def taken(name):
        raise HTTPException(409, f"Konfiguracja „{name}” już istnieje")

    @app.get("/api/station-configs")
    def configs(actor=Depends(instructor)):
        used = db.all("SELECT id,name,config_id FROM stations WHERE archived=0 AND config_id IS NOT NULL ORDER BY name")
        return [{**row, "stations": [{"id": s["id"], "name": s["name"]} for s in used if s["config_id"] == row["id"]]}
                for row in db.all("SELECT id,name,updated FROM station_configs ORDER BY name")]

    @app.post("/api/station-configs", status_code=201)
    def create(body: ConfigCreate, actor=Depends(instructor)):
        profile = {"devices": [], "sections": {}}
        if body.config_id:
            profile = json.loads(require_row(db, "station_configs", body.config_id)["profile"])
        elif body.station_id:
            require_row(db, "stations", body.station_id)
            profile = station_profile(db, body.station_id) or profile
        row_id, name = uid(), body.name.strip()
        try:
            with db.transaction() as c:
                c.execute("INSERT INTO station_configs VALUES (?,?,?,?)", (row_id, name, dump(profile), time.time()))
                db.audit(actor["id"], "config.create", row_id, {"name": name}, c)
        except sqlite3.IntegrityError:
            taken(name)
        return {"id": row_id}

    @app.get("/api/station-configs/{config_id}")
    def read(config_id: str, actor=Depends(instructor)):
        row = require_row(db, "station_configs", config_id)
        return {**row, "profile": json.loads(row["profile"])}

    @app.put("/api/station-configs/{config_id}")
    def save(config_id: str, body: ControlsProfile, actor=Depends(instructor)):
        require_row(db, "station_configs", config_id)
        profile = clean(body)
        reject_duplicates(profile["sections"])
        with db.transaction() as c:
            c.execute("UPDATE station_configs SET profile=?,updated=? WHERE id=?", (dump(profile), time.time(), config_id))
            db.audit(actor["id"], "config.save", config_id, conn=c)
            stations = [r["id"] for r in db.all("SELECT id FROM stations WHERE config_id=? AND archived=0", (config_id,))]
            for station_id in stations:
                apply_base(c, station_id)
        return {"ok": True, "stations": len(stations)}

    @app.patch("/api/station-configs/{config_id}")
    def rename(config_id: str, body: ConfigRename, actor=Depends(instructor)):
        require_row(db, "station_configs", config_id)
        try:
            with db.transaction() as c:
                c.execute("UPDATE station_configs SET name=? WHERE id=?", (body.name.strip(), config_id))
                db.audit(actor["id"], "config.rename", config_id, {"name": body.name.strip()}, c)
        except sqlite3.IntegrityError:
            taken(body.name.strip())
        return {"ok": True}

    @app.delete("/api/station-configs/{config_id}")
    def delete(config_id: str, actor=Depends(instructor)):
        row = require_row(db, "station_configs", config_id)
        with db.transaction() as c:
            used = [r["name"] for r in db.all("SELECT name FROM stations WHERE config_id=? AND archived=0", (config_id,))]
            if used:
                raise HTTPException(409, f"Z tej konfiguracji korzystają: {', '.join(used)}. Najpierw przypisz im inną")
            c.execute("UPDATE stations SET config_id=NULL WHERE config_id=?", (config_id,))
            c.execute("DELETE FROM station_configs WHERE id=?", (config_id,))
            db.audit(actor["id"], "config.delete", config_id, {"name": row["name"]}, c)
        return {"ok": True}

    @app.put("/api/stations/{station_id}/config")
    def assign(station_id: str, body: ConfigAssign, actor=Depends(instructor)):
        require_row(db, "stations", station_id)
        if body.config_id:
            require_row(db, "station_configs", body.config_id)
        with db.transaction() as c:
            c.execute("UPDATE stations SET config_id=? WHERE id=?", (body.config_id, station_id))
            db.audit(actor["id"], "config.assign", station_id, {"config_id": body.config_id}, c)
            apply_base(c, station_id)
        return {"ok": True}
