"""Poprawki z przeglądu: zmiana sesji w grze, kolejka offline agenta, pozycje w wyścigu na sygnał,
blokada historii pozycji, kolejka a usuwanie i archiwum scenariuszy."""
import sys
import threading
import time
from pathlib import Path

import httpx

from racecoach.extras import RaceTracker
from tests.test_extras import scenario, stations

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from racecoach_agent.coach.laps import LapTracker
from racecoach_agent.coach.session import LiveSession
from racecoach_agent.coach.snapshot import AcSnapshot
from racecoach_agent.runtime import Agent
from racecoach_agent.shared_memory import ACReader, Graphics, Physics, Static
from racecoach_agent.storage import AgentStore


class Mapping:
    def __init__(self, value): self.value = value
    def read(self): return self.value


def reader_with(p, g):
    reader = ACReader()
    reader.maps = [Mapping(p), Mapping(g), Mapping(Static())]
    return reader


def drive(reader, p, g, laps, ms_values, session=0, time_left=None):
    out = []
    for ms in ms_values:
        p.packet_id += 1
        g.status, g.laps, g.current_ms, g.session = 2, laps, ms, session
        if time_left is not None:
            g.time_left = time_left - ms
        sample, _ = reader.read()
        if sample:
            out.append(sample)
    return out


def test_server_warm_up_to_race_keeps_recording_with_rising_time_and_laps():
    for warm_laps in (2, 0):
        p, g = Physics(), Graphics()
        g.last_ms = 90000
        reader = reader_with(p, g)
        warm = drive(reader, p, g, warm_laps, range(0, 60000, 1000), session=0)
        race = drive(reader, p, g, 0, range(0, 5000, 10), session=2)
        assert reader.segment == 1 and race, warm_laps
        assert race[0]["t"] > warm[-1]["t"] and race[0]["lap"] == warm[-1]["lap"] + 1
        assert all(b["t"] >= a["t"] for a, b in zip(warm + race, (warm + race)[1:]))


def test_looping_practice_without_completed_lap_starts_new_segment():
    p, g = Physics(), Graphics()
    reader = reader_with(p, g)
    drive(reader, p, g, 0, range(0, 30000, 500), session=0, time_left=600000)
    later = drive(reader, p, g, 0, range(0, 3000, 500), session=0, time_left=900000)
    assert reader.segment == 1 and later and later[0]["lap"] == 1


def test_lap_tracker_and_race_lap_restart_with_game_session():
    session = LiveSession("a", race_laps=2, grid_start=True)
    snap = lambda laps, ms, seg, kind=0, last=0: AcSnapshot(completed_laps=laps, current_ms=ms, last_ms=last, segment=seg, session_type=kind)
    session.process(snap(0, 1000, 0))
    session.arm_race(time.time())
    time.sleep(.01)
    # Serwer przechodzi do wyścigu bez ukończonego okrążenia rozgrzewki: okrążenie zaczyna się od nowa.
    session.process(snap(0, 0, 1, kind=2))
    for _ in range(6):
        session.process(snap(1, 100, 1, kind=2, last=91000))
    event = session.take_events()[0]
    assert event["race_lap"] is True and session.race_count == 1
    tracker = LapTracker()
    tracker.update(snap(3, 1000, 0))
    laps, _ = tracker.update(snap(3, 10, 1))
    assert laps == [] and tracker._segment == 1


def test_server_race_without_signal_is_detected_by_session_type():
    session = LiveSession("a", race_laps=1, grid_start=True)
    session.process(AcSnapshot(completed_laps=0, current_ms=500, segment=0, session_type=0))
    session.process(AcSnapshot(completed_laps=0, current_ms=0, segment=1, session_type=2))
    assert session.race_go is not None


def test_undeliverable_message_does_not_block_offline_queue(tmp_path):
    class Launcher:
        def stop(self): pass
    class Hardware:
        def close(self): pass
    store = AgentStore(tmp_path / "agent.sqlite3")
    agent = Agent("http://x", "t", store, Launcher(), Hardware())
    agent.client.close()
    sent = []
    def handle(request):
        sent.append(request.url.path)
        return httpx.Response(404 if "old" in request.url.path else 200, json={})
    agent.client = httpx.Client(base_url="http://x", transport=httpx.MockTransport(handle))
    store.queue("/api/agent/attempts/old/finish", {"status": "interrupted"})
    store.queue("/api/agent/attempts/new/telemetry", {"chunk_id": "c", "samples": [{"seq": 1, "t": 0}]})
    agent.flush()
    assert sent == ["/api/agent/attempts/old/finish", "/api/agent/attempts/new/telemetry"]
    assert store.pending() is None and store.parked_count() == 1
    agent.close()
    store.close()


