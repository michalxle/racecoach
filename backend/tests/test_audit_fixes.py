"""Poprawki po audycie z 19.12.2026: zasady zaliczania, pit stop w wyścigu, warunki, wersje stanowisk, odtwarzanie."""
import hashlib
import io
import json
import shutil
import struct
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_extras import ACTUAL, CATALOG, answer, scenario, stations
from test_live_car import close_agent, command, make_agent, make_service_agent, pending_routes
from test_replays import PIT_ITEMS, beat, finished_attempt, sample

from racecoach_agent import live_car as lc
from racecoach_agent import updater, voice
from racecoach_agent.coach.laps import LapTracker, lap_verdict
from racecoach_agent.coach.session import LiveSession
from racecoach_agent.coach.snapshot import AcSnapshot
from racecoach_agent.content import has_racing_line
from racecoach_agent.launcher import conditions_check
from racecoach_agent.track_export import export_track


def snap(ms, spline, laps=0, last=0, *, pit=False, out=0, segment=0):
    return AcSnapshot(status=2, completed_laps=laps, current_ms=ms, last_ms=last, best_ms=0, in_pit=pit, in_pit_lane=pit,
                      speed_kmh=100, gear=4, gas=1, brake=0, tyres_out=out, spline=spline, x=spline * 1000, z=0, segment=segment)


def drive(session, lap, time_ms, laps_done, last=0, *, segment=0, out=0, start=0.0):
    for i in range(101):
        p = start + (1 - start) * i / 100
        session.process(snap(int(time_ms * i / 100), min(.999, p), laps_done, last, segment=segment, out=out if i == 50 else 0))


# ---------------------------------------------------------------- B1: tor bez linii jazdy
def test_track_with_empty_racing_line_is_not_offered_and_explains_itself(tmp_path):
    ai = tmp_path / "content/tracks/drift/ai"
    ai.mkdir(parents=True)
    (ai / "fast_lane.ai").write_bytes(b"\0" * 12)
    assert not has_racing_line(ai / "fast_lane.ai")
    with pytest.raises(ValueError, match="nie ma zapisanej linii jazdy"):
        export_track(tmp_path, "drift")
    (ai / "fast_lane.ai").write_bytes(struct.pack("<4i", 7, 100, 0, 0) + b"\0" * 40)      # ucięty plik
    assert not has_racing_line(ai / "fast_lane.ai")


# ---------------------------------------------------------------- B2/B3: warunki naprawdę w grze
def test_road_temperature_limit_and_condition_reading(logged):
    (source, auth), = stations(logged)
    body = {"title": "Upał", "track_id": "monza", "car": "ks_mazda_mx5_cup", "conditions": {"road_temp": 45}}
    assert logged.post("/api/exercises", json=body).status_code == 422
    made = logged.post("/api/exercises", json={**body, "conditions": {"road_temp": 36}}).json()["id"]
    db = logged.app.state.db
    with db.transaction() as c:     # scenariusz sprzed ograniczenia
        c.execute("UPDATE exercises SET conditions=? WHERE id=?", (json.dumps({"weather": "3_clear", "air_temp": 22, "road_temp": 60, "grip": 1,
                                                                              "rain": 0, "time": "13:00"}), made))
    assert logged.put(f"/api/exercises/{made}", json={**body, "title": "Upał 2", "conditions": {"road_temp": 36}}).status_code == 200
    physics, graphics = SimpleNamespace(air_temp=34.0, road_temp=36.0), SimpleNamespace(grip=.96)
    assert conditions_check({"air_temp": 34, "road_temp": 45, "grip": .96}, physics, graphics)["issues"] == [
        "temperatura toru: w grze 36°C, w scenariuszu 45°C"]


