"""ABS/TC z panelu instruktora i wezwanie do boksu w trakcie jazdy (agent, centrala, demo)."""
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from racecoach.demo import demo_car_state, demo_command, demo_pit_progress, seed
from racecoach.live_car import lap_warnings, legal_tyres

from test_weather_live import prepare, start

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from racecoach_agent import live_car as lc
from racecoach_agent import voice
from racecoach_agent.coach.session import LiveSession
from racecoach_agent.runtime import Agent
from racecoach_agent.storage import AgentStore


# --- controls.ini -----------------------------------------------------------------------------------

def test_parse_key_formats():
    assert lc.parse_key("0x41") == 0x41 and lc.parse_key("65") == 65 and lc.parse_key("0x7C ; F13") == 0x7C
    assert lc.parse_key("-1") is None and lc.parse_key("") is None and lc.parse_key(None) is None
    assert lc.parse_key("abc") is None and lc.parse_key("0x1FF") is None


def test_controls_keep_driver_bindings_and_add_missing_keys(tmp_path):
    documents, data = tmp_path / "docs", tmp_path / "data"
    path = documents / "cfg/controls.ini"
    path.parent.mkdir(parents=True)
    original = "[HEADER]\nINPUT_METHOD=WHEEL\n\n[ABSUP]\nJOY=0\nBUTTON=7\nKEY=0x41\n\n[ABSDN]\nJOY=0\nBUTTON=8\nKEY=-1\n"
    path.write_text(original, encoding="utf-8")
    controls = lc.ControlsFile(documents, data)
    keys = controls.prepare()
    # Klawisz kursanta zostaje, brakujące dostają F13–F16; przyciski kierownicy nietknięte.
    assert keys == {"ABSUP": 0x41, "ABSDN": 0x7D, "TCUP": 0x7E, "TCDN": 0x7F}
    text = path.read_text(encoding="utf-8")
    assert lc.ini_value(text, "ABSDN", "BUTTON") == "8" and lc.ini_value(text, "ABSDN", "KEY") == "0x7D"
    assert lc.ini_value(text, "TCUP", "KEY") == "0x7E" and lc.ini_value(text, "TCUP", "JOY") == "-1"
    assert lc.ini_value(text, "HEADER", "INPUT_METHOD") == "WHEEL"
    assert controls.pending_restore()
    controls.restore()
    assert path.read_text(encoding="utf-8") == original and not controls.pending_restore()


def test_controls_unchanged_when_all_keys_bound_and_error_without_file(tmp_path):
    documents, data = tmp_path / "docs", tmp_path / "data"
    controls = lc.ControlsFile(documents, data)
    with pytest.raises(RuntimeError, match="controls.ini"):
        controls.prepare()
    path = documents / "cfg/controls.ini"
    path.parent.mkdir(parents=True)
    text = "".join(f"[{s}]\nKEY=0x{c:X}\n" for s, c in {"ABSUP": 0x31, "ABSDN": 0x32, "TCUP": 0x33, "TCDN": 0x34}.items())
    path.write_text(text, encoding="utf-8")
    assert controls.prepare() == {"ABSUP": 0x31, "ABSDN": 0x32, "TCUP": 0x33, "TCDN": 0x34}
    assert not controls.pending_restore() and path.read_text(encoding="utf-8") == text


def test_launcher_restores_controls_and_refuses_with_pending_backup(tmp_path, monkeypatch):
    from racecoach_agent import launcher as launcher_module
    monkeypatch.setattr(launcher_module, "game_running", lambda: False)
    documents = tmp_path / "docs"
    (documents / "cfg").mkdir(parents=True)
    (documents / "cfg/controls.ini").write_text("[HEADER]\nINPUT_METHOD=WHEEL\n", encoding="utf-8")
    launcher = launcher_module.Launcher(tmp_path / "game", documents, tmp_path / "data")
    launcher.assist_keys = launcher.controls.prepare()
    assert launcher.controls.pending_restore()
    launcher.restore()
    assert launcher.assist_keys is None and not launcher.controls.pending_restore()
    assert (documents / "cfg/controls.ini").read_text(encoding="utf-8") == "[HEADER]\nINPUT_METHOD=WHEEL\n"


# --- sterownik ABS/TC -------------------------------------------------------------------------------

class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Game:
    """Gra: klawisz ABS+/− zmienia poziom w zakresie levels (wartość w pamięci jak physics.abs)."""

    def __init__(self, values=None, levels=(0.0, 1.0, 2.0, 3.0), react=True):
        self.values = dict(values or {"abs": 2.0, "tc": 1.0})
        self.levels, self.react = list(levels), react
        self.presses = []
        self.held = set()

    def press(self, code, down):
        self.presses.append((code, down))
        if down:
            self.held.add(code)
            return
        self.held.discard(code)
        if not self.react:
            return
        for assist, (up, dn) in lc.SECTIONS.items():
            if code in (lc.DEFAULT_KEYS[up], lc.DEFAULT_KEYS[dn]):
                i = self.levels.index(self.values[assist]) + (1 if code == lc.DEFAULT_KEYS[up] else -1)
                self.values[assist] = self.levels[max(0, min(len(self.levels) - 1, i))]


def controller(game, clock, focused=lambda: True, **kw):
    return lc.AssistController(dict(lc.DEFAULT_KEYS), game.press, focused, clock=clock, **kw)


def run(ctl, game, clock, seconds, lateral=0.0, brake=0.0, speed=120.0):
    for _ in range(int(seconds * 100)):
        clock.now += .01
        ctl.tick(game.values["abs"], game.values["tc"], lateral, brake, speed)