def test_virtual_race_distance_ignores_warm_up_laps():
    tracker = RaceTracker()
    # Anna zrobiła 3 okrążenia rozgrzewki, Piotr 1; po sygnale oboje są w środku okrążenia.
    tracker.record("anna", 3, .5, now=0)
    tracker.record("piotr", 1, .8, now=0)
    for t, (a, b) in enumerate(((.7, .95), (.95, .05), (.05, .15)), 1):
        tracker.record("anna", 3 if a > .5 else 4, a, now=t)
        tracker.record("piotr", 1 if b > .5 else 2, b, now=t)
    rows = tracker.standings([{"attempt_id": "anna", "name": "Anna"}, {"attempt_id": "piotr", "name": "Piotr"}])
    # Piotr przejechał linię sekundę wcześniej, więc prowadzi mimo mniejszej liczby okrążeń rozgrzewki.
    assert [r["name"] for r in rows] == ["Piotr", "Anna"] and rows[0]["distance"] == .15


def test_race_tracker_is_safe_under_concurrent_reads_and_writes():
    tracker = RaceTracker()
    stop, errors = False, []
    def writer():
        i = 0
        while not stop:
            tracker.record("a", 0, (i % 100) / 100, now=i)
            tracker.record("b", 0, ((i + 50) % 100) / 100, now=i)
            i += 1
    thread = threading.Thread(target=writer)
    thread.start()
    end = time.time() + 1.5
    while time.time() < end:
        try:
            tracker.standings([{"attempt_id": "a", "name": "A"}, {"attempt_id": "b", "name": "B"}])
        except RuntimeError as exc:
            errors.append(exc)
    stop = True
    thread.join()
    assert errors == []


def test_deleting_queued_scenario_removes_queue_entries(logged):
    (station, _), = stations(logged)
    exercise = scenario(logged)
    logged.post(f"/api/stations/{station['id']}/queue", json={"trainee_id": "anna", "exercise_id": exercise})
    response = logged.delete(f"/api/exercises/{exercise}")
    assert response.status_code == 200 and response.json()["archived"] is False
    listed = next(s for s in logged.get("/api/stations").json() if s["id"] == station["id"])
    assert listed["queue"] == []


def test_queue_uses_current_revision_or_refuses_archived(logged):
    (station, auth), = stations(logged)
    exercise = scenario(logged)
    db = logged.app.state.db
    logged.post(f"/api/stations/{station['id']}/queue", json={"trainee_id": "anna", "exercise_id": exercise})
    # Scenariusz z historią edytowany na nową rewizję: kolejka jedzie nową wersją.
    newer = logged.post("/api/exercises", json={"title": "Monza v2", "track_id": "monza", "car": "ks_mazda_mx5_cup"}).json()["id"]
    with db.transaction() as c:
        c.execute("UPDATE exercises SET archived=1,successor_id=? WHERE id=?", (newer, exercise))
    run = logged.post(f"/api/stations/{station['id']}/queue/next")
    assert run.status_code == 201, run.text
    assert db.one("SELECT exercise_id FROM runs WHERE id=?", (run.json()["id"],))["exercise_id"] == newer
    # Zarchiwizowany bez następcy: czytelna odmowa zamiast startu starej wersji.
    logged.post(f"/api/runs/{run.json()['id']}/stop")
    other = scenario(logged)
    with db.transaction() as c:
        c.execute("UPDATE attempts SET status='interrupted'")
        c.execute("UPDATE exercises SET archived=1 WHERE id=?", (other,))
    logged.post(f"/api/stations/{station['id']}/queue", json={"trainee_id": "piotr", "exercise_id": newer})
    with db.transaction() as c:
        c.execute("UPDATE station_queue SET exercise_id=?", (other,))
    refused = logged.post(f"/api/stations/{station['id']}/queue/next")
    assert refused.status_code == 409 and "archiwum" in refused.text


def test_race_lap_from_grid_is_analysable():
    from racecoach.telemetry import split_laps
    sample = lambda seq, t, lap, p: {"seq": seq, "t": t, "lap": lap, "progress": p, "x": 0, "z": 0, "speed": 100,
                                     "throttle": 1, "brake": 0, "steer": 0, "gear": 3, "rpm": 5000, "valid": True}
    # Auto stoi na polach za linią (0,97) w tym samym okrążeniu AC, które trwa dalej po przejechaniu linii.
    grid = [sample(i, i * .1, 5, .97 + i * .001) for i in range(10)]
    lap = [sample(10 + i, 1 + i * .1, 5, i / 200) for i in range(201)]
    result = split_laps(grid + lap)
    assert result[0]["complete"] and result[0]["points"][0]["progress"] == 0