def test_requested_rain_is_not_reported_as_current(logged):
    (source, auth), = stations(logged)
    rainy = logged.post("/api/exercises", json={"title": "Deszcz", "track_id": "monza", "car": "ks_mazda_mx5_cup",
                                                "conditions": {"rain": .6}}).json()["id"]
    body = {"exercise_id": rainy, "mode": "individual", "participants": [{"trainee_id": "anna", "station_id": source["id"]}]}
    beat(logged, auth, capabilities=["ac.launch"])
    refused = logged.post("/api/runs", json=body)
    assert refused.status_code == 409 and "nie zmienia pogody" in refused.json()["detail"]
    beat(logged, auth, capabilities=["weather.csp"])        # sam WeatherFX wystarcza, a panel mówi, że zmieni się tylko niebo
    run = logged.post("/api/runs", json=body).json()
    answer(logged, auth, "prepare_session", {"verified": True})
    logged.post(f"/api/runs/{run['id']}/start")
    answer(logged, auth, "start_session", ACTUAL)
    weather = lambda: next(r for r in logged.get("/api/runs").json() if r["id"] == run["id"])["weather"]
    beat(logged, auth, game="live", weather={"source": "controller", "state": "uncertain", "sim": {"rain": 0, "wetness": 0, "water": 0}})
    assert weather()["current"]["rain"] == 0 and weather()["requested"]["rain"] == .6 and weather()["confirmed"] is False
    beat(logged, auth, game="live", weather={"source": "controller", "state": "applied", "sim": {"rain": .6, "wetness": 1, "water": .6}})
    assert weather()["current"]["rain"] == .6 and weather()["confirmed"] is True


# ---------------------------------------------------------------- B4: koniec jazdy
def test_ending_a_drive_from_the_panel_completes_it(tmp_path):
    for drove, status in ((True, "completed"), (False, "interrupted")):
        (tmp_path / status).mkdir()
        agent, store = make_agent(tmp_path / status)
        agent.drove = drove
        agent.execute(command("stop_session"))
        finished = [body for route, body in pending_routes(store) if route.endswith("/finish")]
        assert [body["status"] for body in finished] == [status]
        assert finished[0]["summary"] is None or finished[0]["summary"]["goal"]       # podsumowanie jedzie razem z końcem jazdy
        close_agent(agent, store)


# ---------------------------------------------------------------- B7: odtwarzanie a kolejka i sesje
def test_replay_respects_queue_and_blocks_new_session(logged):
    (source, auth), = stations(logged)
    beat(logged, auth)
    _, attempt = finished_attempt(logged, source, auth)
    logged.post(f"/api/agent/attempts/{attempt}/finish", headers=auth, json={"status": "completed"})
    beat(logged, auth)
    exercise = scenario(logged)
    logged.post(f"/api/stations/{source['id']}/queue", json={"trainee_id": "piotr", "exercise_id": exercise})
    started = logged.post(f"/api/attempts/{attempt}/replay", json={"station_id": source["id"], "start_s": 4})
    assert started.status_code == 202       # instruktor decyduje sam
    order = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == "replay_start")
    assert logged.get(f"/api/agent/replays/{order['id']}", headers=auth).json()["from"] == pytest.approx(4, abs=.1)
    busy = logged.post("/api/runs", json={"exercise_id": exercise, "mode": "individual",
                                          "participants": [{"trainee_id": "piotr", "station_id": source["id"]}]})
    assert busy.status_code == 409 and "odtwarza" in busy.json()["detail"]
    logged.post(f"/api/agent/commands/{order['id']}/result", headers=auth, json={"status": "running", "result": {}})
    logged.post(f"/api/agent/commands/{order['id']}/result", headers=auth, json={"status": "failed", "result": {"error": "x"}})
    logged.post("/api/trainees", json={"name": "Celina Nowa", "email": "celina@local", "password": "dlugie-haslo-1", "notes": ""})
    db = logged.app.state.db
    with db.transaction() as c:
        c.execute("UPDATE attempts SET trainee_id=(SELECT id FROM users WHERE email='celina@local') WHERE id=?", (attempt,))
    logged.post("/api/auth/logout")
    assert logged.post("/api/auth/login", json={"email": "celina@local", "password": "dlugie-haslo-1"}).status_code == 200
    blocked = logged.post(f"/api/attempts/{attempt}/replay", json={"station_id": source["id"]})
    assert blocked.status_code == 409 and "kolejka" in blocked.json()["detail"]


