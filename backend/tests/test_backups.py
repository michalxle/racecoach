"""Kopie bazy: codzienne, przed aktualizacją, na żądanie i odtwarzanie z panelu."""
import sqlite3
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from racecoach import backups as module
from racecoach.app import create_app
from racecoach.backups import outdated


def name(when, kind="daily"):
    return f"racecoach-{when:%Y%m%d-%H%M%S}-{kind}.sqlite3"


def test_keeps_two_weeks_of_days_and_eight_weeks_before():
    today = datetime(2026, 12, 20, 3)
    days = [name(today - timedelta(days=n)) for n in range(120)]
    kept = sorted(set(days) - set(outdated(days)), reverse=True)
    assert kept[:14] == days[:14] and len(kept) == 22
    weeks = [datetime.strptime(k[10:18], "%Y%m%d").isocalendar()[:2] for k in kept[14:]]
    assert len(set(weeks)) == 8
    others = [name(today - timedelta(days=n), kind) for kind in ("update", "restore", "manual") for n in range(9)]
    gone = outdated(others + ["notatki.sqlite3"])
    assert len(gone) == 8 and not any("manual" in g or "notatki" in g for g in gone)


def test_daily_copy_once_a_day_to_both_folders_with_a_warning(logged, tmp_path):
    second = tmp_path / "pendrive"
    second.mkdir()
    b = logged.app.state.backups
    assert logged.put("/api/backups/settings", json={"second": str(second)}).status_code == 200
    b.daily(); b.daily()
    (row,) = logged.get("/api/backups").json()["items"]
    assert row["kind"] == "daily" and sorted(row["places"]) == ["main", "second"]
    second.rename(tmp_path / "wyjety")
    made = logged.post("/api/backups").json()
    assert "drugim folderze" in made["warning"] and logged.get("/api/backups").json()["warning"] == made["warning"]
    assert logged.get(f"/api/backups/{made['name']}/download").content.startswith(b"SQLite format 3")
    for wrong in ("E:nie-ma", "kopie", str(b.folder)):
        assert logged.put("/api/backups/settings", json={"second": wrong}).status_code == 422
    assert logged.put("/api/backups/settings", json={"second": ""}).status_code == 200
    assert logged.get("/api/backups").json()["warning"] == ""
    b.save_state(last_daily=time.time() - 3 * 86400)
    logged.app.state.started -= 3 * 86400
    assert "dwóch dni" in logged.get("/api/backups").json()["warning"]


def test_failed_copy_is_reported_and_leaves_no_broken_file(logged, monkeypatch):
    monkeypatch.setattr(module.shutil, "disk_usage", lambda path: type("Disk", (), {"free": 10}))
    assert logged.post("/api/backups").status_code == 500
    state = logged.get("/api/backups").json()
    assert "miejsca" in state["warning"] and state["items"] == []


def test_restore_returns_old_data_but_keeps_stations_and_a_way_back(logged):
    c, db = logged, logged.app.state.db
    trainee = lambda n: c.post("/api/trainees", json={"name": n, "email": f"{n}@local", "password": "haslo-kursanta"}).json()["id"]
    station = lambda n: c.post("/api/stations", json={"name": n}).json()
    old, first = trainee("Anna"), station("Pierwsze")
    copy = c.post("/api/backups").json()["name"]
    trainee("Piotr")
    second, token = station("Drugie"), c.post(f"/api/stations/{first['id']}/token").json()["token"]
    changes = {r["name"]: (r["lost"], r["back"]) for r in c.get(f"/api/backups/{copy}").json()["changes"]}
    assert changes["kursanci"] == (1, 0) and changes["stanowiska"] == (1, 0) and changes["przejazdy"] == (0, 0)
    path = f"/api/backups/{copy}/restore"
    assert c.post(path, json={"password": "nie-to-haslo"}).status_code == 403
    db.connection.execute("UPDATE stations SET last_seen=? WHERE id=?", (time.time(), first["id"])); db.connection.commit()
    with db.transaction() as t:
        t.execute("INSERT INTO commands(id,station_id,kind,payload,status,created,expires) VALUES ('x',?,'start_session','{}','queued',?,?)",
                  (first["id"], time.time(), time.time() + 60))
    assert c.post(path, json={"password": "test-password"}).status_code == 409
    db.connection.execute("DELETE FROM commands"); db.connection.commit()
    done = c.post(path, json={"password": "test-password"})
    assert done.status_code == 200, done.text
    assert c.get("/api/trainees").status_code == 401                                              # wszyscy logują się od nowa
    c.post("/api/auth/login", json={"email": "teacher@local", "password": "test-password"})
    assert [t["id"] for t in c.get("/api/trainees").json()] == [old]
    assert {s["name"] for s in c.get("/api/stations").json()} == {"Pierwsze", "Drugie"}
    for secret, code in ((token, 200), (second["token"], 200), (first["token"], 401)):           # wymieniony token nie wraca
        assert c.get("/api/agent/station/data", headers={"Authorization": "Bearer " + secret}).status_code == code
    assert c.post(f"/api/backups/{done.json()['safety']}/restore", json={"password": "test-password"}).status_code == 200
    c.post("/api/auth/login", json={"email": "teacher@local", "password": "test-password"})
    assert len(c.get("/api/trainees").json()) == 2


def test_copy_from_an_older_version_is_migrated_and_a_newer_refused(logged):
    b = logged.app.state.backups
    copy = logged.post("/api/backups").json()["name"]
    raw = sqlite3.connect(b.folder / copy)
    raw.executescript("DROP TABLE shared_laps; DROP TABLE trainee_devices; ALTER TABLE plan_items DROP COLUMN note; PRAGMA user_version=10;")
    raw.close()
    assert logged.get(f"/api/backups/{copy}").status_code == 200
    assert logged.post(f"/api/backups/{copy}/restore", json={"password": "test-password"}).status_code == 200
    assert logged.app.state.db.all("SELECT * FROM shared_laps") == []
    logged.post("/api/auth/login", json={"email": "teacher@local", "password": "test-password"})
    raw = sqlite3.connect(b.folder / copy); raw.execute("PRAGMA user_version=99"); raw.close()
    assert logged.post(f"/api/backups/{copy}/restore", json={"password": "test-password"}).status_code == 409
    (b.folder / copy).write_bytes(b"smieci" * 100)
    assert logged.get(f"/api/backups/{copy}").status_code == 422
    assert logged.get("/api/backups/..%2Fracecoach.sqlite3/download").status_code in (404, 405)


def test_copy_before_a_new_version_opens_the_database(tmp_path, monkeypatch):
    create_app(tmp_path).state.db.close()
    kinds = lambda app: [r["kind"] for r in app.state.backups.listing()]
    app = create_app(tmp_path)
    assert kinds(app) == ["update"]
    app.state.db.close()
    monkeypatch.setattr(module, "server_build", lambda: "nowa")
    app = create_app(tmp_path)
    assert kinds(app) == ["update", "update"]
    app.state.db.close()
    app = create_app(tmp_path)
    assert kinds(app) == ["update", "update"]
    app.state.db.close()


def test_trainee_has_no_access_to_backups(logged):
    logged.post("/api/trainees", json={"name": "Anna", "email": "anna@local", "password": "haslo-kursanta"})
    other = TestClient(logged.app)
    other.post("/api/auth/login", json={"email": "anna@local", "password": "haslo-kursanta"})
    assert other.get("/api/backups").status_code == 403 and other.post("/api/backups").status_code == 403
