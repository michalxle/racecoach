"""Szablony sesji, kolejka stanowiska, zapis szybkiego przejazdu, incydenty, powtórka i wyścig na sygnał."""
import configparser

import pytest

from racecoach import server_manager as sm
from racecoach.demo import seed
from racecoach.extras import RaceTracker
from racecoach.server_manager import ServerManager

TRACK = {"id": "monza", "game_id": "monza", "name": "Monza", "layout": "", "length": 5750,
         "geometry": [[0, 0], [100, 0], [100, 100], [0, 100]],
         "sections": [{"id": "1", "name": "Sekcja 1", "start": 0, "end": 1}], "version": "v1", "source": "ai"}
CATALOG = ["track:monza:", "car:ks_mazda_mx5_cup", "weather:3_clear"]


def stations(logged, count=1):
    seed(logged.app.state.db)
    logged.post("/api/tracks", json=TRACK)
    result = []
    for index in range(count):
        created = logged.post("/api/stations", json={"name": f"Stanowisko {index + 1}"}).json()
        auth = {"Authorization": "Bearer " + created["token"]}
        assert logged.post("/api/agent/heartbeat", headers=auth, json={"version": "1", "game": "idle", "catalog": CATALOG}).status_code == 200
        result.append((created, auth))
    return result


def scenario(logged):
    return logged.post("/api/exercises", json={"title": "Monza", "track_id": "monza", "car": "ks_mazda_mx5_cup"}).json()["id"]


def answer(logged, auth, kind, result):
    command = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == kind)
    response = logged.post(f"/api/agent/commands/{command['id']}/result", headers=auth, json={"status": "succeeded", "result": result})
    assert response.status_code == 200, response.text
    return command


ACTUAL = {"actual": {"track_id": "monza", "layout": "", "car": "ks_mazda_mx5_cup", "simulated": False}}


def test_session_templates_are_saved_listed_replaced_and_deleted(logged):
    (station, _), = stations(logged)
    body = {"name": "Grupa wtorkowa", "mode": "individual", "participants": [{"trainee_id": "anna", "station_id": station["id"]}],
            "options": {"race_laps": 5, "collisions": False}}
    first = logged.post("/api/session-templates", json=body).json()
    again = logged.post("/api/session-templates", json={**body, "options": {"race_laps": 3}}).json()
    assert again == {"id": first["id"], "replaced": True}
    listed = logged.get("/api/session-templates").json()
    assert [(t["name"], t["options"]["race_laps"]) for t in listed] == [("Grupa wtorkowa", 3)]
    assert logged.delete(f"/api/session-templates/{first['id']}").status_code == 200
    assert logged.get("/api/session-templates").json() == []


def test_queue_next_prepares_and_starts_without_second_click(logged):
    (station, auth), = stations(logged)
    exercise = scenario(logged)
    for trainee in ("anna", "piotr"):
        assert logged.post(f"/api/stations/{station['id']}/queue", json={"trainee_id": trainee, "exercise_id": exercise}).status_code == 201
    listed = next(s for s in logged.get("/api/stations").json() if s["id"] == station["id"])
    assert [q["trainee_id"] for q in listed["queue"]] == ["anna", "piotr"]
    run = logged.post(f"/api/stations/{station['id']}/queue/next").json()
    assert run["trainee_name"] == "Anna Kowalska"
    answer(logged, auth, "prepare_session", {"verified": True})
    # Gotowość stanowiska wystarczy: start_session jest już zlecony automatycznie.
    assert any(c["kind"] == "start_session" for c in logged.get("/api/agent/commands", headers=auth).json())
    listed = next(s for s in logged.get("/api/stations").json() if s["id"] == station["id"])
    assert [q["trainee_id"] for q in listed["queue"]] == ["piotr"]


def test_quick_ride_can_be_kept_as_scenario(logged):
    (station, _), = stations(logged)
    run = logged.post("/api/runs/quick", json={"track_id": "monza", "car": "ks_mazda_mx5_cup", "mode": "individual",
                                               "participants": [{"trainee_id": "anna", "station_id": station["id"]}]}).json()
    exercise = logged.app.state.db.one("SELECT exercise_id FROM runs WHERE id=?", (run["id"],))["exercise_id"]
    assert not any(e["id"] == exercise for e in logged.get("/api/exercises").json())
    assert logged.post(f"/api/exercises/{exercise}/keep", json={"title": "Monza po szybkim przejeździe"}).status_code == 200
    kept = next(e for e in logged.get("/api/exercises").json() if e["id"] == exercise)
    assert kept["title"] == "Monza po szybkim przejeździe" and kept["runs"] == 1
    assert logged.post(f"/api/exercises/{exercise}/keep", json={"title": "Jeszcze raz"}).status_code == 409


