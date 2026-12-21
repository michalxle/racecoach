"""Koniec jazdy: zegar sesji, potwierdzenie z gry, przyciski sesji w sterowaniu i polski głos."""
import json
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
import racecoach_agent.runtime as runtime
from racecoach_agent import voice
from racecoach_agent.controls_profile import export_ini, import_profile, parse_ini
from racecoach_agent.overlay.files import AppFiles
from racecoach_agent.ride_clock import RideClock
from tests.test_live_car import close_agent, make_agent, pending_routes


class Drive:
    def __init__(self, minutes):
        self.now = 0.0
        self.clock = RideClock(minutes, lambda: self.now)

    def go(self, seconds, driving=True, speed=100, lap=0, pits=False, best=None):
        said = []
        for _ in range(int(seconds * 2)):
            self.now += .5
            said.append(self.clock.update(driving, speed, lap, pits, best))
        return [s for s in said if s]


def test_clock_counts_only_driving_and_lets_the_lap_finish():
    d = Drive(5)
    assert d.go(600, speed=0) == []                       # siedzi w boksie przed wyjazdem
    assert d.go(235) == [] and d.go(3600, driving=False) == []   # pauza nie zabiera czasu
    assert d.go(10) == ["minute"] and d.go(50) == []
    assert d.go(10, lap=2) == ["over"]
    assert d.go(60, lap=2) == []
    assert d.go(1, lap=3)[0] == "end"


def test_clock_does_not_wait_forever():
    d = Drive(1)
    assert d.go(61) == ["over"]                           # krótka sesja bez osobnej zapowiedzi minuty
    assert d.go(290) == [] and d.go(15)[0] == "end"
    long = Drive(1)
    long.go(61)
    assert long.go(500, best=540_000) == [] and long.go(210, best=540_000)[0] == "end"
    box = Drive(1)
    box.go(61)
    assert box.go(1, speed=0, pits=True)[0] == "end"


def ride(tmp_path, monkeypatch, scenario, on_read, drove=True):
    """Pętla odczytu na podstawionej grze; zwraca (wpis zakończenia próby, czy agent zamknął grę)."""
    agent, store = make_agent(tmp_path)
    agent.active = {"attempt_id": "attempt", "config": {}, "scenario": scenario}
    agent.drove = drove
    agent.app_files = AppFiles(tmp_path, tmp_path)
    agent.app_files.folder.mkdir(parents=True)
    stopped = []
    agent.launcher = SimpleNamespace(process=SimpleNamespace(poll=lambda: state.get("exit")), stop=lambda: stopped.append(True),
                                     restore=lambda: None, assist_keys=None, controls_error="")
    agent.speaker.say = lambda text, **_: None
    state = {"n": 0}

    class Reader:
        physics = graphics = None
        segment = lap_offset = 0
        def read(self):
            state["n"] += 1
            on_read(agent, state)
            return None, "paused"
        def close(self): pass
    monkeypatch.setattr(runtime, "ACReader", Reader)
    agent.record_stop.clear()
    limit = time.monotonic() + 10
    original = agent.store.size
    def size():
        assert time.monotonic() < limit, "pętla się nie skończyła"
        return original()
    agent.store.size = size
    agent.record()
    finish = next(body for route, body in pending_routes(store) if route.endswith("/finish"))
    closed = bool(stopped)      # zamknięcie agenta niżej też zatrzymuje grę
    close_agent(agent, store)
    return finish, closed


def ask(agent, state):
    if state["n"] == 3:
        (agent.app_files.folder / "session_request.json").write_text(json.dumps({"action": "finish"}), encoding="utf-8")
    if state["n"] == 150:
        state["exit"] = 0


def test_confirmed_question_in_the_game_ends_the_ride(tmp_path, monkeypatch):
    finish, closed = ride(tmp_path, monkeypatch, {"mode": "individual", "duration": 15}, ask)
    assert (finish["status"], finish["note"], closed) == ("completed", "Zakończone przez kursanta", True)


