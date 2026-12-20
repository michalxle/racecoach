"""Widok sali na telewizor lub projektor: /sala?kod=… bez logowania, tylko podgląd.

Adres działa dopiero po włączeniu przez instruktora i tylko z kodem; nowy kod unieważnia poprzedni link. Dane są tylko do odczytu
i zawierają same nicki (bez nicku – imię i pierwsza litera nazwiska): żadnych nazwisk, e-maili, notatek i ocen.
"""
from __future__ import annotations

import hmac
import json
import secrets
import time

from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse

from .accounts import SCREEN_NAME
from .app import ROOT, instructor
from .classes import seat
from .db import dump
from .race import qualifying, stage_of

KEY = "hall_code"
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"      # bez znaków, które łatwo pomylić przy przepisywaniu
ONLINE_S, FRESH_S = 12, 5
ACTIVE = "('preparing','ready','running','stopping')"


def stored_code(db):
    row = db.one("SELECT value FROM settings WHERE key=?", (KEY,))
    return json.loads(row["value"]) if row else None


def register_hall(app, db):
    def link(code):
        from .group_server import lan_address
        return {"code": code, "path": f"/sala?kod={code}" if code else None, "host": lan_address()}

    @app.get("/api/hall/link")
    def hall_link(actor=Depends(instructor)):
        return link(stored_code(db))

    @app.post("/api/hall/link")
    def new_link(actor=Depends(instructor)):
        code = "".join(secrets.choice(LETTERS) for _ in range(8))
        with db.transaction() as c:
            c.execute("INSERT OR REPLACE INTO settings VALUES (?,?,?)", (KEY, dump(code), time.time()))
            db.audit(actor["id"], "hall.link", "hall", conn=c)
        return link(code)

    @app.delete("/api/hall/link")
    def close_link(actor=Depends(instructor)):
        with db.transaction() as c:
            c.execute("DELETE FROM settings WHERE key=?", (KEY,))
            db.audit(actor["id"], "hall.off", "hall", conn=c)
        return link(None)

    def station_tile(row):
        state = json.loads(row["state"] or "{}")
        online = bool(row["last_seen"]) and time.time() - row["last_seen"] < ONLINE_S
        drive = db.one(f"SELECT a.id,a.status,{SCREEN_NAME} AS name,json_extract(r.scenario,'$.title') AS title,json_extract(r.scenario,'$.track.name') AS track "
                       f"FROM attempts a JOIN users u ON u.id=a.trainee_id JOIN runs r ON r.id=a.run_id WHERE a.station_id=? AND a.status IN {ACTIVE} "
                       "ORDER BY a.created DESC LIMIT 1", (row["id"],))
        live = ((state.get("coach") or {}).get("live") or {}) if drive and online else {}
        watched = (state.get("replay") or {}) if online and not drive else {}
        waiting = None if drive else seat(db, row["id"])
        queue = db.all(f"SELECT {SCREEN_NAME} AS name,COALESCE(e.title,'') AS title FROM station_queue q JOIN users u ON u.id=q.trainee_id "
                       "JOIN exercises e ON e.id=q.exercise_id WHERE q.station_id=? ORDER BY q.created", (row["id"],))
        return {"id": row["id"], "name": row["name"],
                "state": "offline" if not online else "driving" if drive and drive["status"] == "running" else "preparing" if drive else "replay" if watched else "free",
                "attempt_id": drive["id"] if drive else None, "driver": drive["name"] if drive else watched.get("driver"), "title": drive["title"] if drive else watched.get("title"), "track": drive["track"] if drive else None,
                "lap_no": live.get("lap_no"), "current_ms": live.get("current_ms"), "last_ms": live.get("last_ms"), "best_ms": live.get("best_ms"),
                "delta_ms": live.get("delta_ms"), "waiting_for": waiting["nickname"] if waiting else None, "queue": queue}

    def group(row, known):
        from .extras import live_standings
        scenario = json.loads(row["scenario"])
        people = db.all(f"SELECT a.id,a.status,{SCREEN_NAME} AS name,s.state,s.last_seen FROM attempts a JOIN users u ON u.id=a.trainee_id "
                        "JOIN stations s ON s.id=a.station_id WHERE a.run_id=? ORDER BY a.created", (row["id"],))
        cars = []
        for n, p in enumerate(people):
            live = json.loads(p["state"] or "{}").get("telemetry") or {}
            if p["status"] == "running" and p["last_seen"] and time.time() - p["last_seen"] < FRESH_S and live.get("x") is not None and live.get("z") is not None:
                cars.append({"id": p["id"], "name": p["name"], "x": live["x"], "z": live["z"], "color": n})
        laps, names, stage = scenario.get("race_laps"), {p["id"]: p["name"] for p in people}, stage_of(scenario)
        if stage == "qualify":
            table = [{"attempt_id": r["attempt_id"], "position": r["position"], "name": names[r["attempt_id"]], "laps": r["laps"], "best_ms": r["best_ms"],
                      "gap_s": r["gap_ms"] / 1000 if r["gap_ms"] is not None else None, "finished": False} for r in qualifying(db, row["id"])]
        elif laps:
            table = [{**{k: r.get(k) for k in ("attempt_id", "position", "laps", "gap_s", "best_ms", "finished", "penalty_s")}, "name": names[r["attempt_id"]]}
                     for r in live_standings(app, db, row["id"])]
        else:
            # Bez wyścigu kolejność ustala najlepsze zaliczone okrążenie.
            table = []
            for p in people:
                lap = db.one("SELECT COUNT(*) AS n,MIN(CASE WHEN valid=1 THEN time_ms END) AS best FROM laps WHERE attempt_id=? AND outlap=0", (p["id"],))
                table.append({"attempt_id": p["id"], "name": p["name"], "laps": lap["n"], "best_ms": lap["best"], "gap_s": None, "finished": False})
            table.sort(key=lambda r: (r["best_ms"] is None, r["best_ms"] or 0))
            for position, r in enumerate(table, 1):
                r["position"] = position
                if position > 1 and r["best_ms"] and table[0]["best_ms"]:
                    r["gap_s"] = round((r["best_ms"] - table[0]["best_ms"]) / 1000, 3)
        track = scenario["track"]
        return {"id": row["id"], "title": scenario.get("title") or "", "race_laps": laps, "stage": stage, "waiting": stage == "practice",
                "cars": cars, "table": table, "track_key": scenario["track_key"],
                # Obrys toru ma ok. 70 KB, więc ekran dostaje go raz.
                "track": None if scenario["track_key"] == known else {
                    **{k: track.get(k) for k in ("id", "name", "layout", "length", "geometry", "source")}, "sections": track.get("sections") or []}}

    @app.get("/api/hall")
    def hall(request: Request, kod: str = "", track: str = ""):
        code = stored_code(db)
        if not code or not hmac.compare_digest(kod.strip().upper().encode(), code.encode()):
            # Licznik prób dotyczy tylko błędnych kodów: ekran z dobrym kodem pyta co sekundę.
            if not app.state.login_limiter.allow("hall:" + (request.client.host if request.client else "local")):
                raise HTTPException(429, "Zbyt wiele prób. Spróbuj ponownie za 5 minut")
            raise HTTPException(403, "Ten link nie działa. Poproś instruktora o nowy")
        runs = db.all("SELECT r.id,r.scenario FROM runs r WHERE r.mode='multiplayer' AND r.status NOT IN ('completed','interrupted') "
                      "ORDER BY r.created DESC LIMIT 1")
        return {"time": time.time(), "stations": [station_tile(r) for r in db.all("SELECT id,name,state,last_seen FROM stations WHERE archived=0 ORDER BY name")],
                "group": group(runs[0], track) if runs else None}

    @app.get("/sala", include_in_schema=False)
    def hall_page():
        page = ROOT / "frontend" / "dist" / "sala.html"
        if not page.is_file():
            raise HTTPException(404, "Panel nie jest zbudowany")
        return FileResponse(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})