def test_trainee_can_replay_only_own_session_on_the_map(logged):
    (source, auth), = stations(logged)
    beat(logged, auth)
    run, _ = finished_attempt(logged, source, auth)
    url = f"/api/runs/{run}/replay"
    assert len(logged.get(url).json()["tracks"]) == 1
    logged.post("/api/trainees", json={"name": "Celina Nowa", "email": "celina@local", "password": "dlugie-haslo-1", "notes": ""})
    logged.post("/api/auth/logout")
    logged.post("/api/auth/login", json={"email": "celina@local", "password": "dlugie-haslo-1"})
    assert logged.get(url).status_code == 403
    with logged.app.state.db.transaction() as c:
        c.execute("UPDATE attempts SET trainee_id=(SELECT id FROM users WHERE email='celina@local') WHERE run_id=?", (run,))
    assert len(logged.get(url).json()["tracks"]) == 1


# ---------------------------------------------------------------- B8: ustawienia po boksie
def test_pit_service_with_rejected_setting_still_restores_assists(tmp_path):
    agent, store, _, _ = make_service_agent(tmp_path, lambda *a: {"tyre_compound": "Hard (H)"})
    agent.live_car.assists.expected["abs"] = 0.0
    agent.app_files = SimpleNamespace(clear_setup=lambda: None, update=lambda *a: None,
                                      read_setup=lambda car: [{"name": "PRESSURE_LF", "label": "Pressure LF", "value": 20}])
    agent.live_car.pit.call({"setup": {"PRESSURE_LF": 30}, "auto": True})
    agent.live_car.pit.status = "service"
    agent.service_pit(agent.live_car, agent.coach, {"setup": {"PRESSURE_LF": 30}})
    state = agent.live_car.pit.state()
    assert state["status"] == "stopped" and state["ready"] and "Pressure LF" in state["problem"]
    assert agent.live_car.assists.state()["queued"] == ["abs"] and agent.curtain is None and agent.enter_car
    assert agent.live_car.pit_overlay()["ready"] is True
    agent.live_car.pit.update(False, False, 80, 1, "Hard (H)")
    assert "Pressure LF" in agent.live_car.pit.state()["result"]["reason"]
    agent.app_files = None
    close_agent(agent, store)


def test_curtain_is_shown_while_the_game_reloads(tmp_path):
    seen = []
    agent, store, _, _ = make_service_agent(tmp_path, lambda *a: seen.append(agent.overlay_state()["curtain"]) or {"tyre_compound": "Hard (H)"})
    agent.live_car.pit.call({"fuel": 20, "auto": True})
    agent.live_car.pit.status = "service"
    agent.service_pit(agent.live_car, agent.coach, {"fuel": 20})
    assert seen[0]["work"] == ["zatankujemy do 20 litrów"] and seen[0]["eta_s"] > 0 and seen[0]["elapsed_s"] >= .3
    assert agent.overlay_state()["curtain"] is None and store.get("pit_reload_s") > 0
    close_agent(agent, store)


# ---------------------------------------------------------------- B9: nieudany automatyczny start
def test_failed_automatic_start_is_visible_in_the_session(logged):
    created = stations(logged, 1)
    (source, auth), = created
    exercise = scenario(logged)
    run = logged.post("/api/runs", json={"exercise_id": exercise, "mode": "individual", "auto_start": True,
                                         "participants": [{"trainee_id": "anna", "station_id": source["id"]}]}).json()
    order = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == "prepare_session")
    with logged.app.state.db.transaction() as c:
        c.execute("UPDATE stations SET last_seen=?", (time.time() - 60,))
    assert logged.post(f"/api/agent/commands/{order['id']}/result", headers=auth,
                       json={"status": "succeeded", "result": {"verified": True}}).status_code == 200
    issues = next(r for r in logged.get("/api/runs").json() if r["id"] == run["id"])["issues"]
    assert [(i["step"], i["error"]) for i in issues] == [("automatyczny start", "Uczestnik utracił połączenie")]


# ---------------------------------------------------------------- P1: głos
@pytest.mark.parametrize("request_, expected", [
    ({"tyres": "S", "fuel": 36, "setup": {"PRESSURE_LF": 1, "PRESSURE_RF": 1}},
     "Założymy opony S, zatankujemy do 36 litrów i zmienimy ciśnienie opon."),
    ({"setup": {"PRESSURE_LF": 1, "WING_1": 2}}, "Zmienimy ciśnienie opon i skrzydła."),
    ({"setup": {"PRESSURE_LF": 1, "WING_1": 2, "ARB_FRONT": 3}, "repair": True}, "Zmienimy kilka ustawień auta i naprawimy auto."),
    ({"refuel": True}, "Zatankujemy do pełna."), ({"fuel": 1}, "Zatankujemy do 1 litra.")])