def test_assist_up_waits_for_a_straight_and_confirms_with_game_reading():
    game, clock = Game(), Clock()
    ctl = controller(game, clock)
    assert ctl.request("abs", "up", "r1")["accepted"]
    run(ctl, game, clock, 2, lateral=1.2)   # zakręt: nic nie naciskamy
    assert game.presses == [] and ctl.state()["waiting"] == "czekam na prostą albo postój"
    run(ctl, game, clock, 2, lateral=.6, brake=.8)   # hamowanie: też nie
    assert game.presses == []
    run(ctl, game, clock, 2)
    assert game.presses == [(0x7C, True), (0x7C, False)] and game.values["abs"] == 3.0
    state = ctl.state()
    assert state["results"]["abs"]["state"] == "applied" and state["expected"]["abs"] == 3.0
    events = ctl.take_events()
    assert events == [{"kind": "assist", "assist": "abs", "state": "applied", "action": "up", "id": "r1",
                       "before": 2.0, "after": 3.0, "presses": 1, "reason": ""}]


def test_assist_off_steps_down_to_zero_and_works_when_stopped():
    game, clock = Game({"abs": 2.0, "tc": 3.0}), Clock()
    ctl = controller(game, clock)
    ctl.request("tc", "off")
    run(ctl, game, clock, 6, lateral=1.5, speed=0)   # postój w boksie: wolno naciskać
    assert game.values["tc"] == 0.0 and ctl.state()["results"]["tc"]["presses"] == 3
    assert ctl.state()["results"]["tc"]["state"] == "applied"


def test_assist_already_off_needs_no_press():
    game, clock = Game({"abs": 0.0, "tc": 1.0}), Clock()
    ctl = controller(game, clock)
    ctl.request("abs", "off")
    run(ctl, game, clock, 1)
    assert game.presses == [] and ctl.state()["results"]["abs"]["state"] == "applied"


def test_assist_without_reaction_reports_limit():
    game, clock = Game(react=False), Clock()
    ctl = controller(game, clock)
    ctl.request("abs", "down")
    run(ctl, game, clock, 5)
    result = ctl.state()["results"]["abs"]
    assert result["state"] == "limit" and "koniec skali" in result["reason"]
    assert len([p for p in game.presses if p[1]]) == lc.MISSES


def test_assist_lowest_level_that_is_not_off_reports_limit():
    game, clock = Game({"abs": 2.0, "tc": 1.0}, levels=(1.0, 2.0)), Clock()
    ctl = controller(game, clock)
    ctl.request("abs", "off")
    run(ctl, game, clock, 5)
    result = ctl.state()["results"]["abs"]
    assert result["state"] == "limit" and game.values["abs"] == 1.0 and "nie wyłącza" in result["reason"]


def test_assist_waits_for_game_window_and_times_out():
    game, clock = Game(), Clock()
    ctl = controller(game, clock, focused=lambda: False)
    ctl.request("abs", "up")
    run(ctl, game, clock, 1)
    assert ctl.state()["waiting"] == "okno gry nieaktywne" and game.presses == []
    clock.now += lc.TIMEOUT_S
    run(ctl, game, clock, .05)
    assert ctl.state()["results"]["abs"]["state"] == "timeout" and ctl.state()["busy"] is None


def test_assist_refused_when_locked_or_unavailable():
    game, clock = Game(), Clock()
    ctl = controller(game, clock, locked=lc.locked_assists({"abs": "off", "tc": "factory"}))
    with pytest.raises(RuntimeError, match="ABS: wyłączony"):
        ctl.request("abs", "up")
    ctl.request("tc", "up")
    unavailable = lc.AssistController(None, None, unavailable="Brak cfg/controls.ini")
    with pytest.raises(RuntimeError, match="controls.ini"):
        unavailable.request("abs", "off")
    assert not unavailable.state()["available"]
    with pytest.raises(RuntimeError):
        ctl.request("abs", "max")


def test_manual_change_by_driver_is_reported_and_cleared():
    game, clock = Game(), Clock()
    ctl = controller(game, clock)
    ctl.request("abs", "down")
    run(ctl, game, clock, 2)
    ctl.take_events()
    game.values["abs"] = 3.0   # kursant sam podniósł ABS
    run(ctl, game, clock, .1)
    assert ctl.state()["manual"] == {"abs": {"value": 3.0, "expected": 1.0}}
    game.values["abs"] = 1.0
    run(ctl, game, clock, .1)
    kinds = [e["kind"] for e in ctl.take_events()]
    assert kinds == ["assist_manual", "assist_manual_cleared"] and ctl.state()["manual"] == {}


def test_new_request_replaces_queued_one_and_release_lifts_key():
    game, clock = Game(), Clock()
    ctl = controller(game, clock)
    ctl.request("abs", "up")
    ctl.request("tc", "up")
    ctl.request("tc", "down")   # zastępuje czekające „tc up”
    run(ctl, game, clock, .5)
    assert ctl.state()["queued"] == ["tc"]
    held_game, held_clock = Game(), Clock()
    held = controller(held_game, held_clock)
    held.request("abs", "up")
    run(held, held_game, held_clock, .45)
    assert held_game.held == {0x7C}
    held.release()
    assert held_game.held == set() and held.state()["busy"] is None
    run(ctl, game, clock, 4)
    assert game.values == {"abs": 3.0, "tc": 0.0}


# --- wezwanie do boksu ---------------------------------------------------------------------------------

def test_pit_call_stages_and_tyre_check():
    pit = lc.PitCall()
    pit.call({"id": "p1", "tyres": "H", "refuel": True, "note": "  spokojnie  na wyjeździe "})
    assert pit.state()["request"]["note"] == "spokojnie na wyjeździe"
    assert pit.update(False, False, 150, laps=4) == []
    assert pit.update(False, False, 150, laps=5) == ["remind"] and pit.state()["reminders"] == 1
    assert pit.update(True, False, 60, laps=5) == [] and pit.state()["status"] == "pitlane"
    assert pit.update(True, True, 0.2, laps=5) == ["stopped"]
    assert pit.update(True, False, 40, laps=5) == []   # wyjazd z boksu, jeszcze w alei
    assert pit.update(False, False, 80, laps=5, compound="Hard (H)") == ["done"]
    assert pit.state()["result"] == {"tyres": "verified", "compound": "Hard (H)"}
    stages = [e["stage"] for e in pit.take_events()]
    assert stages == ["called", "remind", "pitlane", "stopped", "done"]


