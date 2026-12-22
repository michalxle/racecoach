"""Delta i Czasy rysowane przez grę: wartości dla hud.lua, licznik życia i powrót do okna nad grą."""
import json
import re
import struct
import time
from pathlib import Path

from racecoach_agent.coach.session import LiveSession
from racecoach_agent.overlay import ingame
from racecoach_agent.overlay.files import AppFiles, install_apps
from racecoach_agent.runtime import Agent
from racecoach_agent.storage import AgentStore

LUA = Path(ingame.__file__).resolve().parent.parent / "luaapps/RaceCoachGhost"
STATE = {"active": True, "state": "on_track", "pb_ms": 90987, "ref": {"id": 1, "label": "najlepszy w sesji"},
         "live": {"lap_no": 3, "delta_ms": -345.5, "last_ms": 92345, "last_valid": False, "best_ms": 91234,
                  "void": {"time_ms": 90111, "reason": "wyjazd poza tor"}}}


def read(buffer):
    data = dict(zip(ingame.FIELDS, struct.unpack_from(ingame.FORMAT, buffer, 0)))
    at = ingame.TEXTS_AT
    for name, size in ingame.TEXTS:
        data[name] = bytes(buffer[at:at + size]).split(b"\0", 1)[0].decode("utf-8")
        at += size
    return data


def test_lua_layout_matches_python_channel():
    body = re.search(r"RaceCoachHud2', \[\[(.*?)\]\]", (LUA / "hud.lua").read_text(encoding="utf-8"), re.S).group(1)
    fields = re.findall(r"(int|float|char) (\w+)(?:\[(\d+)\])?;", body)
    numbers = [(kind, re.sub(r"[A-Z]", lambda m: "_" + m.group().lower(), name)) for kind, name, size in fields if not size]
    assert [name for _, name in numbers] == list(ingame.FIELDS)
    assert "<" + "".join({"int": "i", "float": "f"}[kind] for kind, _ in numbers) == ingame.FORMAT
    assert [(name, int(size)) for _, name, size in fields if size] == [*ingame.TEXTS, ("board", ingame.BOARD_SIZE)]
    assert struct.calcsize(ingame.FORMAT) == ingame.TEXTS_AT


def test_values_follow_the_overlay_page_rules():
    data = ingame.view(STATE)
    assert data["lap"] == "OKRĄŻENIE 4" and data["versus"] == "VS NAJLEPSZY W SESJI" and data["stage"] == ""
    assert data["show_delta"] and data["void_ms"] == 90111 and not data["last_valid"]
    slower = {**STATE, "live": {**STATE["live"], "void": {"time_ms": 99000, "reason": "ścięcie"}}}
    assert ingame.view(slower)["void_ms"] == 0 and ingame.view(slower)["reason"] == ""
    pits = ingame.view({**STATE, "state": "in_pit"})
    assert pits["show_time"] and not pits["show_delta"]
    assert not ingame.view({**STATE, "state": "paused"})["show_time"]
    race = {**STATE, "race": {"stage": "race", "laps": 5, "count": 5, "done": True, "waiting": False}}
    assert (ingame.view(race)["lap"], ingame.view(race)["stage"]) == ("OKRĄŻENIE 5/5", "META")
    assert ingame.view({**STATE, "race": {"stage": "qualify", "laps": 5, "waiting": True}})["lap"] == "KWALIFIKACJE"
    empty = ingame.view({})
    assert empty["lap"] == "BRAK SESJI" and not empty["active"] and empty["delta_ms"] == 0


def test_panels_follow_the_overlay_page_rules():
    empty = ingame.board({})["message"]
    assert empty["text"] == "Brak wiadomości." and empty["dim"] and "race" not in ingame.board({}) and "tips" not in ingame.board({})
    state = {"session": {"goal": "Czyste okrążenia"}, "targets": [{"text": "Trzy z rzędu", "value": "1/3", "done": False}],
             "race": {"stage": "race", "laps": 5, "count": 4, "stop": False, "table": {"position": 2, "drivers": 6, "penalty_s": 5,
                      "ahead": {"name": "Anna Żak", "gap_s": 1.26}, "behind": None}},
             "tips": {"lap_no": 3, "summary": "Strata 1.2 s.", "lines": [{"corner": 3, "text": "Zakręt 3, hamuj później."}]}}
    data = ingame.board(state, ("go", "START!"))
    assert data["message"] == {"goal": "Cel: Czyste okrążenia", "targets": [{"text": "Trzy z rzędu", "value": "1/3", "done": False}],
                               "text": "", "id": "", "dim": False}
    assert data["race"] == {"title": "WYŚCIG", "left": "OSTATNIE OKR.", "place": "2", "of": "z 6", "ahead": {"name": "Anna Żak", "gap": "1,3 s"},
                            "note": "Kary +5 s · Wymagany postój w boksie"}
    assert data["tips"]["title"] == "PO OKRĄŻENIU 3" and data["tips"]["lines"] == [{"corner": "3", "text": "hamuj później."}]
    assert data["big"] == {"kind": "go", "text": "START!"}
    qualify = ingame.board({"race": {"stage": "qualify", "left_s": 65, "stop": False, "table": None}})["race"]
    assert (qualify["left"], qualify["place"], qualify["of"], qualify["note"]) == ("1:05", "—", "", "")
    assert ingame.pit_text(None) == "" and ingame.pit_text({"status": "called", "entry_m": 320}) == "BOKS → 320 m"
    assert ingame.pit_text({"status": "called", "entry_m": 0}) == "ZJAZD DO BOKSU"
    assert ingame.pit_text({"status": "stopped", "ready": True}) == "GOTOWE – WYJEDŹ Z BOKSU"
    assert ingame.view({"focus_lost": True})["focus_lost"] and not ingame.view({"focus_lost": True, "curtain": {"eta_s": 9}})["focus_lost"]


