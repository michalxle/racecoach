"""Odtwarzanie przejazdu w grze, ustawienia auta w boksie i prawdziwy zjazd do alei serwisowej."""
import struct

import pytest
from test_extras import ACTUAL, CATALOG, answer, scenario, stations

from racecoach_agent.pitlane import entry_distance, pit_guide

PIT_ITEMS = [{"name": "PRESSURE_LF", "label": "Pressure LF", "min": 15, "max": 40, "step": 1, "value": 28},
             {"name": "FUEL", "label": "Fuel", "min": 0, "max": 35, "step": 1, "value": 30}]


def beat(client, auth, **extra):
    body = {"version": "1", "game": "idle", "catalog": CATALOG, "capabilities": ["replay.csp", "car.live"], **extra}
    response = client.post("/api/agent/heartbeat", headers=auth, json=body)
    assert response.status_code == 200, response.text


def sample(i, lap=0):
    return {"seq": i + lap * 1000, "t": i * .01 + lap * 10, "lap": lap, "progress": min(1, i / 1000), "x": i, "y": 1, "z": 2, "speed": 100,
            "throttle": 1, "brake": 0, "steer": .1, "gear": 3, "rpm": 5000, "h": 1.5, "p": 0, "r": .01}


def finished_attempt(client, source, auth, trainee="anna"):
    run = client.post("/api/runs", json={"exercise_id": scenario(client), "mode": "individual",
                                         "participants": [{"trainee_id": trainee, "station_id": source["id"]}]}).json()
    answer(client, auth, "prepare_session", {"verified": True})
    client.post(f"/api/runs/{run['id']}/start")
    answer(client, auth, "start_session", ACTUAL)
    attempt = run["attempts"][0]
    for lap in (0, 1):
        sent = client.post(f"/api/agent/attempts/{attempt}/telemetry", headers=auth,
                           json={"chunk_id": f"c{lap}", "samples": [sample(i, lap) for i in range(1000)]})
        assert sent.status_code == 200, sent.text
    return run["id"], attempt


def test_recorded_drive_is_sent_to_the_station_as_game_replay(logged):
    (source, auth), = stations(logged)
    beat(logged, auth)
    run, attempt = finished_attempt(logged, source, auth)
    start = lambda **k: logged.post(f"/api/attempts/{attempt}/replay", json={"station_id": source["id"], **k})
    assert start().status_code == 409   # jazda jeszcze trwa
    logged.post(f"/api/agent/attempts/{attempt}/finish", headers=auth, json={"status": "completed"})
    beat(logged, auth, capabilities=[])
    assert "Custom Shaders Patch" in start().json()["detail"]
    beat(logged, auth)
    response = start(lap=1)
    assert response.status_code == 202, response.text
    assert start().status_code == 409   # drugi klik nie uruchamia gry dwa razy
    command = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == "replay_start")
    assert command["payload"]["driver"] == "Anna Kowalska" and "connection" not in command["payload"]["scenario"]
    data = logged.get(f"/api/agent/replays/{command['id']}", headers=auth).json()
    assert set(data["lap"]) == {1} and data["t"][0] == 0 and data["t"][-1] == pytest.approx(9.96, abs=.05)
    assert len(data["t"]) == 250 and all(len(v) == 250 for v in data.values()) and data["h"][0] == 1.5
    logged.post(f"/api/agent/commands/{command['id']}/result", headers=auth, json={"status": "running", "result": {}})
    logged.post(f"/api/agent/commands/{command['id']}/result", headers=auth, json={"status": "failed", "result": {"error": "brak toru"}})
    assert logged.get(f"/api/replay/commands/{command['id']}").json() == {"status": "failed", "error": "brak toru"}
    assert logged.get(f"/api/agent/replays/{command['id']}", headers=auth).status_code == 404
    beat(logged, auth, game="live", replay={"attempt_id": attempt, "title": "Monza", "driver": "Anna"})
    listed = next(s for s in logged.get("/api/replay/stations").json() if s["id"] == source["id"])
    assert listed["blocked"] == "odtwarza przejazd" and listed["can_stop"] and listed["attempt_id"] == attempt
    assert logged.post(f"/api/stations/{source['id']}/replay/stop").status_code == 202


