"""Zgoda instruktora na zmianę ustawień bazy DD (jak w DD Control) przez kursanta.

Zgoda należy do osoby, nie do stanowiska: działa na każdym stanowisku, aż minie czas wyznaczony przez instruktora albo instruktor
ją cofnie. Sterowanie w grze (osie, przyciski, siła w grze) zgody nie wymaga. Ustawienia zapisane w czasie zgody zostają osobie
i działają przy jej jazdach także później.
"""
from __future__ import annotations

import time

from fastapi import Depends, HTTPException
from pydantic import Field

from .accounts import require_trainee
from .app import instructor, user
from .models import Model

REQUEST_TTL = 1800   # prośba bez decyzji wygasa po 30 min
LOCKED = "Ustawienia bazy DD odblokowuje instruktor. Wyślij prośbę i poczekaj na zgodę"


class WheelGrant(Model):
    minutes: int = Field(ge=5, le=1440)


class WheelRefusal(Model):
    reason: str = Field(default="", max_length=300)


def access(db, trainee_id):
    """{"status": "open" | "pending" | "rejected" | "locked", "until", "reason"}."""
    row = db.one("SELECT * FROM wheel_access WHERE trainee_id=?", (trainee_id,)) or {}
    now, status = time.time(), row.get("status", "locked")
    if status == "open" and row["until"] <= now or status == "pending" and row["updated"] < now - REQUEST_TTL:
        status = "locked"
    return {"status": status, "until": row["until"] if status == "open" else None, "reason": row["reason"] if status == "rejected" else ""}


def require_access(db, trainee_id):
    if access(db, trainee_id)["status"] != "open":
        raise HTTPException(403, LOCKED)


def ask(db, trainee_id, place=""):
    """Prośba kursanta (z panelu albo z ekranu stanowiska ``place``). Ponowna niczego nie zmienia."""
    require_trainee(db, trainee_id)
    if access(db, trainee_id)["status"] not in ("open", "pending"):
        with db.transaction() as c:
            c.execute("INSERT OR REPLACE INTO wheel_access VALUES (?,?,?,?,?,?)", (trainee_id, "pending", None, "", place, time.time()))
            db.audit(trainee_id, "wheel.request", trainee_id, {"place": place}, c)
    return access(db, trainee_id)


def register_wheel_access(app, db):
    def own(current, trainee_id):
        if current["role"] == "trainee" and current["id"] != trainee_id:
            raise HTTPException(403, "To prośba innego kursanta")

    @app.get("/api/trainees/{trainee_id}/wheel-access")
    def get_access(trainee_id: str, current=Depends(user)):
        own(current, trainee_id)
        return access(db, trainee_id)

    @app.post("/api/trainees/{trainee_id}/wheel-access")
    def request_access(trainee_id: str, current=Depends(user)):
        own(current, trainee_id)
        return ask(db, trainee_id, current.get("station_name", ""))

    @app.get("/api/wheel-access")
    def list_access(actor=Depends(instructor)):
        """Prośby czekające na decyzję i zgody, które jeszcze trwają."""
        rows = db.all("SELECT w.trainee_id,w.place,w.updated,u.name AS trainee_name FROM wheel_access w JOIN users u ON u.id=w.trainee_id "
                      "WHERE w.status IN ('pending','open') ORDER BY w.updated")
        rows = [{**r, **access(db, r["trainee_id"])} for r in rows]
        return [r for r in rows if r["status"] in ("pending", "open")]

    def decide(trainee_id, actor, status, until=None, reason="", only=()):
        require_trainee(db, trainee_id)
        with db.transaction() as c:
            # Dwóch instruktorów: druga decyzja w sprawie rozpatrzonej prośby jest odrzucana.
            if only and access(db, trainee_id)["status"] not in only:
                raise HTTPException(409, "Ta prośba jest już rozpatrzona albo wygasła")
            c.execute("INSERT OR REPLACE INTO wheel_access VALUES (?,?,?,?,?,?)", (trainee_id, status, until, reason, "", time.time()))
            db.audit(actor["id"], "wheel." + status, trainee_id, {"until": until, "reason": reason}, c)
        return access(db, trainee_id)

    @app.post("/api/trainees/{trainee_id}/wheel-access/grant")
    def grant(trainee_id: str, body: WheelGrant, actor=Depends(instructor)):
        return decide(trainee_id, actor, "open", until=time.time() + body.minutes * 60)

    @app.post("/api/trainees/{trainee_id}/wheel-access/reject")
    def reject(trainee_id: str, body: WheelRefusal, actor=Depends(instructor)):
        return decide(trainee_id, actor, "rejected", reason=body.reason.strip(), only=("pending",))

    @app.post("/api/trainees/{trainee_id}/wheel-access/revoke")
    def revoke(trainee_id: str, actor=Depends(instructor)):
        return decide(trainee_id, actor, "locked", only=("open",))
