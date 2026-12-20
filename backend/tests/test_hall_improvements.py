"""Poprawki po próbach w sali: kamery i status powtórki, wybór pogody, odłączanie stanowiska, poczekalnia i kara gry."""
import json
import struct
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
from test_extras import stations
from test_group_session import RACE, config_of, server  # noqa: F401
from test_packages import GOOD, beat as package_beat, commands, csp_zip, settle
from test_race import begin, listed, shared  # noqa: F401
from test_replays import beat as replay_beat
from tests.test_classes import school  # noqa: F401
from tests.test_station_controls import place  # noqa: F401

from racecoach_agent.coach.session import LiveSession
from racecoach_agent.connection import ConnectionStore
from racecoach_agent.events import PENALTY_AT, SIZE, EventsChannel
from racecoach_agent.overlay.server import OverlayServer, central_path
from racecoach_agent.runtime import Agent
from racecoach_agent.storage import AgentStore


# ---------------------------------------------------------------- powtórka w grze

def test_replay_camera_and_status(logged):
    (source, auth), = stations(logged)
    attempt = "seed-attempt-1"
    url, playing = f"/api/stations/{source['id']}/replay/camera", {"attempt_id": attempt, "title": "Monza", "driver": "Anna"}
    replay_beat(logged, auth)
    assert logged.post(url, json={"view": "cockpit"}).status_code == 409                       # nic się nie odtwarza
    replay_beat(logged, auth, game="live", replay=playing)
    assert "zaktualizuj" in logged.post(url, json={"view": "cockpit"}).json()["detail"]        # starszy program stanowiska
    replay_beat(logged, auth, game="live", replay={**playing, "cameras": True})
    assert logged.post(url, json={"view": "dron"}).status_code == 422
    assert logged.post(url, json={"view": "cockpit"}).status_code == 202
    (order,) = [c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == "replay_camera"]
    assert order["payload"] == {"view": "cockpit"}
    station = next(s for s in logged.get("/api/stations").json() if s["id"] == source["id"])
    assert station["state"]["replay"]["driver"] == "Anna"
    code = logged.post("/api/hall/link").json()["code"]
    tile = next(t for t in logged.get("/api/hall", params={"kod": code}).json()["stations"] if t["id"] == source["id"])
    assert (tile["state"], tile["driver"]) == ("replay", "Anna")
    assert central_path("POST", f"/api/stations/{source['id']}/replay/camera").endswith("/replay/camera")


# ---------------------------------------------------------------- pogoda

def test_each_station_keeps_its_own_weather(logged):
    (first, auth), (second, other) = stations(logged, 2)
    for a in (auth, other):
        package_beat(logged, a, packages={**GOOD, "csp": {**GOOD["csp"], "rain": False}})
    send = lambda who, kind: logged.post("/api/packages/install", json={"station_ids": [who["id"]], "weather": kind})
    assert "Patreona" in send(first, "rainfx").json()["detail"]
    added = logged.post("/api/packages/csp", params={"name": "p.zip"}, content=csp_zip("0.2.4-preview1", "3100", rain=True)).json()
    store = logged.app.state.package_store
    store.ensure = lambda entry, kind, progress=None: {"file": entry["file"], "size": 1, "sha256": entry["sha256"], "version": entry["version"]}
    assert send(first, "rainfx").status_code == 202 and send(second, "weatherfx").status_code == 202
    chosen = []
    for who, a in ((first, auth), (second, other)):
        settle(logged, who["id"])
        chosen.append([c["payload"]["items"][0]["files"][0]["sha256"] for c in commands(logged, a) if c["kind"] == "install_packages"])
    assert chosen[0] == [added["sha256"]] and chosen[1] != chosen[0] and len(chosen[1]) == 1
    rows = {s["id"]: s for s in logged.get("/api/stations").json()}
    assert [rows[s["id"]]["weather_choice"] for s in (first, second)] == ["rainfx", "weatherfx"]
    # „Przygotuj stanowisko” nie wgra deszczu tam, gdzie wybrano WeatherFX.
    assert "rain" not in rows[second["id"]]["readiness"]["missing"]


def test_rain_is_allowed_with_weatherfx_only(logged):
    from racecoach.training import can_rain
    assert can_rain({"capabilities": ["weather.csp"]}) and can_rain({"capabilities": ["weather.rain"]}) and not can_rain({"capabilities": ["ac.launch"]})


