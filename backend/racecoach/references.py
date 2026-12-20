"""Z czym kursant porównuje jazdę: wzorzec scenariusza, własny rekord albo okrążenie instruktora.

Instruktor jeździ na stanowisku na swoim koncie i udostępnia wybrane okrążenie wskazanym kursantom. Kursant wybiera wzorzec dla
połączenia tor + auto; wybór działa w delcie, duchu i wskazówkach następnych jazd, dopóki go nie zmieni.
"""
from __future__ import annotations

import time
from typing import Literal

from fastapi import Depends, HTTPException, Query
from pydantic import Field

from .accounts import PUBLIC_NAME, require_trainee
from .app import instructor, require_row, user
from .models import Model

PLACE = ("json_extract(r.scenario,'$.track_id')=? AND json_extract(r.scenario,'$.layout')=? AND json_extract(r.scenario,'$.car')=?")


class ShareIn(Model):
    lap: int = Field(ge=0)
    trainee_ids: list[str] = Field(default_factory=list, max_length=200)


class ReferenceChoice(Model):
    track: str = Field(max_length=100)
    layout: str = Field(default="", max_length=100)
    car: str = Field(max_length=100)
    source: Literal["auto", "exercise", "own", "shared"]
    attempt_id: str | None = Field(default=None, max_length=64)


def shared_with(db, trainee_id, track, layout, car):
    """Okrążenia instruktorów udostępnione tej osobie na tym torze i w tym aucie, od najnowszych."""
    return db.all(f"SELECT s.attempt_id,s.lap,s.created,{PUBLIC_NAME} AS name,l.time_ms FROM shared_laps s JOIN attempts a ON a.id=s.attempt_id "
                  f"JOIN runs r ON r.id=a.run_id JOIN users u ON u.id=a.trainee_id LEFT JOIN laps l ON l.attempt_id=s.attempt_id AND l.lap=s.lap "
                  f"WHERE s.trainee_id=? AND {PLACE} ORDER BY s.created DESC", (trainee_id, track, layout, car))


def choice(db, trainee_id, scenario):
    """{"source", "attempt_id", "lap"} – wybór osoby dla toru i auta sesji; cofnięte udostępnienie wraca do wzorca automatycznego."""
    place = (trainee_id, scenario["track_id"], scenario["layout"], scenario["car"])
    row = db.one("SELECT source,attempt_id FROM reference_choices WHERE trainee_id=? AND track=? AND layout=? AND car=?", place)
    if row and row["source"] == "shared":
        lap = db.one("SELECT lap FROM shared_laps WHERE attempt_id=? AND trainee_id=?", (row["attempt_id"], trainee_id))
        return {**row, **lap} if lap else {"source": "auto"}
    return row or {"source": "auto"}


def register_references(app, db):
    @app.get("/api/attempts/{attempt_id}/shares")
    def shares(attempt_id: str, actor=Depends(instructor)):
        require_row(db, "attempts", attempt_id)
        rows = db.all("SELECT trainee_id,lap FROM shared_laps WHERE attempt_id=?", (attempt_id,))
        return {"lap": rows[0]["lap"] if rows else None, "trainee_ids": [r["trainee_id"] for r in rows]}

    @app.put("/api/attempts/{attempt_id}/shares")
    def share(attempt_id: str, body: ShareIn, actor=Depends(instructor)):
        """Jedno okrążenie przejazdu instruktora dla wskazanych kursantów; pusta lista cofa udostępnienie."""
        from .telemetry import load_samples, select_lap, split_laps
        attempt = require_row(db, "attempts", attempt_id)
        if require_row(db, "users", attempt["trainee_id"])["role"] != "instructor":
            raise HTTPException(422, "Udostępnić można przejazd instruktora. Przejazd kursanta możesz ustawić jako wzorzec scenariusza")
        if attempt["status"] not in ("completed", "interrupted"):
            raise HTTPException(409, "Udostępnić można zakończony przejazd")
        if body.trainee_ids:
            select_lap(split_laps(load_samples(db, attempt_id)), body.lap)
        for trainee_id in body.trainee_ids:
            require_trainee(db, trainee_id)
        with db.transaction() as c:
            c.execute("DELETE FROM shared_laps WHERE attempt_id=?", (attempt_id,))
            c.executemany("INSERT INTO shared_laps VALUES (?,?,?,?,?)",
                          [(attempt_id, t, body.lap, actor["id"], time.time()) for t in dict.fromkeys(body.trainee_ids)])
            db.audit(actor["id"], "lap.share", attempt_id, body.model_dump(), c)
        return {"ok": True}

    @app.get("/api/references")
    def references(track: str = Query(max_length=100), car: str = Query(max_length=100), layout: str = Query("", max_length=100),
                   current=Depends(user)):
        return {"choice": choice(db, current["id"], {"track_id": track, "layout": layout, "car": car}),
                "shared": shared_with(db, current["id"], track, layout, car)}

    @app.put("/api/references")
    def choose(body: ReferenceChoice, current=Depends(user)):
        if current["role"] != "trainee":
            raise HTTPException(403, "Wzorzec do porównania wybiera kursant")
        attempt_id = body.attempt_id if body.source == "shared" else None
        if body.source == "shared" and not any(s["attempt_id"] == attempt_id for s in
                                               shared_with(db, current["id"], body.track, body.layout, body.car)):
            raise HTTPException(404, "To okrążenie nie jest już udostępnione")
        with db.transaction() as c:
            c.execute("INSERT OR REPLACE INTO reference_choices VALUES (?,?,?,?,?,?)",
                      (current["id"], body.track, body.layout, body.car, body.source, attempt_id))
        return {"ok": True}