def test_pit_drive_through_mismatch_and_cancel():
    pit = lc.PitCall()
    pit.call({"tyres": "H"})
    pit.update(True, False, 60, laps=1)
    assert pit.update(False, False, 90, laps=1) == ["drive_through"] and pit.state()["status"] == "called"
    pit.update(True, True, 0, laps=1)
    pit.update(False, False, 90, laps=1, compound="Soft (S)")
    assert pit.state()["result"]["tyres"] == "mismatch"
    assert not pit.cancel()   # po wykonaniu nie ma czego odwoływać
    pit.call({})
    assert pit.cancel() and pit.state()["status"] == "cancelled"
    pit.update(True, True, 0, laps=1)
    assert pit.state()["status"] == "cancelled"
    nothing = lc.PitCall()
    nothing.call({})
    nothing.update(True, True, 0, laps=0)
    nothing.update(False, False, 80, laps=0, compound="")
    assert nothing.state()["result"] == {"tyres": "none", "compound": ""}


def test_pit_message_and_voice():
    request = {"tyres": "H", "refuel": True, "repair": True, "note": "spokojnie"}
    assert lc.pit_message(request) == "ZJEDŹ DO BOKSU: opony H, tankowanie do pełna, naprawa · spokojnie"
    assert lc.pit_message({}) == "ZJEDŹ DO BOKSU"
    assert voice.pit_phrase(request) == ("Zapraszamy do boksu na tym okrążeniu. W menu boksu wybierz opony H. "
                                         "Zatankuj auto. Wybierz też naprawę. Spokojnie.")
    assert voice.assist_phrase("abs", "off", "applied") == "ABS wyłączony."
    assert voice.assist_phrase("tc", "up", "applied") == "Kontrola trakcji zwiększona."
    assert voice.assist_phrase("tc", "up", "limit") == ""
    assert voice.pit_done_phrase({"tyres": "mismatch"}) == voice.PIT_MISMATCH_PHRASE
    phrases = voice.session_phrases()
    assert voice.PIT_REMIND_PHRASE in phrases and "ABS wyłączony." in phrases


# --- odcinki jazdy w trenerze ------------------------------------------------------------------------

def test_stints_change_once_per_lap_and_mark_mixed_laps():
    session = LiveSession("a")
    session.update_car({"compound": "", "abs": None, "tc": None})   # przed wczytaniem auta
    session.update_car({"compound": "SM", "abs": 2.0, "tc": 1.0})
    assert session.stint == 1 and not session.lap_mixed
    session.mark_change()                                            # postój w boksie
    session.update_car({"compound": "H", "abs": 2.0, "tc": 1.0})     # nowe opony w tym samym okrążeniu
    assert session.stint == 2 and session.lap_mixed
    lap = SimpleNamespace(lap_no=1, time_ms=90000, valid=True, offtracks=0, reason="", outlap=False, facts={})
    session._on_lap(lap, None)
    event = session.take_events()[0]
    assert event["stint"] == 2 and event["mixed"] is True and event["car"] == {"compound": "H", "abs": 2.0, "tc": 1.0}
    session.update_car({"compound": "H", "abs": 0.0, "tc": 1.0})
    session._on_lap(SimpleNamespace(**{**vars(lap), "lap_no": 2}), None)
    assert session.take_events()[0]["stint"] == 3 and session.summary()["stint"] == 3


# --- agent: polecenia i pętla odczytu ---------------------------------------------------------------

def make_agent(tmp_path):
    class Launcher:
        assist_keys, controls_error = None, ""
        def stop(self): pass
    class Hardware:
        def close(self): pass
    store = AgentStore(tmp_path / "agent.sqlite3")
    agent = Agent("http://localhost", "not-a-real-token", store, Launcher(), Hardware())
    agent.coach = LiveSession("attempt")
    agent.active = {"attempt_id": "attempt", "config": {}, "scenario": {}}
    agent.game = "live"
    return agent, store


def close_agent(agent, store):
    agent.client.close()
    agent.client = httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    agent.close()
    store.close()


def pending_routes(store):
    found = []
    row = store.pending()
    while row:
        found.append((row["route"], json.loads(row["body"])))
        store.delivered(row["id"])
        row = store.pending()
    return found


def command(kind, **payload):
    return {"id": kind + str(time.time()), "kind": kind, "expires": time.time() + 30, "payload": {"attempt_id": "attempt", **payload}}


def test_agent_without_keys_reports_unavailable_and_rejects_assist(tmp_path):
    agent, store = make_agent(tmp_path)
    agent.launcher.controls_error = "Brak cfg/controls.ini – skonfiguruj sterowanie w grze"
    agent.live_car = agent.make_live_car({"car_settings": {"abs": "off", "tc": "factory"}})
    state = agent.live_car.state()["assists"]
    assert not state["available"] and "controls.ini" in state["reason"] and state["locked"] == {"abs": "off"}
    agent.execute(command("set_assist", assist="tc", action="up"))
    assert "controls.ini" in agent.error
    close_agent(agent, store)