def test_pit_voice_says_what_will_change(request_, expected):
    assert voice.pit_phrase({**request_, "auto": True}).endswith("resztą zajmiemy się my. " + expected)


# ---------------------------------------------------------------- P2: pit stop w wyścigu
def test_race_lap_with_pit_stop_keeps_its_time_and_adds_fixed_service():
    session = LiveSession("a", race_laps=3, pit_time_s=15)
    session.process(snap(0, .0))
    drive(session, 1, 60000, 0)
    session.process(snap(10, .001, 1, 60000))
    session.process(snap(20, .002, 1, 60000))
    drive(session, 2, 40000, 1, 60000)                                     # 40 s jazdy i zjazd (boks za linią)
    session.pit_service_begin()
    session.process(snap(0, .05, 0, 0, pit=True, segment=1))               # gra wczytana od nowa, auto w boksie
    session.pit_service_end()
    drive(session, 2, 25000, 0, 0, segment=1, start=.05)
    session.process(snap(10, .001, 1, 25000, segment=1))
    laps = session.take_events()
    assert [(l["time_ms"], l["outlap"], l["valid"]) for l in laps] == [(60000, False, True), (40000 + 25000 + 15000, False, False)]
    assert laps[1]["reason"] == "boks" and session.race_count == 2 and session.session_void is None


def test_race_pit_box_before_the_line_counts_the_lap_at_the_line():
    session = LiveSession("a", race_laps=2, pit_time_s=15)
    session.process(snap(0, .0))
    drive(session, 1, 58000, 0)
    session.pit_service_begin()
    session.process(snap(0, .95, 0, 0, pit=True, segment=1))
    session.pit_service_end()
    for i in range(10):
        session.process(snap(i * 1000, min(.999, .95 + i * .0055), 0, 0, segment=1))
    session.process(snap(10000, .002, 0, 0, segment=1))                    # gra nie liczy tego przejazdu przez linię
    first, = session.take_events()
    assert first["time_ms"] == pytest.approx(58000 + 10000 + 15000, abs=100) and session.race_count == 1
    for i in range(100):
        session.process(snap(10000 + i * 600, min(.999, .002 + i / 100), 0, 0, segment=1))
    session.process(snap(10, .001, 1, 70000, segment=1))
    second, = session.take_events()
    assert second["time_ms"] == 60000 and session.finished and second["lap_no"] > first["lap_no"]


# ---------------------------------------------------------------- P3/P8: zasady zaliczania
def test_lap_verdict_follows_the_rules():
    assert lap_verdict({"tyres_out": 2}, None) == (True, "") and lap_verdict({"tyres_out": 3}, None) == (False, "poza torem")
    assert lap_verdict({"tyres_out": 4}, {"offtrack": False}) == (True, "")
    assert lap_verdict({"tyres_out": 1}, {"tyres_out": 0}) == (False, "poza torem")
    assert lap_verdict({"wall": 1}, None)[0] and lap_verdict({"wall": 1}, {"wall": True}) == (False, "uderzenie w barierę")
    assert lap_verdict({"kerb": 3}, {"kerb": True, "kerb_limit": 3})[0] and not lap_verdict({"kerb": 4}, {"kerb": True, "kerb_limit": 3})[0]
    assert lap_verdict({"pit": True}, {"offtrack": False}) == (False, "boks")


def test_contacts_and_kerbs_are_counted_per_lap():
    session = LiveSession("a", lap_rules={"kerb": True, "kerb_limit": 1})
    session.process(snap(0, .0))
    drive(session, 1, 60000, 0)
    session.note_contacts([{"kind": "kerb"}, {"kind": "kerb"}, {"kind": "contact_wall"}])
    session.process(snap(10, .001, 1, 60000))
    drive(session, 2, 61000, 1, 60000)
    session.process(snap(10, .001, 2, 61000))
    first, second = session.take_events()
    assert (first["valid"], first["reason"]) == (False, "jazda po tarce") and first["facts"] == {"kerb": 2, "wall": 1}
    assert second["valid"] and second["facts"] == {}
    assert session.overlay_state()["live"]["void"] == {"time_ms": 60000, "reason": "jazda po tarce"} and session.session_best == 61000


