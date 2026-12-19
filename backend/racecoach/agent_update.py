"""Wersje stanowisk i aktualizacja agenta z panelu.

Wersję wyznacza skrót plików agenta (``agent/`` obok centrali), bo numer wersji nie zmienia się przy każdej poprawce.
Stanowisko podaje swój skrót w sygnale życia; inny skrót = inna wersja. Na polecenie instruktora agent pobiera paczkę
z tej samej centrali (swoim tokenem), sprawdza jej sumę, próbuje ją uruchomić na boku i dopiero wtedy podmienia pliki.

Uwaga: paczka to kod wykonywany na stanowisku. Dlatego polecenie może zlecić tylko instruktor, a paczkę wydaje wyłącznie
centrala, z którą stanowisko jest połączone.
"""
from __future__ import annotations

import hashlib
import io
import json
import time
import zipfile
from pathlib import Path

from fastapi import Depends, HTTPException, Response

from .app import instructor, require_row, station

AGENT_DIR = Path(__file__).resolve().parents[2] / "agent"
TEXT = {".py", ".js", ".css", ".html", ".lua", ".ini", ".toml", ".json"}


def agent_files(folder):
    """Pliki agenta (bez plików roboczych Pythona), ścieżki względne z ukośnikiem."""
    folder = Path(folder)
    found = [p for p in (folder / "racecoach_agent").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    return sorted([(p.relative_to(folder).as_posix(), p) for p in found + [folder / "pyproject.toml"] if p.is_file()])


def build_id(folder):
    """Skrót wersji. Końce linii się nie liczą – git na Windows zapisuje te same pliki z CRLF albo LF.
    Taki sam algorytm ma stanowisko (racecoach_agent/updater.py)."""
    digest = hashlib.sha256()
    for name, path in agent_files(folder):
        data = path.read_bytes()
        if path.suffix in TEXT:
            data = data.replace(b"\r\n", b"\n")
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()[:16]


def package(folder):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, path in agent_files(folder):
            archive.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), path.read_bytes())
    return buffer.getvalue()


def version_state(state, expected):
    """"" (nieznana wersja albo stanowisko demo), "current" albo "different"."""
    build = state.get("build")
    if not expected or not state.get("version") or str(state.get("version")).startswith("demo"):
        return ""
    return "current" if build == expected else "different"


def register_agent_update(app, db):
    # Wersja i paczka z chwili startu centrali: edycja plików w trakcie pracy nie rozsyła niedokończonego kodu.
    available = (AGENT_DIR / "racecoach_agent").is_dir()
    app.state.agent_build = build_id(AGENT_DIR) if available else ""
    content = package(AGENT_DIR) if available else b""
    checksum = hashlib.sha256(content).hexdigest()
    app.state.agent_order = {"build": app.state.agent_build, "sha256": checksum}

    @app.get("/api/agent/package")
    def download(source=Depends(station)):
        if not available:
            raise HTTPException(404, "Ta centrala nie ma plików agenta")
        return Response(content, media_type="application/zip", headers={"X-Package-Sha256": checksum})

    @app.post("/api/stations/{station_id}/update", status_code=202)
    def update(station_id: str, actor=Depends(instructor)):
        from .training import enqueue
        source = require_row(db, "stations", station_id)
        state = json.loads(source["state"] or "{}")
        if source["simulated"] or not available:
            raise HTTPException(409, "Tego stanowiska nie można zaktualizować z panelu")
        if not source["last_seen"] or time.time() - source["last_seen"] > 12:
            raise HTTPException(409, "Stanowisko jest offline – włącz je i spróbuj ponownie")
        if version_state(state, app.state.agent_build) == "current":
            raise HTTPException(409, "Stanowisko ma już aktualną wersję")
        if "agent.update" not in state.get("capabilities", []):
            raise HTTPException(409, "To stanowisko ma wersję, która nie umie się jeszcze zaktualizować sama. Skopiuj na nie nowy folder "
                                     "RaceCoach i uruchom START-Stanowisko.bat")
        if state.get("game") != "idle" or db.one("SELECT id FROM attempts WHERE station_id=? AND status IN "
                                                 "('preparing','ready','running','stopping','attention')", (station_id,)):
            raise HTTPException(409, "Zakończ jazdę na tym stanowisku przed aktualizacją")
        with db.transaction() as c:
            if c.execute("SELECT id FROM commands WHERE station_id=? AND kind='update_agent' AND status IN ('queued','accepted','running') "
                         "AND expires>?", (station_id, time.time())).fetchone():
                raise HTTPException(409, "Aktualizacja tego stanowiska już trwa")
            command = enqueue(c, station_id, "update_agent", app.state.agent_order, ttl=180)
            db.audit(actor["id"], "station.update", station_id, {"from": state.get("build"), "to": app.state.agent_build}, c)
        return {"command_id": command}