def test_agent_commands_and_read_loop(tmp_path):
    agent, store = make_agent(tmp_path)
    game = Game({"abs": 2.0, "tc": 1.0})
    agent.live_car = lc.LiveCar(lc.AssistController(dict(lc.DEFAULT_KEYS), game.press, lambda: True))
    said = []
    agent.speaker.say = lambda text, ttl=None, key=None, always=False: said.append(text)
    agent.execute(command("set_assist", assist="abs", action="off", request_id="r1"))
    assert agent.error is None
    agent.execute(command("pit_call", tyres="H", refuel=False, repair=False, note=""))
    assert agent.coach.message["text"] == "ZJEDŹ DO BOKSU: opony H" and said[-1].startswith("Zapraszamy do boksu")
    # Polecenie dla innej próby jest odrzucane.
    agent.execute({**command("pit_cancel"), "payload": {"attempt_id": "other"}})
    assert "nieaktywnej" in agent.error

    def reader(in_pitlane=0, in_pits=0, speed=120.0, laps=3, compound="Hard (H)"):
        physics = SimpleNamespace(abs=game.values["abs"], tc=game.values["tc"], acceleration=[0.1, 0, 0], brake=0.0, speed=speed)
        graphics = SimpleNamespace(tyre_compound=compound, in_pitlane=in_pitlane, in_pits=in_pits, laps=laps)
        return SimpleNamespace(physics=physics, graphics=graphics)

    import racecoach_agent.runtime as runtime
    original = runtime.memory_text
    runtime.memory_text = lambda value: value
    try:
        agent.latest = {"t": 50.0}
        agent.game = "paused"   # pauza: żadnych naciśnięć
        for _ in range(60):
            agent.tick_car(reader(speed=0), agent.coach)
            time.sleep(.01)
        assert game.presses == []
        agent.game = "live"
        for _ in range(300):
            agent.tick_car(reader(), agent.coach)
            time.sleep(.005)
            if game.values["abs"] == 0.0 and agent.live_car.assists.state()["busy"] is None:
                break
        agent.tick_car(reader(in_pitlane=1, speed=60), agent.coach)
        agent.tick_car(reader(in_pitlane=1, in_pits=1, speed=0), agent.coach)
        agent.tick_car(reader(speed=90), agent.coach)
    finally:
        runtime.memory_text = original
    assert game.values["abs"] == 0.0 and "ABS wyłączony." in said
    assert voice.PIT_STOPPED_PHRASE in said and voice.PIT_DONE_PHRASE in said
    assert agent.coach.stint >= 2 and agent.coach.lap_mixed
    events = [e for route, body in pending_routes(store) if route.endswith("/car-events") for e in body["events"]]
    assert {e["kind"] for e in events} == {"assist", "pit"}
    assert [e["stage"] for e in events if e["kind"] == "pit"] == ["called", "pitlane", "stopped", "done"]
    assert all(e["t"] == 50.0 and e["lap_no"] == 1 for e in events)
    assert agent.live_car.state()["pit"]["result"]["tyres"] == "verified"
    agent.finish("completed", "koniec")
    assert agent.live_car is None
    close_agent(agent, store)


# --- centrala ------------------------------------------------------------------------------------------

def live_run(logged, capabilities=("ac.launch", "car.live"), car_settings=None):
    station, auth, run = prepare(logged, list(capabilities), rain=0)
    assert run.status_code == 201, run.text
    run_id = run.json()["id"]
    db = logged.app.state.db
    if car_settings:
        scenario = json.loads(db.one("SELECT scenario FROM runs WHERE id=?", (run_id,))["scenario"])
        scenario["car_settings"] = car_settings
        with db.transaction() as c:
            c.execute("UPDATE runs SET scenario=? WHERE id=?", (json.dumps(scenario), run_id))
    start(logged, station, auth, run_id)
    attempt = db.one("SELECT id FROM attempts WHERE run_id=?", (run_id,))["id"]
    beat = {"version": "0.3.0", "game": "live", "capabilities": list(capabilities), "catalog": [], "active_attempt": attempt}
    assert logged.post("/api/agent/heartbeat", headers=auth, json=beat).status_code == 200
    return station, auth, run_id, attempt


SETTINGS = {"tyres": "", "tyre_wear": 100, "fuel_rate": 100, "damage": 100, "abs": "off", "tc": "factory",
            "stability": 0, "auto_clutch": False, "tyre_blankets": False}


def test_assist_command_is_queued_for_the_running_attempt(logged):
    station, auth, run_id, attempt = live_run(logged)
    response = logged.post(f"/api/attempts/{attempt}/assist", json={"assist": "abs", "action": "down"})
    assert response.status_code == 202, response.text
    queued = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == "set_assist")
    assert queued["payload"] == {"run_id": run_id, "attempt_id": attempt, "request_id": response.json()["request_id"],
                                 "assist": "abs", "action": "down"}
    assert logged.post(f"/api/attempts/{attempt}/assist", json={"assist": "abs", "action": "max"}).status_code == 422
    audit = logged.app.state.db.one("SELECT action FROM audit WHERE action='car.assist'")
    assert audit is not None


def test_assist_refused_for_locked_assist_old_agent_and_unavailable_keys(logged):
    station, auth, run_id, attempt = live_run(logged, car_settings=SETTINGS)
    locked = logged.post(f"/api/attempts/{attempt}/assist", json={"assist": "abs", "action": "up"})
    assert locked.status_code == 409 and "wyłączony" in locked.json()["detail"]
    beat = {"version": "0.3.0", "game": "live", "capabilities": ["ac.launch", "car.live"], "catalog": [],
            "car_live": {"assists": {"available": False, "reason": "Brak cfg/controls.ini"}, "pit": {"status": "none"}}}
    logged.post("/api/agent/heartbeat", headers=auth, json=beat)
    unavailable = logged.post(f"/api/attempts/{attempt}/assist", json={"assist": "tc", "action": "up"})
    assert unavailable.status_code == 409 and "controls.ini" in unavailable.json()["detail"]
    logged.post("/api/agent/heartbeat", headers=auth, json={**beat, "capabilities": ["ac.launch"], "car_live": None})
    old = logged.post(f"/api/attempts/{attempt}/pit", json={})
    assert old.status_code == 409 and "zaktualizuj agenta" in old.json()["detail"]