def send_lap(client, auth, attempt, lap_no, time_ms, **extra):
    body = {"lap_no": lap_no, "lap": lap_no - 1, "time_ms": time_ms, "valid": True, **extra}
    assert client.post(f"/api/agent/attempts/{attempt}/laps", headers=auth, json=body).status_code == 200


def test_rules_changed_by_the_instructor_recount_every_result(logged):
    (source, auth), = stations(logged)
    beat(logged, auth)
    _, attempt = finished_attempt(logged, source, auth)
    send_lap(logged, auth, attempt, 1, 50000, outlap=True, facts={"pit": True})
    send_lap(logged, auth, attempt, 2, 70000, facts={"tyres_out": 2})
    send_lap(logged, auth, attempt, 3, 65000, facts={"tyres_out": 4})
    send_lap(logged, auth, attempt, 4, 68000, facts={})
    own = lambda: next(a for a in logged.get("/api/attempts").json() if a["id"] == attempt)
    board = lambda: logged.get("/api/leaderboard", params={"track": "monza", "car": "ks_mazda_mx5_cup"}).json()[0]["best_ms"]
    assert own()["best"]["time_ms"] == 68000 and own()["void"] == {"lap": 2, "lap_no": 3, "time_ms": 65000, "reason": "poza torem"}
    assert board() == 68000
    # Kontakt z barierą potwierdzony już po wysłaniu okrążenia – przy domyślnych zasadach nic nie zmienia.
    hit = {"kind": "contact_wall", "lap_no": 4, "progress": .5, "x": 1, "z": 1, "speed": 50, "t": 1}
    assert logged.post(f"/api/agent/attempts/{attempt}/incidents", headers=auth, json={"incidents": [hit]}).status_code == 200
    assert board() == 68000
    rules = logged.get("/api/lap-rules").json()
    saved = logged.put("/api/lap-rules", json={**rules, "wall": True}).json()
    assert saved["changed"] == 1 and board() == 70000 and own()["void"]["time_ms"] == 65000
    assert logged.put("/api/lap-rules", json={**rules, "offtrack": False}).json()["changed"] == 2 and board() == 65000
    profile = logged.get("/api/trainees/anna/profile").json()
    assert next(r for r in profile["records"] if r["track"] == "monza")["best_ms"] == 65000
    assert logged.post("/api/auth/logout").status_code == 200
    assert logged.put("/api/lap-rules", json=rules).status_code == 401


def test_out_lap_keeps_game_time_and_never_becomes_the_best(logged):
    (source, auth), = stations(logged)
    beat(logged, auth)
    _, attempt = finished_attempt(logged, source, auth)
    logged.post(f"/api/agent/attempts/{attempt}/telemetry", headers=auth, json={"chunk_id": "end", "samples": [sample(0, 2)]})
    laps = lambda: {l["lap"]: l for l in logged.get(f"/api/attempts/{attempt}/laps").json()}
    send_lap(logged, auth, attempt, 1, 29000, outlap=True, facts={"pit": True})
    first = laps()[0]
    assert first["outlap"] and not first["counted"] and first["duration"] == 29.0 and first["time_source"] == "game"
    result = logged.get(f"/api/attempts/{attempt}/analysis").json()
    assert result["lap"] != 0


# ---------------------------------------------------------------- P6: paliwo
def test_fuel_above_the_tank_is_refused_with_the_capacity(logged):
    (source, auth), = stations(logged)
    beat(logged, auth)
    _, attempt = finished_attempt(logged, source, auth)
    beat(logged, auth, game="live", car_live={"assists": {"available": True}, "pit": {"status": "none"}, "compounds": [],
                                              "setup": PIT_ITEMS, "max_fuel": 35.0, "fuel": 12})
    call = lambda **b: logged.post(f"/api/attempts/{attempt}/pit", json=b)
    assert call(fuel=400).status_code == 422 and "mieści 35 l" in call(fuel=400).json()["detail"]
    assert call(setup={"COMPOUND": 1}).status_code == 422 and call(fuel=35).status_code == 202


