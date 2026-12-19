"""Sesja grupowa na prawdziwym acServer: błędy znalezione w próbie z dwoma stanowiskami."""
import configparser
import json
import socket
import subprocess
import sys
import threading

import pytest
from test_extras import ACTUAL, answer, scenario, stations

from racecoach import server_manager as sm
from racecoach_agent.storage import AgentStore

RACE = {"track_id": "monza", "layout": "", "car": "abarth500", "duration": 15, "race_laps": 5,
        "conditions": {"time": "13:30", "weather": "3_clear", "air_temp": 18, "road_temp": 20, "rain": 0, "grip": 1}}


def free_port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server(tmp_path, monkeypatch):
    """Folder acServer, w którym „serwerem” jest śpiący proces Pythona."""
    folder = tmp_path / "server"
    (folder / "cfg").mkdir(parents=True)
    (folder / "cfg/server_cfg.ini").write_text(f"[SERVER]\nHTTP_PORT={free_port()}\n")
    binary = getattr(sys, "_base_executable", sys.executable)
    monkeypatch.setenv("RACECOACH_SERVER_DIR", str(folder))
    monkeypatch.setenv("RACECOACH_SERVER_EXECUTABLE", binary)
    monkeypatch.setenv("RACECOACH_SERVER_HOST", "127.0.0.1")
    monkeypatch.setenv("RACECOACH_SERVER_PORT", str(free_port()))
    started, real = [], subprocess.Popen

    def popen(args, **kwargs):
        started.append(real([args[0], "-c", "import time; time.sleep(60)"], **kwargs))
        return started[-1]
    monkeypatch.setattr(sm.subprocess, "Popen", popen)
    yield folder
    for process in started:
        process.kill()
        process.wait()


def config_of(folder):
    cfg = configparser.ConfigParser()
    cfg.read(folder / "cfg/server_cfg.ini")
    return cfg


@pytest.mark.parametrize("event", [True, False])
def test_race_has_open_warm_up_and_starts_on_signal(server, tmp_path, event):
    manager = sm.ServerManager(tmp_path / "data")
    manager.start("run", RACE, [object(), object()])
    try:
        cfg = config_of(server)
        # acServer nie wpuszcza kierowców do serwera z samą sesją wyścigu i IS_OPEN=2.
        assert cfg["PRACTICE"]["IS_OPEN"] == "1" and cfg["RACE"]["IS_OPEN"] == "1" and cfg["RACE"]["LAPS"] == "5"
        host, port = cfg["SERVER"]["UDP_PLUGIN_ADDRESS"].split(":")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as fake:
            fake.bind(("127.0.0.1", int(cfg["SERVER"]["UDP_PLUGIN_LOCAL_PORT"])))
            fake.settimeout(5)
            fake.sendto(bytes([50, 4, 0, 0, 2]), (host, int(port)))   # stare zdarzenie rozgrzewki nie jest potwierdzeniem

            def reply():
                data, address = fake.recvfrom(64)
                assert data == bytes([207])
                if event:
                    fake.sendto(bytes([50, 4, 1, 1, 2]), address)
                    return
                fake.sendto(bytes([60]) + "ERROR".encode("utf-32-le"), address)   # AssettoServer 0.0.54
                assert fake.recvfrom(64)[0] == bytes([204, 255, 255])
                fake.sendto(bytes([59, 4, 1, 1, 2]), address)
            thread = threading.Thread(target=reply)
            thread.start()
            manager.race_start("run")
            thread.join()
    finally:
        manager.stop("run")
    assert "PRACTICE" not in config_of(server)


def test_race_signal_without_confirmation_is_an_error(server, tmp_path):
    manager = sm.ServerManager(tmp_path / "data")
    manager.start("run", RACE, [object()])
    try:
        with pytest.raises(RuntimeError, match="nie potwierdził"):
            manager.plugin.next_session(timeout=.2)
    finally:
        manager.stop("run")