def test_start_countdown():
    now = [10.0]
    count = ingame.Countdown(lambda: now[0])
    assert count.text(None) is None and count.text({"stage": "race"}) is None
    assert count.text({"stage": "qualify", "waiting": True}) is None
    assert count.text({"stage": "race", "waiting": True})[0] == "wait"
    assert count.text({"stage": "race", "waiting": False, "go_in": 2.1}) == ("count", "3")
    assert count.text({"stage": "race", "waiting": False, "go_in": None}) == ("go", "START!")
    now[0] += 3
    assert count.text({"stage": "race", "waiting": False, "go_in": None}) is None


def test_board_is_sent_once_and_must_fit():
    buffer = bytearray(ingame.SIZE)
    channel = ingame.HudChannel(buffer)
    long = {"targets": [{"text": "ż" * 900, "value": "1", "done": False}] * 30, "message": {"id": 1, "text": "ą" * 900}}
    channel.write(ingame.view(STATE), ingame.board(long))
    first = read(buffer)["board_id"]
    text = bytes(buffer[ingame.BOARD_AT:]).split(b"\0", 1)[0].decode("utf-8")
    assert json.loads(text) == ingame.board(long)
    channel.write(ingame.view(STATE), ingame.board(long))
    assert read(buffer)["board_id"] == first
    channel.write(ingame.view(STATE), ingame.board({}))
    assert read(buffer)["board_id"] == first + 1
    assert json.loads(bytes(buffer[ingame.BOARD_AT:]).split(b"\0", 1)[0]) == ingame.board({})


def test_channel_round_trip_keeps_the_game_counter():
    buffer, now = bytearray(ingame.SIZE), [100.0]
    channel = ingame.HudChannel(buffer, clock=lambda: now[0])
    channel.write({**ingame.view(STATE), "reason": "ż" * 90})
    data = read(buffer)
    assert data["version"] == ingame.VERSION and data["delta_ms"] == -345.5 and data["lap"] == "OKRĄŻENIE 4"
    assert data["reason"] == "ż" * 47, "przycięcie nie może przeciąć litery"
    assert not channel.drawn(), "bez gry okienka zostają w oknie nad grą"
    struct.pack_into("<i", buffer, ingame.DRAWN_AT, 7)
    assert channel.drawn()
    channel.write(ingame.view(STATE))
    after = read(buffer)
    assert after["drawn"] == 7 and after["heartbeat"] == data["heartbeat"] + 1 and after["text_id"] == data["text_id"] + 1
    now[0] += 4
    assert not channel.drawn(), "gra przestała rysować – okienka wracają do okna"
    # Licznik z poprzedniej gry w pamięci nie znaczy, że gra rysuje teraz.
    assert not ingame.HudChannel(buffer).drawn()


def test_thread_reports_widgets_and_gives_them_back():
    buffer = bytearray(ingame.SIZE)
    hud = ingame.InGameHud(lambda: STATE, lambda: ingame.HudChannel(buffer))
    hud.start()
    try:
        deadline = time.monotonic() + 5
        while not hud.widgets and time.monotonic() < deadline:
            struct.pack_into("<i", buffer, ingame.DRAWN_AT, struct.unpack_from("<i", buffer, ingame.DRAWN_AT)[0] + 1)
            time.sleep(.02)
        assert hud.widgets == ingame.WIDGETS and read(buffer)["active"] == 1
    finally:
        hud.stop()
    assert hud.widgets == ()

    def missing():
        raise OSError("brak")
    broken = ingame.InGameHud(lambda: STATE, missing)
    broken.start()
    broken.stop()
    assert broken.widgets == ()


def test_state_and_game_files_name_widgets_drawn_by_the_game(tmp_path):
    class Part:
        def stop(self): pass
        def close(self): pass
    store = AgentStore(tmp_path / "agent.sqlite3")
    agent = Agent("http://localhost", "not-a-real-token", store, Part(), Part())
    assert agent.overlay_in_game is True and agent.overlay_state()["in_game"] == []
    agent.hud.widgets = ingame.WIDGETS
    state = agent.overlay_state()
    assert state["in_game"] == list(ingame.WIDGETS)
    assert state["show_rivals"] is False
    AppFiles(tmp_path / "gra", tmp_path / "docs").update(state, None, False)
    assert json.loads((tmp_path / "gra/apps/python/RaceCoach/overlay.json").read_text(encoding="utf-8"))["in_game"] == list(ingame.WIDGETS)
    install_apps(tmp_path / "gra")
    assert all((tmp_path / "gra/apps/lua/RaceCoachGhost" / name).is_file() for name in ("hud.lua", "minimap.lua", "panels.lua"))
    # Inni kierowcy na minimapie tylko w sesji grupowej i gdy instruktor ich nie wyłączył.
    agent.coach = LiveSession("attempt")
    for scenario, shown in (({"mode": "multiplayer"}, True), ({"mode": "multiplayer", "show_rivals": False}, False), ({"mode": "individual"}, False)):
        agent.active = {"attempt_id": "attempt", "config": {}, "scenario": scenario}
        assert agent.overlay_state()["show_rivals"] is shown
    store.close()