def test_incidents_are_stored_once_and_shown_in_replay(logged):
    (station, auth), = stations(logged)
    exercise = scenario(logged)
    run = logged.post("/api/runs", json={"exercise_id": exercise, "mode": "individual",
                                         "participants": [{"trainee_id": "anna", "station_id": station["id"]}]}).json()
    attempt = run["attempts"][0]
    samples = [{"seq": i, "t": i * .5, "lap": 0, "progress": i / 20, "x": float(i), "z": 0, "speed": 100, "throttle": 1,
                "brake": 0, "steer": 0, "gear": 3, "rpm": 5000} for i in range(20)]
    assert logged.post(f"/api/agent/attempts/{attempt}/telemetry", headers=auth, json={"chunk_id": "a", "samples": samples}).status_code == 200
    batch = {"incidents": [{"kind": "contact_car", "lap_no": 1, "progress": .3, "x": 6, "z": 0, "speed": 120, "other": "Piotr", "t": 3.0},
                           {"kind": "offtrack", "lap_no": 1, "progress": .5, "x": 10, "z": 0, "speed": 90, "t": 5.0}]}
    for _ in range(2):
        assert logged.post(f"/api/agent/attempts/{attempt}/incidents", headers=auth, json=batch).status_code == 200
    incidents = logged.get(f"/api/attempts/{attempt}/incidents").json()
    assert [(i["kind"], i["other"]) for i in incidents] == [("contact_car", "Piotr"), ("offtrack", "")]
    replay = logged.get(f"/api/runs/{run['id']}/replay", params={"hz": 2}).json()
    track = replay["tracks"][0]
    assert track["name"] == "Anna Kowalska" and track["points"][0][0] == 0 and replay["duration"] == pytest.approx(9.5)
    assert [i["at"] for i in replay["incidents"]] == [3.0, 5.0]


def test_virtual_race_start_signal_counts_only_laps_after_go(logged):
    pair = stations(logged, 2)
    exercise = scenario(logged)
    run = logged.post("/api/runs", json={"exercise_id": exercise, "mode": "multiplayer", "race_laps": 2, "grid_start": True,
                                         "participants": [{"trainee_id": t, "station_id": s["id"]} for t, (s, _) in zip(("anna", "piotr"), pair)]})
    assert run.status_code == 201, run.text
    run_id = run.json()["id"]
    assert logged.post(f"/api/runs/{run_id}/race/start").status_code == 409  # jeszcze nikt nie jedzie
    for _, auth in pair:
        answer(logged, auth, "prepare_session", {"verified": True})
    logged.post(f"/api/runs/{run_id}/start")
    for _, auth in pair:
        answer(logged, auth, "start_session", ACTUAL)
    started = logged.post(f"/api/runs/{run_id}/race/start").json()
    assert started["countdown"] == 5
    for _, auth in pair:
        command = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == "race_start")
        assert command["payload"]["go_at"] == started["go_at"]
    attempts = {a["station_id"]: a["id"] for a in logged.app.state.db.all("SELECT id,station_id FROM attempts WHERE run_id=?", (run_id,))}
    (first, first_auth), (second, second_auth) = pair
    laps = [{"lap_no": 1, "lap": 0, "time_ms": 95000, "valid": True, "race_lap": False},
            {"lap_no": 2, "lap": 1, "time_ms": 90000, "valid": True, "race_lap": True},
            {"lap_no": 3, "lap": 2, "time_ms": 91000, "valid": True, "race_lap": True}]
    for lap in laps:
        logged.post(f"/api/agent/attempts/{attempts[first['id']]}/laps", headers=first_auth, json=lap)
    standing = logged.get(f"/api/runs/{run_id}/classification").json()
    leader = next(r for r in standing if r["attempt_id"] == attempts[first["id"]])
    assert leader["laps"] == 2 and leader["total_ms"] == 181000 and leader["finished"]
    beat = lambda lap, progress: {"version": "1", "game": "live", "catalog": [], "telemetry": {
        "seq": 1, "t": 1, "lap": lap, "progress": progress, "x": 0, "z": 0, "speed": 1, "throttle": 0, "brake": 0, "steer": 0, "gear": 1, "rpm": 1}}
    logged.post("/api/agent/heartbeat", headers=second_auth, json=beat(1, .5))
    listed = next(r for r in logged.get("/api/runs").json() if r["id"] == run_id)
    assert listed["race_started"] is True and [r["position"] for r in listed["standings"]] == [1, 2]