def test_trainee_replays_only_own_drives(logged):
    (source, auth), = stations(logged)
    beat(logged, auth)
    _, attempt = finished_attempt(logged, source, auth, "piotr")
    logged.post(f"/api/agent/attempts/{attempt}/finish", headers=auth, json={"status": "completed"})
    made = logged.post("/api/trainees", json={"name": "Celina Nowa", "email": "celina@local", "password": "dlugie-haslo-1", "notes": ""})
    assert made.status_code == 201
    logged.post("/api/auth/logout")
    assert logged.post("/api/auth/login", json={"email": "celina@local", "password": "dlugie-haslo-1"}).status_code == 200
    assert logged.post(f"/api/attempts/{attempt}/replay", json={"station_id": source["id"]}).status_code == 403
    beat(logged, auth, game="live", replay={"attempt_id": attempt, "title": "", "driver": ""})
    listed = next(s for s in logged.get("/api/replay/stations").json() if s["id"] == source["id"])
    assert not listed["can_stop"] and listed["attempt_id"] is None
    assert logged.post(f"/api/stations/{source['id']}/replay/stop").status_code == 409


def test_pit_call_accepts_only_settings_this_car_offers(logged):
    (source, auth), = stations(logged)
    _, attempt = finished_attempt(logged, source, auth)
    call = lambda **k: logged.post(f"/api/attempts/{attempt}/pit", json=k)
    live = {"assists": {"available": True}, "pit": {"status": "none"}, "compounds": []}
    beat(logged, auth, game="live", car_live={**live, "setup": []})
    assert call(setup={"PRESSURE_LF": 30}).status_code == 409   # gra nie podała listy
    beat(logged, auth, game="live", car_live={**live, "setup": PIT_ITEMS})
    assert call(setup={"PRESSURE_LF": 99}).status_code == 422 and call(setup={"WING_1": 3}).status_code == 422
    assert call(setup={"PRESSURE_LF": 30}, fuel=12).status_code == 202
    command = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == "pit_call")
    assert command["payload"]["setup"] == {"PRESSURE_LF": 30} and command["payload"]["fuel"] == 12


def write_ai(path, points, borders=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    data, distance = struct.pack("<4i", 7, len(points), 0, 0), 0.0
    for i, (x, z) in enumerate(points):
        distance = i * 5.0
        data += struct.pack("<4fi", x, 0, z, distance, i)
    data += struct.pack("<i", len(points))
    for _ in points:
        data += struct.pack("<18f", *([0] * 5), *(borders or (6, 6)), *([0] * 11))
    path.write_bytes(data)


def test_pit_entry_is_where_the_lane_leaves_the_track(tmp_path):
    ai = tmp_path / "content/tracks/test/ai"
    write_ai(ai / "fast_lane.ai", [(0, i * 5) for i in range(400)])
    # Aleja zaczyna się na torze (z=500), od z=800 odchodzi w bok, od z=1400 wraca.
    offset = lambda z: 0 if z < 800 or z > 1420 else min(20, (z - 800) / 5, (1420 - z) / 5)
    write_ai(ai / "pit_lane.ai", [(offset(z), z) for z in range(500, 1600, 5)])
    guide = pit_guide(tmp_path, "test")
    entry = guide["entry_progress"] * guide["length_m"]
    assert 830 <= entry <= 840                     # 6 m od linii toru = krawędź jezdni, nie początek pliku (500)
    assert guide["map"]["z"][0] == pytest.approx(entry, abs=5) and 1380 <= guide["map"]["z"][-1] <= 1395
    assert guide["z"][0] == 500 and guide["z"][guide["entry_index"] - 1] == pytest.approx(entry, abs=5)   # dojazd dla strzałek
    assert entry_distance(guide, 700 / guide["length_m"]) == pytest.approx(entry - 700, abs=2)


def test_track_without_separate_pit_lane_has_no_guide(tmp_path):
    ai = tmp_path / "content/tracks/drag/ai"
    line = [(0, i * 5) for i in range(200)]
    write_ai(ai / "fast_lane.ai", line)
    write_ai(ai / "pit_lane.ai", line)
    assert pit_guide(tmp_path, "drag") is None
    write_ai(ai / "pit_lane.ai", [(900, z) for _, z in line])   # plik skopiowany z innego toru
    assert pit_guide(tmp_path, "drag") is None


def test_lists_carry_track_outline_only_for_active_sessions(logged):
    """Obrys toru (ok. 70 KB) w każdym wierszu listy zajmował centralę na kilkanaście sekund po kilkudziesięciu sesjach."""
    (source, auth), = stations(logged)
    beat(logged, auth)
    _, attempt = finished_attempt(logged, source, auth)
    track = lambda path: logged.get(path).json()[0]["scenario"]["track"]
    assert track("/api/runs")["geometry"]          # mapa trwającej sesji
    logged.post(f"/api/agent/attempts/{attempt}/finish", headers=auth, json={"status": "completed"})
    for path in ("/api/runs", "/api/attempts"):
        assert "geometry" not in track(path) and track(path)["name"] == "Monza"
    commands = logged.get("/api/commands").json()
    assert all("geometry" not in c["payload"].get("scenario", {}).get("track", {}) for c in commands)
    assert logged.get(f"/api/attempts/{attempt}/analysis").json()["track"]["geometry"]