# ---------------------------------------------------------------- odłączanie stanowiska

def make_agent(tmp_path, reply=None):
    launcher, hardware = SimpleNamespace(stop=lambda: None, restore=lambda: None), SimpleNamespace(close=lambda: None)
    connections = ConnectionStore(tmp_path)
    connections.save("http://centrala:8000", "tajny-token")
    store = AgentStore(tmp_path / "agent.sqlite3")
    return Agent("http://centrala:8000", "tajny-token", store, launcher, hardware, connection_store=connections), store, connections


def test_station_forgets_the_central(tmp_path):
    agent, store, connections = make_agent(tmp_path)
    agent.active = {"attempt_id": "a"}
    with pytest.raises(ValueError):
        agent.disconnect()
    agent.active = None

    def loop():                                     # klienta zamyka pętla agenta
        while not agent.leaving:
            time.sleep(.01)
        agent.drop_connection()
    threading.Thread(target=loop).start()
    assert agent.disconnect() == {"configured": False, "server": "", "online": False, "error": ""}
    assert connections.load() is None and agent.disconnect()["configured"] is False
    assert agent.screen_request("GET", "/station.html")[0] == 503
    agent.close()
    store.close()


def test_panel_order_waits_until_everything_is_delivered(tmp_path):
    agent, store, _ = make_agent(tmp_path)
    agent.game = "idle"
    agent.execute({"id": "c1", "kind": "disconnect", "payload": {}, "expires": time.time() + 30})
    assert agent.leaving == "queue" and store.pending() is not None       # wynik polecenia musi jeszcze dotrzeć do centrali
    agent.close()
    store.close()


def test_local_page_disconnects_only_for_the_station_screen():
    calls = []
    server = OverlayServer(lambda: {}, lambda: None, lambda: None, port=31918,
                           connection=(lambda: {"configured": True}, lambda s, t: calls.append((s, t)) or {}, lambda: calls.append("odłącz") or {"configured": False}))
    assert server.start()
    try:
        url = "http://127.0.0.1:31918/api/local/connection"
        assert httpx.delete(url).status_code == 403
        assert httpx.delete(url, headers={"X-RaceCoach": "1"}).json() == {"configured": False}
        assert httpx.post(url, json={"server": "x", "token": "t"}, headers={"X-RaceCoach": "1"}).status_code == 200
    finally:
        server.stop()
    assert calls == ["odłącz", ("x", "t")]


def test_panel_disconnects_online_and_offline_station(place):
    url = f"/api/stations/{place.id}/disconnect"
    place.state()
    assert "Zaktualizuj" in place.c.post(url).json()["detail"]
    place.state(capabilities=["station.disconnect"], game="live")
    assert place.c.post(url).status_code == 409
    place.state(capabilities=["station.disconnect"])
    place.login("anna")
    assert place.c.post(url).json() == {"online": True}
    assert place.data()["user"] is None
    assert [c["kind"] for c in place.screen.get("/api/agent/commands").json()] == ["disconnect"]
    place.db.connection.execute("UPDATE stations SET last_seen=0 WHERE id=?", (place.other,))
    place.db.connection.commit()
    assert place.second.get("/api/agent/station/data").status_code == 200
    assert place.c.post(f"/api/stations/{place.other}/disconnect").json() == {"online": False}
    assert place.second.get("/api/agent/station/data").status_code == 401                      # stary token już nie działa
    assert place.screen.post(url).status_code in (401, 403)


# ---------------------------------------------------------------- poczekalnia

def seat(school, row, who, station):
    return school.c.put(f"/api/classes/{row}/seats", json={"trainee_id": who, "station_id": station})


def open_room(school, people=("anna", "piotr")):
    row = school.create(trainee_ids=list(people))
    for who, station in zip(people, (school.id, school.other)):
        assert seat(school, row, who, station).status_code == 200
    assert school.c.post(f"/api/classes/{row}/room", json={"open": True}).status_code == 200
    return row


