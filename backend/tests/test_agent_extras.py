"""Agent: sygnał startu, kontakty z kanału CSP, komunikaty głosowe, aplikacja Lua i flaga znacznika wzorca."""
import json
import struct
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from racecoach_agent.coach.laps import LapEvent as AgentLap
from racecoach_agent.coach.session import LiveSession
from racecoach_agent.events import FORMAT, SIZE, SLOTS, EventsChannel
from racecoach_agent.overlay import files as overlay_files
from racecoach_agent.runtime import Agent
from racecoach_agent.storage import AgentStore
from racecoach_agent.voice import Speaker, lap_phrase, short_tip


def events_buffer(counter, rows):
    kind, x, z, speed, progress, lap, other = ([0] * SLOTS for _ in range(7))
    for index, row in rows.items():
        kind[index], x[index], z[index], speed[index], progress[index], lap[index], other[index] = row
    buffer = bytearray(SIZE)
    struct.pack_into(FORMAT, buffer, 0, 1, counter, *kind, *x, *z, *speed, *progress, *lap, *other)
    return buffer


def test_events_channel_reports_only_new_contacts():
    channel = EventsChannel(events_buffer(0, {}))
    assert channel.read() == []
    channel.buffer = events_buffer(2, {0: (1, 10, 20, 120, .25, 0, 3), 1: (2, 11, 21, 80, .3, 0, 0)})
    contacts = channel.read()
    assert [(c["kind"], c["lap_no"], c["x"]) for c in contacts] == [("contact_car", 1, 10.0), ("contact_wall", 1, 11.0)]
    assert channel.read() == []


def test_race_lap_counts_only_after_signal():
    session = LiveSession("attempt", race_laps=1, grid_start=True)
    session._on_lap(AgentLap(1, 90000, True, 0, ""), None, started=time.time())
    assert session.finished is False and session.take_events()[0]["race_lap"] is False
    session.arm_race(time.time() - 0.5)
    assert session.overlay_state()["race"]["waiting"] is False
    session._on_lap(AgentLap(2, 90000, True, 0, ""), None, started=time.time())
    assert session.finished is True and session.take_events()[0]["race_lap"] is True


def test_voice_phrase_is_short_instruction():
    line = {"corner": 3, "text": "Zakręt 3, strata 0,25 s – hamujesz o 12 m za wcześnie"}
    assert short_tip(line) == "Zakręt 3 – hamuj później"
    assert lap_phrase({"lines": [line]}) == "Zakręt 3 – hamuj później"
    assert lap_phrase({"insufficient": True}) is None
    spoken = []
    speaker = Speaker(runner=spoken.append)
    speaker.say("wyłączony")
    speaker.enabled = True
    speaker.say("Start za 5 sekund")
    deadline = time.time() + 2
    while not spoken and time.time() < deadline:
        time.sleep(.01)
    assert spoken == ["Start za 5 sekund"]


def test_lua_ghost_app_is_installed(tmp_path):
    overlay_files.install_apps(tmp_path)
    folder = tmp_path / "apps/lua/RaceCoachGhost"
    assert (folder / "manifest.ini").exists() and "render.circle" in (folder / "RaceCoachGhost.lua").read_text(encoding="utf-8")


def test_agent_arms_race_with_server_clock_and_queues_incidents(tmp_path):
    class Launcher:
        def stop(self): pass
    class Hardware:
        def close(self): pass
    store = AgentStore(tmp_path / "agent.sqlite3")
    agent = Agent("http://localhost", "not-a-real-token", store, Launcher(), Hardware())
    agent.coach = LiveSession("attempt", race_laps=2, grid_start=True)
    agent.active = {"attempt_id": "attempt", "config": {}, "scenario": {"ghost": False}}
    agent.clock_offset = 100.0  # zegar centrali o 100 s do przodu
    go_at = time.time() + 100 + 5
    agent.execute({"id": "c1", "kind": "race_start", "expires": time.time() + 30, "payload": {"attempt_id": "attempt", "go_at": go_at, "countdown": 5}})
    assert abs(agent.coach.race_go - (go_at - 100)) < .01
    assert 4 <= agent.overlay_state()["race"]["go_in"] <= 5 and agent.overlay_state()["ghost"] is False
    agent.latest = {"t": 12.345}
    agent.queue_incidents(agent.coach, [{"kind": "offtrack", "lap_no": 1, "progress": .2, "x": 1, "z": 2, "speed": 90, "other": ""}])
    row = store.pending()
    while row and not row["route"].endswith("/incidents"):
        store.delivered(row["id"])
        row = store.pending()
    assert json.loads(row["body"])["incidents"][0]["t"] == 12.35
    agent.client.close()
    agent.client = httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    agent.close()
    store.close()