def test_live_commands_need_running_online_attempt(logged):
    station, auth, run_id, attempt = live_run(logged)
    db = logged.app.state.db
    with db.transaction() as c:
        c.execute("UPDATE stations SET last_seen=? WHERE id=?", (time.time() - 60, station["id"]))
    assert "offline" in logged.post(f"/api/attempts/{attempt}/pit", json={}).json()["detail"]
    with db.transaction() as c:
        c.execute("UPDATE stations SET last_seen=? WHERE id=?", (time.time(), station["id"]))
        c.execute("UPDATE attempts SET status='completed' WHERE id=?", (attempt,))
    assert logged.post(f"/api/attempts/{attempt}/pit", json={}).status_code == 409


def test_pit_call_and_cancel_are_queued(logged):
    station, auth, run_id, attempt = live_run(logged)
    response = logged.post(f"/api/attempts/{attempt}/pit", json={"tyres": "H", "refuel": True, "note": "  stań   spokojnie "})
    assert response.status_code == 202, response.text
    assert logged.post(f"/api/attempts/{attempt}/pit", json={"tyres": "H;S"}).status_code == 422
    assert logged.post(f"/api/attempts/{attempt}/pit/cancel").status_code == 202
    commands = {c["kind"]: c["payload"] for c in logged.get("/api/agent/commands", headers=auth).json()}
    assert commands["pit_call"]["tyres"] == "H" and commands["pit_call"]["note"] == "stań spokojnie"
    assert commands["pit_call"]["id"] == response.json()["request_id"] and commands["pit_cancel"]["attempt_id"] == attempt


def test_legal_tyres_in_group_session():
    class Db:
        def all(self, query, args):
            return [{"station_id": "s1"}, {"station_id": "s2"}]
    settings = {**SETTINGS, "tyres": "SM"}
    scenario = {"mode": "multiplayer", "car_settings": settings,
                "car_settings_by_station": {"s2": {**settings, "tyres": "H"}}}
    assert legal_tyres(Db(), {"id": "r", "mode": "multiplayer"}, scenario) == ["H", "SM"]
    assert legal_tyres(Db(), {"id": "r", "mode": "individual"}, {**scenario, "mode": "individual"}) == []
    assert legal_tyres(Db(), {"id": "r", "mode": "multiplayer"}, {"mode": "multiplayer"}) == []


def test_car_events_are_stored_and_listed(logged):
    station, auth, run_id, attempt = live_run(logged)
    events = [{"kind": "assist", "assist": "abs", "state": "applied", "action": "off", "before": 2, "after": 0,
               "t": 12.5, "lap_no": 3, "stint": 1},
              {"kind": "pit", "stage": "done", "request": {"tyres": "H"}, "tyres": "verified", "compound": "H",
               "reminders": 0, "t": 99.0, "lap_no": 4, "stint": 2}]
    response = logged.post(f"/api/agent/attempts/{attempt}/car-events", headers=auth, json={"events": events})
    assert response.status_code == 200 and response.json()["stored"] == 2
    listed = logged.get(f"/api/attempts/{attempt}/car-events").json()
    assert [(e["kind"], e["assist"], e["stage"], e["lap_no"], e["stint"]) for e in listed] == \
        [("assist", "abs", "", 3, 1), ("pit", None, "done", 4, 2)]
    assert listed[0]["detail"]["after"] == 0 and listed[1]["detail"]["tyres"] == "verified"
    bad = logged.post(f"/api/agent/attempts/{attempt}/car-events", headers=auth, json={"events": [{"kind": "teleport"}]})
    assert bad.status_code == 422
    other = logged.post("/api/stations", json={"name": "Inne"}).json()
    foreign = logged.post(f"/api/agent/attempts/{attempt}/car-events", headers={"Authorization": "Bearer " + other["token"]},
                          json={"events": events})
    assert foreign.status_code == 403


def test_laps_keep_stint_and_analysis_warns_about_changed_settings(logged):
    station, auth, run_id, attempt = live_run(logged)
    lap = {"lap_no": 2, "lap": 1, "time_ms": 90000, "valid": True, "stint": 2, "mixed": True,
           "car": {"compound": "H", "abs": 0.0, "tc": 1.0}}
    assert logged.post(f"/api/agent/attempts/{attempt}/laps", headers=auth, json=lap).status_code == 200
    assert logged.post(f"/api/agent/attempts/{attempt}/laps", headers=auth,
                       json={**lap, "lap_no": 3, "lap": 2, "mixed": False}).status_code == 200
    old = {"lap_no": 1, "lap": 0, "time_ms": 91000, "valid": True}   # starszy agent: bez odcinka
    assert logged.post(f"/api/agent/attempts/{attempt}/laps", headers=auth, json=old).status_code == 200
    rows = logged.get(f"/api/attempts/{attempt}/coach").json()
    assert [(r["lap_no"], r["stint"], r["mixed"]) for r in rows] == [(1, 1, False), (2, 2, True), (3, 2, False)]
    assert rows[1]["car"] == {"compound": "H", "abs": 0.0, "tc": 1.0} and rows[0]["car"] is None
    db = logged.app.state.db
    with db.transaction() as c:
        c.execute("UPDATE laps SET car=? WHERE attempt_id=? AND lap_no=1", (json.dumps({"compound": "SM", "abs": 2.0, "tc": 1.0}), attempt))
    assert lap_warnings(db, attempt, 2, attempt, 2) == []
    mixed = lap_warnings(db, attempt, 1, attempt, 2)
    assert mixed == ["Analizowane okrążenie: w jego trakcie zmieniły się ustawienia auta (pit stop, opony albo ABS/TC)"]
    different = lap_warnings(db, attempt, 2, attempt, 0)
    assert different == ["Okrążenia na różnych ustawieniach auta: opony H, ABS 0, TC 1 wobec opony SM, ABS 2, TC 1"]
    assert lap_warnings(db, attempt, 7, attempt, 8) == []