def test_silent_assettoserver_reply_means_rain_was_set(tmp_path):
    class Rcon:
        def __init__(self, *replies):
            self.replies, self.sent = list(replies), []

        def command(self, text):
            self.sent.append(text)
            return self.replies.pop(0)
    manager, rain = sm.ServerManager(tmp_path), {"rain": .3, "wetness": 1, "water": 0}
    silent = Rcon("")
    manager._send_rain(silent, rain)
    assert silent.sent == ["setrain 0.300 1.000 0.000"]   # bez drugiej próby z przecinkami
    comma = Rcon("Failed to parse 'intensity'", "")
    manager._send_rain(comma, rain)
    assert comma.sent[1] == "setrain 0,300 1,000 0,000"
    with pytest.raises(sm.RconError, match="Unknown command"):
        manager._send_rain(Rcon("Unknown command", "Unknown command"), rain)


def test_busy_port_is_reported_before_config_changes(server, tmp_path, monkeypatch):
    before = (server / "cfg/server_cfg.ini").read_text()
    with socket.socket() as other:
        other.bind(("0.0.0.0", 0))   # bez listen(): nasłuch na wszystkich interfejsach wywołuje pytanie Zapory Windows
        monkeypatch.setenv("RACECOACH_SERVER_PORT", str(other.getsockname()[1]))
        with pytest.raises(RuntimeError, match="jest zajęty"):
            sm.ServerManager(tmp_path / "data").start("run", RACE, [object()])
    assert (server / "cfg/server_cfg.ini").read_text() == before


@pytest.mark.skipif(sys.platform != "win32", reason="Przejęcie procesu działa na Windows")
def test_restarted_central_takes_over_or_closes_its_server(server, tmp_path):
    before = (server / "cfg/server_cfg.ini").read_text()
    crashed = sm.ServerManager(tmp_path / "data")
    crashed.start("run", RACE, [object()])
    process = crashed.process
    crashed.plugin.close()   # awaria centrali: proces serwera i zmienione pliki zostają
    restarted = sm.ServerManager(tmp_path / "data")
    restarted.recover(lambda run_id: run_id == "run")
    assert restarted.status("run")["alive"] and restarted.plugin.port == crashed.plugin.port
    restarted.plugin.close()
    again = sm.ServerManager(tmp_path / "data")
    again.recover(lambda run_id: False)   # sesja już zakończona
    assert process.wait(5) is not None and (server / "cfg/server_cfg.ini").read_text() == before
    assert not again.state_file.exists() and again.status("run") is None


def test_recovery_never_touches_a_foreign_process(server, tmp_path):
    manager = sm.ServerManager(tmp_path / "data")
    manager.start("run", RACE, [object()])
    saved = json.loads(manager.state_file.read_text(encoding="utf-8"))
    manager.state_file.write_text(json.dumps({**saved, "binary": "C:\\inny\\program.exe"}), encoding="utf-8")
    manager.plugin.close()
    other = sm.ServerManager(tmp_path / "data")
    other.recover(lambda run_id: False)
    assert manager.process.poll() is None


@pytest.mark.parametrize("failed_first", [True, False])
def test_one_failed_start_leaves_the_other_driver_under_control(logged, failed_first):
    pair = stations(logged, 2)
    run = logged.post("/api/runs", json={"exercise_id": scenario(logged), "mode": "multiplayer", "race_laps": 3,
                                         "participants": [{"trainee_id": t, "station_id": s["id"]} for t, (s, _) in zip(("anna", "piotr"), pair)]}).json()
    (_, good), (_, bad) = pair
    for auth in (good, bad):
        answer(logged, auth, "prepare_session", {"verified": True})
    logged.post(f"/api/runs/{run['id']}/start")

    def fail():
        command = next(c for c in logged.get("/api/agent/commands", headers=bad).json() if c["kind"] == "start_session")
        for status, result in (("running", {}), ("failed", {"error": "gra się zamknęła"})):
            assert logged.post(f"/api/agent/commands/{command['id']}/result", headers=bad, json={"status": status, "result": result}).status_code == 200
    steps = [fail, lambda: answer(logged, good, "start_session", ACTUAL)]
    for step in steps if failed_first else reversed(steps):
        step()
    listed = next(r for r in logged.get("/api/runs").json() if r["id"] == run["id"])
    assert listed["status"] == "running" and sorted(p["status"] for p in listed["participants"]) == ["failed", "running"]
    assert listed["issues"][0]["error"] == "gra się zamknęła"