def test_leaving_the_seat_signs_the_person_out(school):
    row = open_room(school)
    assert [m["present"] for m in school.one(row)["members"]] == [False, False]
    school.login("anna")
    assert [m["present"] for m in school.one(row)["members"]] == [True, False]
    assert seat(school, row, "anna", None).status_code == 200 and school.data()["user"] is None
    seat(school, row, "anna", school.id)
    school.login("anna")
    assert school.c.delete(f"/api/classes/{row}/members/anna").status_code == 200 and school.data()["user"] is None
    school.login("piotr", school.second)
    assert school.data(school.second)["user"]["id"] == "piotr"
    school.c.post(f"/api/classes/{row}/finish")
    assert school.data(school.second)["user"] is None


def test_finishing_the_class_does_not_interrupt_a_ride(school):
    row = open_room(school)
    school.login("anna")
    school.db.connection.execute("UPDATE attempts SET status='running',station_id=? WHERE id='seed-attempt-1'", (school.id,))
    school.c.post(f"/api/classes/{row}/finish")
    assert school.data()["user"]["id"] == "anna"


def test_failed_opening_signs_nobody_out(school):
    row = school.create(trainee_ids=["anna", "piotr"])
    seat(school, row, "anna", school.id)
    seat(school, row, "piotr", school.other)
    school.login("ola")
    school.login("jan", school.second)
    school.db.connection.execute("UPDATE attempts SET status='running',station_id=? WHERE id='seed-attempt-1'", (school.other,))
    refused = school.c.post(f"/api/classes/{row}/room", json={"open": True})
    assert refused.status_code == 409 and "Jan" in refused.json()["detail"]
    assert school.data()["user"]["id"] == "ola" and not school.one(row)["room"]


def test_instructor_can_use_a_reserved_station(school):
    open_room(school)
    from racecoach.security import password_hash
    teacher = school.db.one("SELECT id FROM users WHERE role='instructor'")["id"]
    school.db.connection.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash("haslo-kursanta"), teacher))
    assert school.login("piotr").status_code == 403
    assert school.login(teacher).status_code == 200 and school.data()["user"]["role"] == "instructor"


def test_group_is_seated_without_planning_a_class(school):
    url, pair = "/api/classes/group", [{"trainee_id": "anna", "station_id": school.id}, {"trainee_id": "ola", "station_id": school.other}]
    for wrong in ([], [pair[0], {**pair[1], "station_id": school.id}], [pair[0], {**pair[0], "station_id": school.other}], [{"trainee_id": "anna"}]):
        assert school.c.post(url, json={"seats": wrong}).status_code == 422
    row = school.c.post(url, json={"seats": pair}).json()["id"]
    assert school.one(row)["room"] and school.data()["seat"]["nickname"] and school.data(school.second)["seat"]["nickname"]
    assert school.c.post(url, json={"seats": pair}).status_code == 409                          # stanowiska już czekają na kogoś
    school.state()
    group_only = school.c.post("/api/exercises", json={"title": "Razem", "track_id": "monza", "car": "ks_mazda_mx5_cup", "mode": "multiplayer"}).json()["id"]
    start = lambda exercise: school.c.post(f"/api/classes/{row}/start", json={"exercise_id": exercise})
    assert start(group_only).status_code == 422
    started = start(school.exercise)
    assert started.status_code == 201 and started.json()["started"] >= 1, started.text
    assert school.person["anna"].post(url, json={"seats": pair}).status_code == 403


def test_trainee_starts_own_session_on_the_station_screen(school):
    """Kursant po zalogowaniu sam uruchamia indywidualną sesję z planu – także wtedy, gdy stanowisko jest w poczekalni."""
    plan = next(p for p in school.c.get("/api/plans").json() if p["trainee_id"] == "anna")
    item = school.c.post(f"/api/plans/{plan['id']}/items", json={"exercise_id": school.exercise, "title": "Sam", "goal": "Cel jazdy"}).json()["id"]
    body = {"plan_item_id": item, "station_id": school.id}
    school.state()
    assert school.screen.post("/api/ride/plan", json=body).status_code == 401                   # bez logowania nie
    open_room(school)
    school.login("anna")
    started = school.screen.post("/api/ride/plan", json=body)
    assert started.status_code == 201, started.text
    run = school.db.one("SELECT status,scenario FROM runs WHERE id=?", (started.json()["id"],))
    assert run["status"] == "preparing" and json.loads(run["scenario"])["auto_start"] is True
    assert school.screen.post("/api/ride/plan", json=body).status_code == 409                   # druga jazda naraz nie