def test_analysis_endpoint_includes_lap_warnings(logged):
    seed(logged.app.state.db)
    db = logged.app.state.db
    with db.transaction() as c:
        c.execute("UPDATE laps SET stint=2,mixed=1,car=? WHERE attempt_id='seed-attempt-1' AND lap=1",
                  (json.dumps({"compound": "H", "abs": 0.0, "tc": 1.0}),))
        c.execute("UPDATE laps SET car=? WHERE attempt_id='seed-attempt-0' AND lap=1",
                  (json.dumps({"compound": "SM", "abs": 2.0, "tc": 1.0}),))
    response = logged.get("/api/attempts/seed-attempt-1/analysis?reference_id=seed-attempt-0&lap=1&reference_lap=1")
    assert response.status_code == 200, response.text
    warnings = response.json()["warnings"]
    assert any(w.startswith("Analizowane okrążenie: w jego trakcie") for w in warnings)
    assert any(w.startswith("Okrążenia na różnych ustawieniach auta") for w in warnings)
    laps = logged.get("/api/attempts/seed-attempt-1/laps").json()
    assert next(l for l in laps if l["lap"] == 1)["stint"] == 2


# --- demo ----------------------------------------------------------------------------------------------

def test_demo_simulates_assists_and_pit_stop(logged):
    seed(logged.app.state.db)
    db = logged.app.state.db
    state = {"car_live": demo_car_state()}
    job = {"attempt_id": "seed-attempt-0"}
    cmd = {"kind": "set_assist"}
    assert demo_command(db, state, job, cmd, {"attempt_id": "seed-attempt-0", "assist": "abs", "action": "off"})["simulated"]
    assert state["car_live"]["assists"]["values"]["abs"] == 0.0
    demo_command(db, state, job, cmd, {"attempt_id": "seed-attempt-0", "assist": "abs", "action": "down"})
    assert state["car_live"]["assists"]["results"]["abs"]["state"] == "limit"
    demo_command(db, state, job, {"kind": "pit_call"}, {"attempt_id": "seed-attempt-0", "tyres": "H"})
    assert state["car_live"]["pit"]["status"] == "called"
    job["pit_at"] -= 10
    demo_pit_progress(db, state, job)
    assert state["car_live"]["pit"]["status"] == "done" and state["car_live"]["compound"] == "H"
    stages = [r["stage"] for r in db.all("SELECT stage FROM car_events WHERE kind='pit' ORDER BY created")]
    assert stages == ["called", "pitlane", "service", "serviced", "done"]
    assert state["car_live"]["pit"]["request"]["auto"] is True
    assert demo_command(db, state, job, {"kind": "pit_cancel"}, {"attempt_id": "seed-attempt-0"})["cancelled"] is False


@pytest.mark.skipif(sys.platform != "win32", reason="SendInput tylko w Windows")
def test_key_sender_structures_match_windows_abi():
    import ctypes
    import os
    sender = lc.KeySender(os.getpid())
    # INPUT w Windows: 28 B (32-bit) albo 40 B (64-bit); zły rozmiar = SendInput odrzuca każde naciśnięcie.
    assert ctypes.sizeof(sender.INPUT) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
    assert isinstance(sender.focused(), bool)   # bez naciskania klawiszy



# --- automatyczna zmiana opon w boksie -------------------------------------------------------------------

TYRES_INI = """[HEADER]
VERSION=10

[FRONT]
NAME=Semislicks ; komentarz
SHORT_NAME=SM

[REAR]
NAME=Semislicks
SHORT_NAME=SM

[FRONT_1]
NAME=Hard
SHORT_NAME=H

[REAR_1]
NAME=Hard
SHORT_NAME=H

[FRONT_2]
NAME=Medium
SHORT_NAME=M
"""


def test_compounds_from_unpacked_tyres_ini_and_learned_cache(tmp_path):
    game, data = tmp_path / "game", tmp_path / "data"
    assert lc.read_compounds(game, "car_x") == []
    cache = lc.CompoundCache(data)
    cache.learn("car_x", 1, "Hard (H)")
    cache.learn("car_x", 0, "")          # pusty odczyt nic nie zapisuje
    assert lc.compounds_for(game, data, "car_x") == [{"index": 1, "name": "Hard (H)", "short": "H"}]
    folder = game / "content/cars/car_x/data"
    folder.mkdir(parents=True)
    (folder / "tyres.ini").write_text(TYRES_INI, encoding="utf-8")
    compounds = lc.compounds_for(game, data, "car_x")
    assert compounds == [{"index": 0, "name": "Semislicks", "short": "SM"}, {"index": 1, "name": "Hard", "short": "H"},
                         {"index": 2, "name": "Medium", "short": "M"}]
    assert lc.match_compound(compounds, "h") == 1 and lc.match_compound(compounds, "Medium") == 2
    assert lc.match_compound(compounds, "S") is None and lc.match_compound(compounds, "") is None
    assert lc.match_compound([{"index": 3, "name": "Soft (S)", "short": "Soft (S)"}], "S") == 3