# ---------------------------------------------------------------- P13/P14: wersje i aktualizacja
def test_newer_station_is_accepted_and_version_difference_is_shown(logged):
    (source, auth), = stations(logged)
    beat(logged, auth, build="inny", nowe_pole={"a": 1})
    shown = next(s for s in logged.get("/api/stations").json() if s["id"] == source["id"])
    assert shown["online"] and shown["version"] == "different"
    assert logged.post(f"/api/stations/{source['id']}/update").status_code == 409       # agent bez tej funkcji
    beat(logged, auth, build="inny", capabilities=["agent.update"])
    assert logged.post(f"/api/stations/{source['id']}/update").status_code == 202
    assert logged.post(f"/api/stations/{source['id']}/update").status_code == 409       # już trwa
    assert logged.get("/api/agent/package").status_code == 401
    package = logged.get("/api/agent/package", headers=auth)
    order = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == "update_agent")["payload"]
    assert hashlib.sha256(package.content).hexdigest() == order["sha256"]
    beat(logged, auth, build=logged.app.state.agent_build, capabilities=["agent.update"])
    assert next(s for s in logged.get("/api/stations").json() if s["id"] == source["id"])["version"] == "current"


def test_agent_replaces_itself_only_with_a_working_version(tmp_path, monkeypatch):
    from racecoach.agent_update import build_id, package
    root = Path(updater.ROOT)
    assert build_id(root) == updater.build_id(root)     # ten sam algorytm po obu stronach
    installed, newer = tmp_path / "stanowisko", tmp_path / "nowa"
    for folder in (installed, newer):
        shutil.copytree(root / "racecoach_agent", folder / "racecoach_agent", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(root / "pyproject.toml", folder)
    (installed / "racecoach_agent/stary_plik.py").write_text("x = 1\n", encoding="utf-8")
    (newer / "racecoach_agent/nowy_plik.py").write_text("x = 2\r\n", encoding="utf-8")
    content = package(newer)
    before = updater.build_id(installed)
    with pytest.raises(RuntimeError, match="uszkodzona"):
        updater.apply(content, "0" * 64, build_id(newer), tmp_path / "dane", installed)
    updater.apply(content, hashlib.sha256(content).hexdigest(), build_id(newer), tmp_path / "dane", installed)
    assert updater.build_id(installed) == build_id(newer) and not (installed / "racecoach_agent/stary_plik.py").exists()
    assert updater.build_id(tmp_path / "dane/poprzednia-wersja") == before
    (newer / "racecoach_agent/runtime.py").write_text("import tego_nie_ma\n", encoding="utf-8")
    broken = package(newer)
    with pytest.raises(RuntimeError, match="nie uruchamia się"):
        updater.apply(broken, hashlib.sha256(broken).hexdigest(), build_id(newer), tmp_path / "dane", installed)
    assert (installed / "racecoach_agent/nowy_plik.py").exists() and "tego_nie_ma" not in (installed / "racecoach_agent/runtime.py").read_text("utf-8")


def test_update_package_cannot_write_outside_the_agent(tmp_path):
    for name in ("../zly.py", "racecoach_agent/../../zly.py", "C:/zly.py", "inny/plik.py"):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(name, "x")
        content = buffer.getvalue()
        with pytest.raises(RuntimeError, match="niedozwolony"):
            updater.unpack(content, hashlib.sha256(content).hexdigest(), tmp_path / "cel")


def test_game_apps_are_not_replaced_while_the_game_runs(tmp_path, monkeypatch):
    import racecoach_agent.runtime as runtime
    agent, store = make_agent(tmp_path)
    agent.launcher.game_dir = tmp_path / "gra"
    monkeypatch.setattr(runtime, "game_running", lambda: True)
    agent.install_apps()
    assert not (tmp_path / "gra/apps").exists()
    monkeypatch.setattr(runtime, "game_running", lambda: False)
    agent.install_apps()
    assert (tmp_path / "gra/apps/lua/RaceCoachGhost/RaceCoachGhost.lua").exists()
    close_agent(agent, store)