def test_race_tracker_gap_is_time_since_leader_passed_same_point():
    tracker = RaceTracker()
    # Lider: przed linią w chwili sygnału, przejazd przez linię w t=2.
    for t, p in ((0, .5), (1, .95), (2, .02), (3, .1), (4, .2)):
        tracker.record("leader", 3, p, now=t)
    # Drugi przejeżdża linię w t=4 i w t=6 jest tam, gdzie lider był w t=3.
    for t, p in ((3, .97), (4, .03), (6, .1)):
        tracker.record("second", 9, p, now=t)
    rows = tracker.standings([{"attempt_id": "leader", "name": "A"}, {"attempt_id": "second", "name": "B"}])
    assert [r["name"] for r in rows] == ["A", "B"] and rows[1]["gap_s"] == 3.0


def test_server_race_waits_in_warm_up_until_signal(tmp_path, monkeypatch):
    folder = tmp_path / "server"
    (folder / "cfg").mkdir(parents=True)
    (folder / "AssettoServer.exe").write_bytes(b"")
    (folder / "cfg/server_cfg.ini").write_text("[SERVER]\nHTTP_PORT=8081\n")
    monkeypatch.setenv("RACECOACH_SERVER_DIR", str(folder))
    monkeypatch.setenv("RACECOACH_SERVER_EXECUTABLE", str(folder / "AssettoServer.exe"))
    monkeypatch.setenv("RACECOACH_SERVER_HOST", "192.168.1.2")

    class Process:
        def __init__(self, *a, **k): self.stopped = False
        def poll(self): return 0 if self.stopped else None
        def terminate(self): self.stopped = True
        def wait(self, timeout): return 0
    monkeypatch.setattr(sm.subprocess, "Popen", Process)
    monkeypatch.setattr(ServerManager, "_schedule_rain", lambda self, *a, **k: None)
    manager = ServerManager(tmp_path / "data")
    race = {"track_id": "monza", "layout": "", "car": "abarth500", "duration": 15, "race_laps": 5, "grid_start": True,
            "conditions": {"time": "13:30", "weather": "3_clear", "air_temp": 18, "road_temp": 20, "rain": 0, "grip": 1}}
    manager.start("run", race, [object(), object()])
    cfg = configparser.ConfigParser()
    cfg.read(folder / "cfg/server_cfg.ini")
    assert cfg["PRACTICE"]["NAME"] == "Rozgrzewka" and cfg["RACE"]["LAPS"] == "5"

    # AssettoServer nie ma w RCON zmiany sesji – sygnał idzie portem wtyczek zgodnym z acServer.
    assert "EnableLegacyPluginInterface: true" in (folder / "cfg/extra_cfg.yml").read_text(encoding="utf-8")
    assert cfg["SERVER"]["UDP_PLUGIN_ADDRESS"] == f"127.0.0.1:{manager.plugin.port}"
    sent = []
    monkeypatch.setattr(manager.plugin, "next_session", lambda target=1: sent.append("next") or "OK")
    manager.race_start("run")
    assert sent == ["next"]
    manager.stop("run")


def test_car_contact_names_nearest_rival(logged):
    pair = stations(logged, 2)
    exercise = scenario(logged)
    response = logged.post("/api/runs", json={"exercise_id": exercise, "mode": "multiplayer", "race_laps": 3,
                                              "participants": [{"trainee_id": t, "station_id": s["id"]} for t, (s, _) in zip(("anna", "piotr"), pair)]})
    assert response.status_code == 201, response.text
    run = response.json()
    for _, auth in pair:
        answer(logged, auth, "prepare_session", {"verified": True})
    logged.post(f"/api/runs/{run['id']}/start")
    for _, auth in pair:
        answer(logged, auth, "start_session", ACTUAL)
    (first, first_auth), (_, second_auth) = pair
    logged.post("/api/agent/heartbeat", headers=second_auth, json={"version": "1", "game": "live", "catalog": [], "telemetry": {
        "seq": 1, "t": 1, "lap": 0, "progress": .3, "x": 52, "z": 3, "speed": 1, "throttle": 0, "brake": 0, "steer": 0, "gear": 1, "rpm": 1}})
    attempt = logged.app.state.db.one("SELECT id FROM attempts WHERE run_id=? AND station_id=?", (run["id"], first["id"]))["id"]
    batch = {"incidents": [{"kind": "contact_car", "lap_no": 1, "progress": .3, "x": 50, "z": 0, "speed": 120, "t": 4.0}]}
    assert logged.post(f"/api/agent/attempts/{attempt}/incidents", headers=first_auth, json=batch).status_code == 200
    assert logged.get(f"/api/attempts/{attempt}/incidents").json()[0]["other"] == "Piotr Nowak"