def test_setup_file_written_and_restored(tmp_path):
    documents, data = tmp_path / "docs", tmp_path / "data"
    setup = lc.SetupFile(documents, data)
    path = setup.path("car_x")
    path.parent.mkdir(parents=True)
    path.write_text("[TYRES]\nVALUE=0\n", encoding="utf-8")   # plik o tej nazwie już był
    setup.write("car_x", {"TYRES": 2, "FUEL": 31.6})
    assert path.read_text(encoding="utf-8") == "[TYRES]\nVALUE=2\n\n[FUEL]\nVALUE=32\n\n"
    assert setup.race_keys("car_x") == {"SETUP": "generic/racecoach_pit.ini", "_EXT_SETUP_FILENAME": str(path)}
    setup.write("car_x", {"TYRES": 1})       # druga zmiana w tej samej sesji: kopia oryginału zostaje
    assert setup.pending_restore()
    setup.restore()
    assert path.read_text(encoding="utf-8") == "[TYRES]\nVALUE=0\n" and not setup.pending_restore()
    setup.write("car_y", {"TYRES": 1})
    setup.restore()
    assert not setup.path("car_y").exists()


class FakeMemory:
    """Pamięć gry: po przeładowaniu nowe pakiety, stan „jazda” i mieszanka z setupu."""

    def __init__(self, compound):
        self.packet, self.status, self.compound = 500, 2, compound
        self.maps = [SimpleNamespace(read=lambda: SimpleNamespace(packet_id=self.packet)),
                     SimpleNamespace(read=lambda: SimpleNamespace(status=self.status))]

    def reader(self):
        memory = self

        class Reader:
            maps = memory.maps

            def connect(self):
                pass

            def identity(self):
                return {"track_id": "monza", "layout": "", "car": "car_x"}

            def car_state(self):
                return {"tyre_compound": memory.compound}

            def close(self):
                pass
        return Reader()


def test_launcher_relaunch_writes_setup_and_waits_for_fresh_game(tmp_path, monkeypatch):
    from racecoach_agent import launcher as launcher_module
    documents = tmp_path / "docs"
    (documents / "cfg").mkdir(parents=True)
    (tmp_path / "game").mkdir()
    memory = FakeMemory("Semislicks (SM)")
    monkeypatch.setattr(launcher_module, "ACReader", memory.reader)
    started = []

    class Process:
        pid = 4321

        def __init__(self, *args, **kw):
            started.append(args)
            # Stara pamięć jeszcze przez chwilę, potem gra wczytana z setupem.
            memory.status, memory.compound = 0, "Semislicks (SM)"

        def poll(self):
            return None

    monkeypatch.setattr(launcher_module.subprocess, "Popen", Process)
    launcher = launcher_module.Launcher(tmp_path / "game", documents, tmp_path / "data")
    scenario = {"track_id": "monza", "layout": "", "car": "car_x", "duration": 15, "mode": "individual",
                "conditions": {"weather": "3_clear", "air_temp": 22, "road_temp": 29, "grip": 1, "time": "13:00"}}
    ticks = []

    def sleep(_):
        ticks.append(1)
        if len(ticks) == 2:
            memory.packet, memory.status, memory.compound = 7, 2, "Hard (H)"
    monkeypatch.setattr(launcher_module.time, "sleep", sleep)
    state = launcher.relaunch(scenario, "Anna", {"TYRES": 1, "FUEL": 20}, pause=0)
    assert state["tyre_compound"] == "Hard (H)" and len(started) == 1 and launcher.process.pid == 4321
    race = (documents / "cfg/race.ini").read_text(encoding="utf-8")
    assert "SETUP=generic/racecoach_pit.ini" in race and "_EXT_SETUP_FILENAME=" in race and "SPAWN_SET=PIT" in race
    assert launcher.setup.path("car_x").read_text(encoding="utf-8").startswith("[TYRES]\nVALUE=1")
    monkeypatch.setattr(launcher_module, "game_running", lambda: False)
    launcher.restore()
    assert not launcher.setup.path("car_x").exists()


def test_assists_reapplied_after_reload():
    game, clock = Game({"abs": 2.0, "tc": 1.0}), Clock()
    ctl = controller(game, clock)
    ctl.request("abs", "off")
    ctl.request("tc", "up")
    run(ctl, game, clock, 8)
    assert ctl.state()["expected"] == {"abs": 0.0, "tc": 2.0}
    game.values = {"abs": 2.0, "tc": 1.0}     # gra wczytana ponownie: poziomy fabryczne auta
    ctl.reapply()
    run(ctl, game, clock, 8)
    assert game.values == {"abs": 0.0, "tc": 2.0} and ctl.state()["manual"] == {}
    assert ctl.state()["results"]["abs"]["state"] == "applied"
    with pytest.raises(RuntimeError):
        ctl.request("abs", "to")   # „do poziomu” tylko wewnętrznie, nie z panelu


def test_pit_call_with_automatic_service():
    pit = lc.PitCall()
    pit.call({"tyres": "H", "auto": True, "tyre_index": 1})
    pit.update(True, False, 50, laps=2)
    assert pit.update(True, True, 0, laps=2) == ["service"] and pit.state()["status"] == "service"
    assert not pit.cancel()                       # w trakcie przeładowania nie da się odwołać
    assert pit.update(False, False, 0, laps=0) == []   # stara pamięć gry w czasie przeładowania
    pit.serviced("Hard (H)")
    assert pit.state()["status"] == "stopped"
    assert pit.update(False, False, 60, laps=0, compound="Hard (H)") == ["done"]
    assert pit.state()["result"]["tyres"] == "verified"
    assert [e["stage"] for e in pit.take_events()] == ["called", "pitlane", "service", "serviced", "done"]
    broken = lc.PitCall()
    broken.call({"tyres": "H", "auto": True})
    broken.update(True, True, 0, laps=0)
    broken.failed("Gra zakończyła się podczas przeładowania")
    assert broken.state()["status"] == "failed" and broken.state()["result"]["tyres"] == "failed"