def test_finish_order_follows_time_not_distance_after_the_line(logged):
    pair = stations(logged, 2)
    run = logged.post("/api/runs", json={"exercise_id": scenario(logged), "mode": "multiplayer", "race_laps": 1,
                                         "participants": [{"trainee_id": t, "station_id": s["id"]} for t, (s, _) in zip(("anna", "piotr"), pair)]}).json()
    for _, auth in pair:
        answer(logged, auth, "prepare_session", {"verified": True})
    logged.post(f"/api/runs/{run['id']}/start")
    for _, auth in pair:
        answer(logged, auth, "start_session", ACTUAL)
    attempts = {a["station_id"]: a["id"] for a in logged.app.state.db.all("SELECT id,station_id FROM attempts WHERE run_id=?", (run["id"],))}
    (first, first_auth), (second, second_auth) = pair
    for station, auth, time_ms in ((first, first_auth, 107850), (second, second_auth, 102694)):
        logged.post(f"/api/agent/attempts/{attempts[station['id']]}/laps", headers=auth,
                    json={"lap_no": 1, "lap": 0, "time_ms": time_ms, "valid": True})
    tracker = logged.app.state.race_tracker   # wolniejszy przejechał za metą dalej
    for t, p in ((1, .99), (2, .01), (3, .15)):
        tracker.record(attempts[first["id"]], 1, p)
    listed = next(r for r in logged.get("/api/runs").json() if r["id"] == run["id"])["standings"]
    assert [(r["attempt_id"], r["gap_s"]) for r in listed] == [(attempts[second["id"]], None), (attempts[first["id"]], 5.2)]


def test_buffer_size_follows_the_queue(tmp_path):
    store = AgentStore(tmp_path / "a.sqlite3")
    total = lambda: store.c.execute("SELECT COALESCE(SUM(LENGTH(body)),0) FROM outbox").fetchone()[0]
    for i in range(5):
        store.queue("/telemetry", {"i": i, "text": "zażółć" * i})
    store.result("c1", "succeeded", {"ok": True})
    store.delivered(store.pending()["id"])
    store.park(store.pending()["id"], 409, "konflikt")
    store.delivered(999)
    assert store.size() == total() > 0
    store.close()
    assert AgentStore(tmp_path / "a.sqlite3").size() > 0


def test_configuration_left_by_a_crashed_agent_is_restored_before_the_next_session(tmp_path, monkeypatch):
    import racecoach_agent.launcher as launcher_module
    game, docs, data = tmp_path / "game", tmp_path / "docs", tmp_path / "data"
    for folder in ("content/cars/abarth500", "content/tracks/monza/data", "content/weather/3_clear"):
        (game / folder).mkdir(parents=True)
    (game / "acs.exe").write_bytes(b"")
    (docs / "cfg").mkdir(parents=True)
    data.mkdir()
    (docs / "cfg/race.ini").write_text("zmienione", encoding="utf-8")
    (data / "race.ini.backup").write_text("oryginał", encoding="utf-8")
    monkeypatch.setattr(launcher_module, "game_running", lambda: False)
    monkeypatch.setattr(launcher_module.os, "name", "nt")
    result = launcher_module.Launcher(game, docs, data).prepare({**RACE, "mode": "individual"})
    assert result["verified"] and (docs / "cfg/race.ini").read_text(encoding="utf-8") == "oryginał"
    assert not (data / "race.ini.backup").exists()