def test_group_ride_ignores_the_question_and_unstarted_ride_is_not_completed(tmp_path, monkeypatch):
    finish, closed = ride(tmp_path, monkeypatch, {"mode": "multiplayer", "duration": 15}, ask)
    assert (finish["status"], finish["note"], closed) == ("completed", "Gra zakończona", False)


def test_game_closed_before_driving_is_interrupted(tmp_path, monkeypatch):
    finish, _ = ride(tmp_path, monkeypatch, {"mode": "individual", "duration": 15}, lambda a, s: s.update(exit=0), drove=False)
    assert (finish["status"], finish["note"]) == ("interrupted", "Zakończono przed wyjazdem na tor")


def test_game_gets_the_ride_rules_for_session_buttons(tmp_path):
    agent, store = make_agent(tmp_path)
    agent.active["scenario"] = {"mode": "individual", "race_laps": 5}
    assert agent.overlay_state()["ride"] == {"group": False, "race": True, "waiting": False}
    files = AppFiles(tmp_path, tmp_path)
    files.update(agent.overlay_state(), None, False)
    assert json.loads((files.folder / "overlay.json").read_text(encoding="utf-8"))["ride"]["race"] is True
    agent.coach = None
    assert agent.overlay_state().get("ride") is None
    close_agent(agent, store)


def test_session_buttons_travel_through_the_profile():
    text = "[CONTROLLERS]\nCON0=Baza\nPGUID0={AAA}\n[RACECOACH_PAUSE]\nJOY=0\nBUTTON=7\nKEY=0x50\n"
    profile = import_profile(text)
    assert profile["sections"]["RACECOACH_PAUSE"]["JOY"] == "{AAA}"
    out = parse_ini(export_ini(profile, [{"index": 0, "name": "Pad", "product_guid": "{C}"}, {"index": 1, "name": "Baza", "product_guid": "{AAA}"}]))
    assert (out["RACECOACH_PAUSE"]["JOY"], out["RACECOACH_PAUSE"]["BUTTON"], out["RACECOACH_FINISH"]["BUTTON"]) == ("1", "7", "-1")


def test_session_button_cannot_share_a_button(logged):
    from tests.test_extras import stations
    (first, _), _ = stations(logged, 2)
    same = {"JOY": "{AAA}", "BUTTON": "7"}
    response = logged.put(f"/api/stations/{first['id']}/controls", json={"sections": {"ACTION_HORN": same, "RACECOACH_PAUSE": same}})
    assert response.status_code == 422 and "Pauza" in response.json()["detail"]


def test_default_voice_reads_polish_only():
    assert voice.PRESETS[voice.DEFAULT_VOICE][0].startswith("pl-PL")
    phrases = voice.pack_phrases()
    assert {voice.LAST_MINUTE_PHRASE, voice.TIME_OVER_PHRASE, voice.END_PHRASE} <= set(phrases)


def test_checking_for_overlays_does_not_load_the_window_library():
    """Ładowanie PySide6 obok innego wątku zamykało cały program stanowiska."""
    code = "import sys; from racecoach_agent.overlay import window; print(window.available(), 'PySide6' in sys.modules)"
    found = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2] / "agent", capture_output=True, text=True)
    assert found.stdout.split()[1:] == ["False"], found.stderr


def test_finish_after_time_is_up_counts_as_full_ride(tmp_path, monkeypatch):
    # Czas minął, kursant dokańcza okrążenie i sam kończy jazdę: to pełna sesja („Zrealizowany”), nie wcześniejszy koniec.
    def late(agent, state):
        if state["n"] == 2:
            agent.time_up = True
        ask(agent, state)
    finish, _ = ride(tmp_path, monkeypatch, {"mode": "individual", "duration": 15}, late)
    assert (finish["status"], finish["note"]) == ("completed", "Czas sesji minął")
    agent, store = make_agent(tmp_path / "b")
    agent.time_up = True
    assert agent.full_time("") == agent.full_time("Gra zakończona") == "Czas sesji minął" and agent.full_time("Wyścig ukończony") == "Wyścig ukończony"
    close_agent(agent, store)