# ---------------------------------------------------------------- kara nałożona przez grę

def test_game_penalty_is_read_from_the_channel():
    data = bytearray(SIZE)
    struct.pack_into("<i", data, 0, 3)
    struct.pack_into("<iii", data, PENALTY_AT, 2, 3, 1)
    channel = EventsChannel(data)
    assert channel.penalty() == {"type": "drive", "param": 3, "liftable": True}
    struct.pack_into("<ii", channel.buffer, PENALTY_AT, 0, 0)
    assert channel.penalty() is None
    struct.pack_into("<i", channel.buffer, 0, 2)                                                # starsza aplikacja w grze
    struct.pack_into("<ii", channel.buffer, PENALTY_AT, 1, 2)
    assert channel.penalty() is None


def test_instructor_sees_and_lifts_the_game_penalty(shared):  # noqa: F811
    run_id, (anna, piotr) = begin(shared)
    shared.post(f"/api/runs/{run_id}/race/start")

    def report(car, penalty):
        body = {"version": "1", "game": "live", "catalog": [], "active_attempt": car[0], "coach": {"race": {"stage": "race", "game_penalty": penalty}}}
        assert shared.post("/api/agent/heartbeat", headers=car[1], json=body).status_code == 200
    report(anna, {"type": "drive", "param": 2, "liftable": False})
    report(piotr, None)
    (row,) = listed(shared, run_id)["race"]["game_penalties"]
    assert (row["name"], row["title"], row["param"]) == ("Anna Kowalska", "przejazd przez aleję", 2)
    assert shared.post(f"/api/attempts/{piotr[0]}/game-penalty/clear").status_code == 409
    assert "AssettoServer" in shared.post(f"/api/attempts/{anna[0]}/game-penalty/clear").json()["detail"]
    report(anna, {"type": "drive", "param": 2, "liftable": True})
    assert shared.post(f"/api/attempts/{anna[0]}/game-penalty/clear").status_code == 202
    assert "clear_game_penalty" in [c["kind"] for c in shared.get("/api/agent/commands", headers=anna[1]).json()]
    report(anna, None)
    assert listed(shared, run_id)["race"]["game_penalties"] == []


def test_station_confirms_that_the_game_lifted_the_penalty(tmp_path):
    agent, store, _ = make_agent(tmp_path)
    agent.coach = coach = LiveSession("a", race_laps=2)
    agent.active, agent.live_car = {"attempt_id": "a"}, object()
    agent.require_live = lambda payload: agent.live_car
    coach.game_penalty = {"type": "pits", "param": 2}
    with pytest.raises(RuntimeError, match="nie zdjęła"):
        agent.remove_game_penalty({"attempt_id": "a"}, timeout=.2)
    threading.Timer(.2, lambda: setattr(coach, "game_penalty", None)).start()
    assert agent.remove_game_penalty({"attempt_id": "a"}, timeout=3) == {"cleared": True}
    assert "zdjął karę" in coach.overlay_state()["message"]["text"]
    agent.active = agent.live_car = None
    agent.close()
    store.close()


def test_race_script_reaches_stations_only_through_assettoserver(server, tmp_path, monkeypatch, client):  # noqa: F811
    from racecoach import server_manager as sm
    script = client.get("/api/ac/race-control.lua")
    assert script.status_code == 200 and "setCarPenalty" in script.text
    (server / "cfg/extra_cfg.yml").write_text("")
    for kind, scenario, wanted, wait in (("assettoserver", RACE, True, "20"), ("assettoserver", {**RACE, "race_laps": None}, False, None), ("kunos", RACE, False, "10")):
        monkeypatch.setenv("RACECOACH_SERVER_KIND", kind)
        manager = sm.ServerManager(tmp_path / f"{kind}-{wait}")
        manager.start("run", scenario, [object(), object()])
        try:
            extra = server / "cfg/csp_extra_options.ini"
            assert (extra.exists() and "race-control.lua" in extra.read_text()) is wanted
            cfg = config_of(server)
            assert (cfg["RACE"]["WAIT_TIME"] if cfg.has_section("RACE") else None) == wait
        finally:
            manager.stop("run")