def test_auto_pit_voice_and_message():
    request = {"tyres": "H", "refuel": True, "auto": True}
    assert lc.pit_message(request) == "ZJEDŹ DO BOKSU I STAŃ: opony H, tankowanie do pełna – zrobi to agent"
    assert voice.pit_phrase(request) == ("Zapraszamy do boksu na tym okrążeniu. Zatrzymaj się na swoim stanowisku, "
                                         "resztą zajmiemy się my. Założymy opony H i zatankujemy do pełna.")
    assert voice.PIT_SERVICE_PHRASE in voice.session_phrases()


def make_service_agent(tmp_path, relaunch):
    agent, store = make_agent(tmp_path)

    class Launcher:
        data_dir = tmp_path / "data"
        process = SimpleNamespace(pid=99, poll=lambda: None)

        def stop(self):
            pass
    launcher = Launcher()
    launcher.relaunch = relaunch
    agent.launcher = launcher
    agent.active["scenario"] = {"car": "car_x", "track_id": "monza", "layout": ""}
    game = Game({"abs": 2.0, "tc": 1.0})
    sender = SimpleNamespace(pid=1)
    compounds = [{"index": 0, "name": "Semislicks", "short": "SM"}, {"index": 1, "name": "Hard", "short": "H"}]
    agent.live_car = lc.LiveCar(lc.AssistController(dict(lc.DEFAULT_KEYS), game.press, lambda: True),
                                compounds=compounds, sender=sender)
    agent.live_car.fuel, agent.live_car.max_fuel = 18.4, 60.0
    return agent, store, game, sender


def test_agent_plans_automatic_or_manual_pit_service(tmp_path):
    agent, store, _, _ = make_service_agent(tmp_path, lambda *a: {})
    live = agent.live_car
    assert agent.plan_pit(live, {"tyres": "h"}) | {} == {"tyres": "h", "auto": True, "tyre_index": 1, "manual_reason": ""}
    unknown = agent.plan_pit(live, {"tyres": "S"})
    assert unknown["auto"] is False and "z gry: SM, H" in unknown["manual_reason"]
    assert agent.plan_pit(live, {"refuel": True})["auto"] is True
    assert agent.plan_pit(live, {"note": "tylko postój"})["auto"] is False
    close_agent(agent, store)


def test_agent_services_pit_by_reloading_game(tmp_path):
    calls = []

    def relaunch(scenario, driver, values):
        calls.append((driver, values))
        return {"tyre_compound": "Hard (H)"}
    agent, store, game, sender = make_service_agent(tmp_path, relaunch)
    said = []
    agent.speaker.say = lambda text, ttl=None, key=None, always=False: said.append(text)
    agent.live_car.assists.expected["abs"] = 0.0
    agent.execute(command("pit_call", tyres="H", refuel=True, repair=False, note=""))
    assert agent.live_car.pit.state()["request"]["auto"] is True
    assert agent.coach.message["text"] == "ZJEDŹ DO BOKSU I STAŃ: opony H, tankowanie do pełna – zrobi to agent"

    def reader(in_pitlane=0, in_pits=0, speed=0.0):
        physics = SimpleNamespace(abs=game.values["abs"], tc=game.values["tc"], acceleration=[0, 0, 0], brake=0.0,
                                  speed=speed, fuel=18.4)
        graphics = SimpleNamespace(tyre_compound="Semislicks (SM)", in_pitlane=in_pitlane, in_pits=in_pits, laps=1)
        return SimpleNamespace(physics=physics, graphics=graphics)
    import threading as threading_module
    import racecoach_agent.runtime as runtime
    original = runtime.memory_text
    runtime.memory_text = lambda value: value
    try:
        agent.tick_car(reader(in_pitlane=1, speed=50), agent.coach)
        agent.tick_car(reader(in_pitlane=1, in_pits=1, speed=0), agent.coach)
        for thread in threading_module.enumerate():
            if thread.name == "pit-service":
                thread.join(timeout=5)
    finally:
        runtime.memory_text = original
    assert calls == [("Kursant RaceCoach", {"TYRES": 1, "FUEL": 60.0})]
    assert sender.pid == 99 and not agent.restarting
    assert agent.live_car.pit.state()["status"] == "stopped" and voice.PIT_SERVICED_PHRASE in said
    assert voice.PIT_SERVICE_PHRASE in said and agent.live_car.assists.state()["queued"] == ["abs"]
    assert lc.CompoundCache(tmp_path / "data").known("car_x") == [{"index": 1, "name": "Hard (H)", "short": "H"}]
    close_agent(agent, store)


def test_agent_reports_failed_reload(tmp_path):
    def relaunch(*args):
        raise RuntimeError("Gra zakończyła się podczas przeładowania w boksie")
    agent, store, _, _ = make_service_agent(tmp_path, relaunch)
    live = agent.live_car
    live.pit.call({"tyres": "H", "auto": True, "tyre_index": 1})
    live.pit.update(True, True, 0, laps=1)
    agent.service_pit(live, agent.coach, live.pit.request)
    assert live.pit.state()["status"] == "failed" and "przeładowania" in live.pit.state()["result"]["reason"]
    assert not agent.restarting and "nieudana" in agent.coach.message["text"]
    close_agent(agent, store)


def test_pit_call_rejects_compound_unknown_for_the_car(logged):
    station, auth, run_id, attempt = live_run(logged)
    beat = {"version": "0.3.0", "game": "live", "capabilities": ["ac.launch", "car.live"], "catalog": [],
            "car_live": {"assists": {"available": True}, "pit": {"status": "none"},
                         "compounds": [{"short": "SM", "name": "Semislicks"}, {"short": "H", "name": "Hard"}]}}
    logged.post("/api/agent/heartbeat", headers=auth, json=beat)
    wrong = logged.post(f"/api/attempts/{attempt}/pit", json={"tyres": "S"})
    assert wrong.status_code == 422 and "SM, H" in wrong.json()["detail"]
    assert logged.post(f"/api/attempts/{attempt}/pit", json={"tyres": "h"}).status_code == 202
