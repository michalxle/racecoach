"""Ekran stanowiska: widoczność przejazdów, wspólna analiza i układ nakładek ze stanowiska; przekazywanie u agenta."""
import json
import sys
from pathlib import Path

import httpx

from racecoach.demo import seed

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from racecoach_agent.overlay.server import OverlayServer, central_path

STATION = {"Authorization": "Bearer internal-demo-demo-01"}


def test_station_sees_own_and_reference_attempts_only(logged):
    seed(logged.app.state.db)
    data = logged.get("/api/agent/station/data", headers=STATION).json()
    ids = {a["id"] for a in data["attempts"]}
    assert data["station"]["name"] == "Stanowisko 01" and "seed-attempt-1" in ids
    other = logged.app.state.db
    with other.transaction() as c:
        c.execute("UPDATE attempts SET station_id='demo-02' WHERE id='seed-attempt-2'")
    assert logged.get("/api/agent/station/attempts/seed-attempt-2/laps", headers=STATION).status_code == 403
    analysis = logged.get("/api/agent/station/attempts/seed-attempt-1/analysis",
                          params={"reference_id": "seed-attempt-0"}, headers=STATION)
    assert analysis.status_code == 200 and analysis.json()["reference_id"] == "seed-attempt-0"
    assert logged.get("/api/agent/station/attempts/seed-attempt-1/coach", headers=STATION).status_code == 200
    assert logged.get("/api/agent/station/data").status_code == 401  # bez tokenu stanowiska


def test_shared_review_flows_both_ways_and_unlocks_shown_attempt(logged):
    seed(logged.app.state.db)
    db = logged.app.state.db
    with db.transaction() as c:
        c.execute("UPDATE attempts SET station_id='demo-02' WHERE id='seed-attempt-2'")
    assert logged.get("/api/agent/station/attempts/seed-attempt-2/laps", headers=STATION).status_code == 403
    started = logged.post("/api/stations/demo-01/review", json={"active": True, "attempt_id": "seed-attempt-2", "lap": 1}).json()
    assert started["active"] and started["by"] == "instructor"
    seen = logged.get("/api/agent/station/review", headers=STATION).json()
    assert seen["attempt_id"] == "seed-attempt-2" and seen["v"] == started["v"]
    assert logged.get("/api/agent/station/attempts/seed-attempt-2/laps", headers=STATION).status_code == 200
    # Kursant przesuwa kursor; nie może sam zakończyć wspólnej analizy.
    moved = logged.post("/api/agent/station/review", headers=STATION, json={"progress": .42, "active": False}).json()
    assert moved["progress"] == .42 and moved["active"] is True and moved["by"] == "station"
    assert logged.get("/api/stations/demo-01/review").json()["v"] == moved["v"]
    logged.post("/api/stations/demo-01/review", json={"active": False})
    assert logged.get("/api/agent/station/attempts/seed-attempt-2/laps", headers=STATION).status_code == 403


def test_station_saves_its_own_overlay_layout(logged):
    seed(logged.app.state.db)
    layout = logged.post("/api/agent/station/overlay", headers=STATION, json={"pos": {"w-delta": {"x": .4, "y": .1}}, "off": {"w-map": True}}).json()
    assert logged.get("/api/stations/demo-01/overlay").json()["off"] == {"w-map": True} and layout["id"]


def test_agent_forwards_only_allowed_paths_and_needs_header():
    assert central_path("GET", "/api/attempts/" + "a" * 32 + "/analysis") == "/api/agent/station/attempts/" + "a" * 32 + "/analysis"
    assert central_path("GET", "/stanowisko") == "/station.html"
    assert central_path("GET", "/assets/main-13Re8XEW.js") == "/assets/main-13Re8XEW.js"
    for blocked in ("/api/runs", "/api/stations", "/api/attempts/../stations", "/api/agent/heartbeat", "/assets/../x.js"):
        assert central_path("GET", blocked) is None
    assert central_path("POST", "/api/review") == "/api/agent/station/review"
    assert central_path("POST", "/api/attempts/" + "a" * 32 + "/laps") is None

    calls = []
    def proxy(method, path, query, body):
        calls.append((method, path, query, body))
        return 200, b'{"ok": true}', "application/json"
    server = OverlayServer(lambda: {}, lambda: None, lambda: None, port=31917, proxy=proxy)
    assert server.start()
    try:
        base = "http://127.0.0.1:31917"
        assert httpx.get(base + "/api/attempts/" + "b" * 32 + "/laps").status_code == 200
        assert httpx.post(base + "/api/review", json={"progress": .5}).status_code == 403  # bez nagłówka
        assert httpx.post(base + "/api/review", json={"progress": .5}, headers={"X-RaceCoach": "1", "Origin": "http://evil.example"}).status_code == 403
        assert httpx.post(base + "/api/review", json={"progress": .5}, headers={"X-RaceCoach": "1"}).status_code == 200
        assert httpx.get(base + "/api/runs").status_code == 404
    finally:
        server.stop()
    assert [c[:2] for c in calls] == [("GET", "/api/agent/station/attempts/" + "b" * 32 + "/laps"), ("POST", "/api/agent/station/review")]
    assert json.loads(calls[1][3]) == {"progress": .5}


def test_repeat_and_issues(logged):
    from tests.test_extras import answer, scenario, stations
    (station, auth), = stations(logged)
    exercise = scenario(logged)
    run = logged.post("/api/runs", json={"exercise_id": exercise, "mode": "individual", "auto_start": True,
                                         "participants": [{"trainee_id": "anna", "station_id": station["id"]}]}).json()
    command = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == "prepare_session")
    logged.post(f"/api/agent/commands/{command['id']}/result", headers=auth, json={"status": "failed", "result": {"error": "Brak toru monza"}})
    listed = next(r for r in logged.get("/api/runs").json() if r["id"] == run["id"])
    assert listed["status"] == "attention" and listed["issues"] == [
        {"station": "Stanowisko 1", "step": "przygotowanie", "status": "failed", "error": "Brak toru monza"}]
    assert logged.post(f"/api/runs/{run['id']}/repeat", json={}).status_code == 409  # sesja jeszcze nie zakończona
    logged.post(f"/api/runs/{run['id']}/stop")
    db = logged.app.state.db
    with db.transaction() as c:
        c.execute("UPDATE attempts SET status='interrupted' WHERE run_id=?", (run["id"],))
        c.execute("UPDATE runs SET status='interrupted' WHERE id=?", (run["id"],))
    again = logged.post(f"/api/runs/{run['id']}/repeat", json={"auto_start": True})
    assert again.status_code == 201, again.text
    scenario_ = json.loads(db.one("SELECT scenario FROM runs WHERE id=?", (again.json()["id"],))["scenario"])
    assert scenario_["auto_start"] is True and scenario_["exercise_id"] == exercise
    answer(logged, auth, "prepare_session", {"verified": True})
    assert any(c["kind"] == "start_session" for c in logged.get("/api/agent/commands", headers=auth).json())
