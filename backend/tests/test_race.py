"""Weekend wyścigowy: kwalifikacje, propozycje kar, wynik z karami i komentarz na stanowisku."""
import socket
import struct
import threading
import time

import pytest
from test_extras import ACTUAL, answer, scenario, stations
from test_group_session import RACE, config_of, server  # noqa: F401

from racecoach import server_manager as sm
from racecoach_agent import voice
from racecoach_agent.coach.race import CutWatch, RaceFeed, StopWatch
from racecoach_agent.coach.session import LiveSession
from racecoach_agent.coach.snapshot import AcSnapshot
from racecoach_agent.events import FORMAT, NAME_BYTES, NAMES_AT, SIZE, SLOTS, EventsChannel


class Clock:
    def __init__(self): self.now = 0.0
    def __call__(self): return self.now


@pytest.fixture
def shared(logged, monkeypatch):
    """Centrala z włączonym serwerem gry, który tylko zapisuje polecenia."""
    manager, sent = logged.app.state.server_manager, []
    monkeypatch.setattr(type(manager), "configured", True)
    monkeypatch.setattr(manager, "start", lambda *a, **k: {"host": "x", "port": 1, "http_port": 2, "password": ""})
    monkeypatch.setattr(manager, "race_start", lambda run_id, target=1: sent.append(target))
    monkeypatch.setattr(manager, "stop", lambda *a, **k: None)
    logged.sent = sent
    return logged


def begin(logged, people=("anna", "piotr"), **options):
    """Uruchomiony wyścig; zwraca (run_id, [(próba, nagłówki)])."""
    pair = stations(logged, len(people))
    body = {"exercise_id": scenario(logged), "mode": "multiplayer", "race_laps": 2, "grid_start": True,
            "participants": [{"trainee_id": t, "station_id": s["id"]} for t, (s, _) in zip(people, pair)], **options}
    response = logged.post("/api/runs", json=body)
    assert response.status_code == 201, response.text
    run_id = response.json()["id"]
    for _, auth in pair:
        answer(logged, auth, "prepare_session", {"verified": True})
    logged.post(f"/api/runs/{run_id}/start")
    for _, auth in pair:
        answer(logged, auth, "start_session", ACTUAL)
    ids = {a["station_id"]: a["id"] for a in logged.app.state.db.all("SELECT id,station_id FROM attempts WHERE run_id=?", (run_id,))}
    return run_id, [(ids[s["id"]], auth) for s, auth in pair]


def listed(logged, run_id):
    return next(r for r in logged.get("/api/runs").json() if r["id"] == run_id)


def lap(logged, car, number, time_ms, **extra):
    attempt, auth = car
    body = {"lap_no": number, "lap": number - 1, "time_ms": time_ms, "valid": True, "race_lap": True, "stage": "race", **extra}
    response = logged.post(f"/api/agent/attempts/{attempt}/laps", headers=auth, json=body)
    assert response.status_code == 200, response.text


def beat(logged, car, stage=None, **telemetry):
    sample = {"seq": 1, "t": 1, "lap": 0, "progress": .5, "x": 0, "z": 0, "speed": 1, "throttle": 0, "brake": 0, "steer": 0, "gear": 1, "rpm": 1}
    body = {"version": "1", "game": "live", "catalog": [], "telemetry": {**sample, **telemetry}, "coach": {"race": {"stage": stage}} if stage else None}
    response = logged.post("/api/agent/heartbeat", headers=car[1], json=body)
    assert response.status_code == 200, response.text
    return response.json()


def events(logged, car, *rows):
    response = logged.post(f"/api/agent/attempts/{car[0]}/race-events", headers=car[1], json={"events": list(rows)})
    assert response.status_code == 200, response.text


def contact(logged, car, at, other="", **extra):
    body = {"kind": "contact_car", "lap_no": 3, "x": 0, "z": 0, "other": other, "t": at % 1000, "at": at, "race_lap": 1, **extra}
    assert logged.post(f"/api/agent/attempts/{car[0]}/incidents", headers=car[1], json={"incidents": [body]}).status_code == 200


def penalties(logged, run_id):
    return listed(logged, run_id)["race"]["penalties"]


# ---------------------------------------------------------------- serwer gry i etapy

class FakeServer:
    """Port wtyczek acServer: pamięta numer sesji i polecenia zmiany."""
    def __init__(self, folder, index):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", int(config_of(folder)["SERVER"]["UDP_PLUGIN_LOCAL_PORT"])))
        self.socket.settimeout(.2)
        self.index, self.changes, self.on = index, 0, True
        self.thread = threading.Thread(target=self.loop)
        self.thread.start()

    def loop(self):
        while self.on:
            try:
                data, address = self.socket.recvfrom(64)
            except OSError:
                continue
            if data[0] == 207:
                self.index, self.changes = self.index + 1, self.changes + 1
            self.socket.sendto(bytes([50 if data[0] == 207 else 59, 4, self.index, self.index, 3]), address)

    def close(self):
        self.on = False
        self.thread.join()
        self.socket.close()


@pytest.mark.parametrize("current,target,changes", [(0, 1, 1), (1, 2, 1), (2, 2, 0), (0, 2, 2)])
def test_server_changes_session_only_when_needed(server, tmp_path, current, target, changes):  # noqa: F811
    manager = sm.ServerManager(tmp_path / "data")
    manager.start("run", {**RACE, "qualify_min": 8}, [object(), object()])
    fake = FakeServer(server, current)
    try:
        cfg = config_of(server)
        assert cfg["QUALIFY"]["TIME"] == "8" and cfg["SERVER"]["START_RULE"] == "2"
        assert [s for s in cfg.sections() if s in ("PRACTICE", "QUALIFY", "RACE")] == ["PRACTICE", "QUALIFY", "RACE"]
        manager.race_start("run", target)
        # Gdy serwer sam przeszedł do wyścigu, drugie polecenie by go zakończyło.
        assert fake.changes == changes and fake.index == target
    finally:
        fake.close()
        manager.stop("run")


def test_qualifying_then_race(shared):
    run_id, (anna, piotr) = begin(shared, qualify_min=5)
    assert listed(shared, run_id)["race"]["stage"] == "practice"
    assert shared.post(f"/api/runs/{run_id}/race/start").status_code == 409
    assert shared.post(f"/api/runs/{run_id}/qualify/start").status_code == 200
    assert shared.post(f"/api/runs/{run_id}/qualify/start").status_code == 409
    lap(shared, anna, 1, 95000, race_lap=False, stage="qualify")
    lap(shared, anna, 2, 80000, race_lap=False, stage="qualify", valid=False, facts={"tyres_out": 4})
    lap(shared, piotr, 1, 93000, race_lap=False, stage="qualify")
    lap(shared, piotr, 2, 70000, race_lap=False, stage="practice")
    race = listed(shared, run_id)["race"]
    assert [(r["name"], r["best_ms"], r["gap_ms"]) for r in race["qualifying"]] == [("Piotr Nowak", 93000, None), ("Anna Kowalska", 95000, 2000)]
    assert race["stage"] == "qualify" and race["qualify_ends"] > time.time()
    info = beat(shared, anna, "qualify")["race"]
    assert (info["position"], info["ahead"]) == (2, {"name": "Piotr Nowak", "gap_s": 2.0}) and info["behind"] is None
    assert shared.post(f"/api/runs/{run_id}/race/start").status_code == 200
    assert shared.sent == [1, 2]
    table = listed(shared, run_id)["classification"]
    assert all(r["laps"] == 0 and r["best_ms"] is None for r in table)      # kwalifikacje nie wchodzą do wyniku


def test_race_started_by_the_game_server_is_noticed(shared):
    run_id, (anna, _) = begin(shared, qualify_min=5)
    beat(shared, anna, "qualify")
    assert listed(shared, run_id)["race"]["stage"] == "qualify"
    beat(shared, anna, "race")
    started = listed(shared, run_id)["scenario"]["race_started_at"]
    beat(shared, anna, "qualify")       # drugie stanowisko zgłasza się z opóźnieniem
    assert listed(shared, run_id)["race"]["stage"] == "race" and listed(shared, run_id)["scenario"]["race_started_at"] == started
    assert shared.post(f"/api/runs/{run_id}/race/start").status_code == 409


def test_qualifying_needs_a_shared_race(logged):
    pair = stations(logged, 2)
    people = [{"trainee_id": t, "station_id": s["id"]} for t, (s, _) in zip(("anna", "piotr"), pair)]
    body = {"exercise_id": scenario(logged), "qualify_min": 5}
    for wrong in ({"mode": "multiplayer", "participants": people}, {"mode": "individual", "race_laps": 2, "participants": people[:1]}):
        assert logged.post("/api/runs", json={**body, **wrong}).status_code == 422
    virtual = logged.post("/api/runs", json={**body, "mode": "multiplayer", "race_laps": 2, "participants": people})
    assert virtual.status_code == 409 and "serwera" in virtual.json()["detail"]


# ---------------------------------------------------------------- kary

def test_penalties_change_the_result_only_after_approval(shared):
    run_id, (anna, piotr) = begin(shared)
    shared.post(f"/api/runs/{run_id}/race/start")
    cut = {"kind": "cut", "lap": 1, "at": time.time(), "progress": .4, "gain_ms": 420}
    for _ in range(2):
        events(shared, anna, cut)       # druga wysyłka z kolejki offline
    for car, times in ((anna, (90000, 90000)), (piotr, (91000, 90500))):
        for number, ms in enumerate(times, 1):
            lap(shared, car, number, ms)
    run = listed(shared, run_id)
    (proposal,) = run["race"]["penalties"]
    assert (proposal["title"], proposal["seconds"], proposal["reason"], proposal["status"]) == ("Ścięcie toru", 3, "zysk ok. 0,4 s", "proposed")
    assert run["race"]["provisional"] and run["classification"][0]["trainee_name"] == "Anna Kowalska"
    assert beat(shared, anna, "race")["race"]["penalties"] == []          # propozycji kursant nie widzi

    def result(car):
        return shared.get(f"/api/attempts/{car[0]}/summary").json()["race"]
    assert result(anna)["penalties"] == [] and result(anna)["provisional"]
    assert shared.post(f"/api/penalties/{proposal['id']}", json={"status": "approved", "seconds": 4}).status_code == 200
    table = listed(shared, run_id)["classification"]
    assert [(r["trainee_name"], r["total_ms"], r["penalty_s"], r["gap_ms"]) for r in table] == [("Piotr Nowak", 181500, 0, 0), ("Anna Kowalska", 184000, 4, 2500)]
    assert beat(shared, anna, "race")["race"]["penalty_s"] == 4 and result(anna)["position"] == 2 and not result(anna)["provisional"]
    standings = listed(shared, run_id)["standings"]
    assert [r["name"] for r in standings] == ["Piotr Nowak", "Anna Kowalska"] and standings[1]["interval_s"] == 2.5
    # Cofnięcie kary także przywraca wynik.
    shared.post(f"/api/penalties/{proposal['id']}", json={"status": "rejected"})
    assert listed(shared, run_id)["classification"][0]["trainee_name"] == "Anna Kowalska"


def test_penalty_before_the_first_lap_is_not_a_race_time(shared):
    run_id, (anna, _) = begin(shared)
    shared.post(f"/api/runs/{run_id}/race/start")
    events(shared, anna, {"kind": "jump_start", "at": time.time()})
    shared.post(f"/api/penalties/{penalties(shared, run_id)[0]['id']}", json={"status": "approved"})
    row = next(r for r in listed(shared, run_id)["classification"] if r["attempt_id"] == anna[0])
    assert (row["total_ms"], row["penalty_s"]) == (0, 10)
    lap(shared, anna, 1, 90000)
    assert next(r for r in listed(shared, run_id)["classification"] if r["attempt_id"] == anna[0])["total_ms"] == 100000


def test_laps_beat_time_with_penalties(shared):
    run_id, (anna, piotr) = begin(shared)
    shared.post(f"/api/runs/{run_id}/race/start")
    lap(shared, piotr, 1, 60000)
    for number in (1, 2):
        lap(shared, anna, number, 90000)
    assert shared.post(f"/api/runs/{run_id}/penalties", json={"attempt_id": anna[0], "seconds": 600, "reason": "Niebezpieczna jazda"}).status_code == 201
    assert listed(shared, run_id)["classification"][0]["trainee_name"] == "Anna Kowalska"
    wrong = [{"attempt_id": "obcy", "seconds": 5, "reason": "Powód"}, {"attempt_id": anna[0], "seconds": 0, "reason": "Powód"},
             {"attempt_id": anna[0], "seconds": 5, "reason": ""}, {"attempt_id": anna[0], "seconds": 5, "reason": "    "}]
    assert [shared.post(f"/api/runs/{run_id}/penalties", json=w).status_code for w in wrong] == [422] * 4


def test_both_cars_report_one_contact(shared):
    run_id, (anna, piotr) = begin(shared)
    shared.post(f"/api/runs/{run_id}/race/start")
    now = time.time()
    contact(shared, anna, now, "Piotr Nowak")
    contact(shared, piotr, now + .8, "Anna Kowalska")
    contact(shared, anna, now + 30, "Piotr Nowak")                     # drugie zderzenie tej samej pary
    contact(shared, anna, now + 60, "Piotr Nowak", race_lap=None)      # poza wyścigiem
    rows = penalties(shared, run_id)
    assert [(r["name"], r["other_name"], r["seconds"]) for r in rows] == [("Anna Kowalska", "Piotr Nowak", 5)] * 2
    assert shared.post(f"/api/penalties/{rows[0]['id']}", json={"status": "approved", "attempt_id": "obcy"}).status_code == 422
    shared.post(f"/api/penalties/{rows[0]['id']}", json={"status": "approved", "attempt_id": piotr[0]})
    assert penalties(shared, run_id)[0]["name"] == "Piotr Nowak"
    contact(shared, piotr, now + .9, "Anna Kowalska", t=999)           # spóźnione zgłoszenie po decyzji
    assert len(penalties(shared, run_id)) == 2


def test_late_contact_does_not_blame_a_random_driver(shared):
    run_id, (anna, piotr) = begin(shared)
    shared.post(f"/api/runs/{run_id}/race/start")
    beat(shared, piotr, "race", x=1, z=1)
    contact(shared, anna, time.time() - 120)
    (row,) = penalties(shared, run_id)
    assert row["other_id"] is None
    contact(shared, piotr, time.time() - 119, "Anna Kowalska")         # drugie auto zna nazwisko, więc uzupełnia zgłoszenie
    (row,) = penalties(shared, run_id)
    assert row["other_name"] == "Piotr Nowak"


@pytest.mark.parametrize("stop", [True, False])
def test_missing_required_stop_is_proposed_once(logged, stop):
    run_id, (anna, _) = begin(logged, required_stop=True)               # wyścig wirtualny, bez serwera
    logged.post(f"/api/runs/{run_id}/race/start")
    lap(logged, anna, 1, 90000, facts={"stop": stop})
    assert penalties(logged, run_id) == []
    for number in (2, 3):
        lap(logged, anna, number, 90000, facts={})
    assert [r["kind"] for r in penalties(logged, run_id)] == ([] if stop else ["no_stop"])


def test_penalties_work_after_the_race_and_disappear_with_the_ride(shared):
    run_id, (anna, piotr) = begin(shared)
    shared.post(f"/api/runs/{run_id}/race/start")
    contact(shared, anna, time.time(), "Piotr Nowak")
    for attempt, auth in (anna, piotr):
        assert shared.post(f"/api/agent/attempts/{attempt}/finish", headers=auth, json={"status": "completed"}).status_code == 200
    assert listed(shared, run_id)["status"] == "completed" and listed(shared, run_id)["race"]["provisional"]
    assert shared.post(f"/api/penalties/{penalties(shared, run_id)[0]['id']}", json={"status": "approved"}).status_code == 200
    assert shared.delete(f"/api/attempts/{piotr[0]}").status_code == 200
    assert penalties(shared, run_id)[0]["other_id"] is None
    assert shared.delete(f"/api/attempts/{anna[0]}").status_code == 200
    assert shared.app.state.db.one("SELECT COUNT(*) AS n FROM penalties")["n"] == 0


def test_other_station_cannot_report_for_the_driver(shared):
    _, (anna, piotr) = begin(shared)
    body = {"events": [{"kind": "cut", "at": 1}]}
    assert shared.post(f"/api/agent/attempts/{anna[0]}/race-events", headers=piotr[1], json=body).status_code == 403


def test_repeat_keeps_race_options(shared):
    run_id, cars = begin(shared, qualify_min=7, required_stop=True)
    for attempt, auth in cars:
        shared.post(f"/api/agent/attempts/{attempt}/finish", headers=auth, json={"status": "completed"})
    again = shared.post(f"/api/runs/{run_id}/repeat", json={"auto_start": False})
    assert again.status_code == 201, again.text
    options = listed(shared, again.json()["id"])["scenario"]
    assert options["qualify_min"] == 7 and options["required_stop"] and not options.get("race_started_at")


# ---------------------------------------------------------------- stanowisko

def cut(watch, clock, path, racing=True):
    """path: lista (czas, koła poza torem, prędkość, delta)."""
    found = []
    for at, out, speed, delta in path:
        clock.now = at
        found.append(watch.update(AcSnapshot(tyres_out=out, speed_kmh=speed, spline=.4), delta, 1, racing))
    return [f for f in found if f]


@pytest.mark.parametrize("gain,speed,expected", [(400, 120, [400]), (-300, 60, []), (100, 120, []), (None, 120, [None]), (None, 70, [])])
def test_cut_needs_a_gain(gain, speed, expected):
    clock = Clock()
    before, after = (None, None) if gain is None else (1000, 1000 - gain)
    path = [(0, 0, 120, before), (.1, 4, 120, before), (1, 4, speed, after), (1.5, 0, 120, after), (2.6, 0, 120, after)]
    assert [f["gain_ms"] for f in cut(CutWatch(clock), clock, path)] == expected
    assert cut(CutWatch(clock), clock, path, racing=False) == []


def test_touching_the_line_and_two_offs_in_a_row():
    clock = Clock()
    assert cut(CutWatch(clock), clock, [(0, 3, 120, 500), (.1, 0, 120, 0), (2, 0, 120, 0)]) == []
    path = [(0, 4, 120, 500), (.5, 4, 120, 400), (1, 0, 120, 300), (1.2, 4, 120, 300), (1.6, 0, 120, 200), (3, 0, 120, 200)]
    assert len(cut(CutWatch(clock), clock, path)) == 1                  # jedno ścięcie, choć auto wróciło na tor na chwilę


def test_stop_counts_only_after_driving():
    watch = StopWatch()
    box = AcSnapshot(in_pit=True, in_pit_lane=True, speed_kmh=0)
    watch.update(box, True)                                             # menu gry przed startem wyścigu
    assert not watch.done
    watch.update(AcSnapshot(speed_kmh=100), True)
    watch.update(AcSnapshot(in_pit_lane=True, speed_kmh=60), True)      # przejazd przez aleję
    assert not watch.done
    watch.update(box, True)
    assert watch.done and watch.take_lap() and not watch.take_lap()


def game(session, stage, segment, laps=0, ms=1000, last=0, **extra):
    session.process(AcSnapshot(completed_laps=laps, current_ms=ms, last_ms=last, segment=segment, session_type=stage, speed_kmh=100, **extra))


def test_station_follows_warm_up_qualifying_and_race():
    session = LiveSession("a", race_laps=2, grid_start=True, server=True, required_stop=True)
    game(session, 0, 0)
    assert session.stage == "practice" and not session.racing
    game(session, 1, 1, time_left_ms=300000)
    for _ in range(7):
        game(session, 1, 1, laps=1, last=91000, time_left_ms=200000)
    assert session.take_events()[0]["stage"] == "qualify" and session.race_count == 0
    game(session, 1, 1, laps=1, time_left_ms=59000)
    game(session, 1, 1, laps=1, time_left_ms=58000)
    assert session.take_notices() == ["qualify", "qualify_minute"] and session.overlay_state()["race"]["left_s"] == 58
    game(session, 2, 2)                                                 # serwer sam zaczyna wyścig
    assert session.stage == "race" and session.racing
    go = session.race_go
    session.arm_race(go + 5)                                            # spóźniony sygnał z centrali
    assert session.race_go == go
    for _ in range(7):
        game(session, 2, 2, laps=1, last=92000)
    event = session.take_events()[0]
    assert event["stage"] == "race" and event["race_lap"] and session.take_notices() == ["race", "last_lap"]
    # Przeładowanie gry w boksie zaczyna liczenie okrążeń od nowa, a wyścig, postój i licznik trwają dalej.
    session.pit_service_begin()
    session.pit_service_end()
    game(session, 2, 3, ms=500)
    assert session.racing and session.race_count == 1 and session.overlay_state()["race"]["stop"] is True
    for _ in range(7):
        game(session, 2, 3, laps=1, last=93000)
    event = session.take_events()[0]
    assert event["facts"]["stop"] and session.finished and not session.racing


def test_game_loaded_during_the_race_joins_it():
    session = LiveSession("a", race_laps=2, grid_start=True, server=True)
    game(session, 2, 0)
    assert session.stage == "practice"                                  # chwila zwłoki: pamięć po poprzedniej grze
    session._race_seen -= 3
    game(session, 2, 0)
    assert session.stage == "race" and session.racing


def test_race_without_signal_skips_the_out_lap():
    session = LiveSession("a", race_laps=2)
    session.process(AcSnapshot(in_pit=True, in_pit_lane=True))
    assert not session.racing and session.stage == "race"
    for _ in range(7):
        session.process(AcSnapshot(completed_laps=1, last_ms=99000))
    assert session.racing


def test_feed_speaks_only_when_the_place_holds():
    clock = Clock()
    feed = RaceFeed(clock)

    def at(now, position, given=()):
        clock.now = now
        return feed.receive({"attempt_id": "a", "stage": "race", "position": position, "penalties": list(given)}, "a")
    assert at(0, 3) == at(1, 2) == at(2, 3) == at(7, 3) == []
    assert at(8, 2) == at(9, 3) == at(10, 2) == []                      # wyprzedzanie w obie strony
    assert at(14.5, 2) == [("position", 2, True)] and at(15, 2) == []
    penalty = {"id": "p", "title": "Kontakt z autem", "seconds": 5}
    assert at(16, 2, [penalty]) == [("penalty", penalty)] and at(17, 2, [penalty]) == []
    assert feed.state()["position"] == 2
    clock.now = 23
    assert feed.state() is None                                         # bez połączenia nieaktualne miejsce znika
    assert feed.receive({"attempt_id": "inna"}, "a") == [] and feed.receive(None, "a") == []


def test_race_phrases():
    assert voice.position_phrase(1, True) == "Prowadzisz w wyścigu."
    assert [voice.position_phrase(n, False) for n in (2, 3, 4, 24)] == [
        "Spadek na drugie miejsce.", "Spadek na trzecie miejsce.", "Spadek na czwarte miejsce.", "Spadek na miejsce numer 24."]
    assert voice.penalty_phrase({"title": "Falstart", "seconds": 10}) == "Kara: 10 sekund. Falstart."
    assert voice.penalty_phrase({"title": "Kara instruktora", "seconds": 3, "reason": "Blokowanie"}) == "Kara: 3 sekundy. Blokowanie."
    assert voice.RACE_PHRASE in voice.pack_phrases() and voice.RACE_PHRASE not in voice.session_phrases()


def test_lua_channel_names_the_other_driver_and_reports_jump_start():
    def buffer(version, counter):
        data = bytearray(SIZE)
        kinds = [1, 4] + [0] * (SLOTS - 2)
        struct.pack_into(FORMAT, data, 0, version, counter, *kinds, *([0.0] * SLOTS * 4), *([0] * SLOTS * 2))
        name = "Michał Żak".encode()
        data[NAMES_AT:NAMES_AT + len(name)] = name
        return data
    assert NAMES_AT + SLOTS * NAME_BYTES + 12 == SIZE                    # na końcu kara nałożona przez grę
    for version, name in ((2, "Michał Żak"), (1, "")):                  # wersja 1: starsza aplikacja w grze
        channel = EventsChannel(buffer(version, 0))
        channel.read()
        channel.buffer = buffer(version, 2)
        assert [(e["kind"], e["other"]) for e in channel.read()] == [("contact_car", name), ("jump_start", "")]


def test_old_database_gets_penalties_and_stage(tmp_path):
    from racecoach.db import Database
    db = Database(tmp_path / "old.sqlite3")
    db.connection.executescript("DROP TABLE penalties; ALTER TABLE laps DROP COLUMN stage; PRAGMA user_version=13;")
    db.close()
    db = Database(tmp_path / "old.sqlite3")
    assert db.all("SELECT * FROM penalties") == [] and db.all("SELECT stage FROM laps") == []
    db.close()


def test_demo_shows_the_whole_weekend(tmp_path, monkeypatch):
    """Bez gry: rozgrzewka, kwalifikacje, wyścig, propozycje kar i meta na stanowiskach demonstracyjnych."""
    import asyncio

    from fastapi.testclient import TestClient

    from racecoach import demo
    from racecoach.app import create_app
    real_sleep = asyncio.sleep
    monkeypatch.setattr(demo.asyncio, "sleep", lambda _: real_sleep(.001))
    monkeypatch.setattr(demo, "demo_lap", lambda *a, _lap=demo.demo_lap, **k: _lap(*a, **{**k, "n": 60}))
    with TestClient(create_app(tmp_path, demo=True)) as client:
        assert client.post("/api/auth/login", json=client.get("/api/meta").json()["demo_login"]).status_code == 200
        people = [{"trainee_id": "anna", "station_id": "demo-01"}, {"trainee_id": "piotr", "station_id": "demo-02"}]
        created = client.post("/api/runs", json={"exercise_id": "group", "mode": "multiplayer", "race_laps": 2, "qualify_min": 2,
                                                 "required_stop": True, "auto_start": True, "participants": people})
        assert created.status_code == 201, created.text
        run_id = created.json()["id"]

        def wait(ready):
            for _ in range(400):
                run = listed(client, run_id)
                if ready(run):
                    return run
                time.sleep(.02)
            raise AssertionError(run["status"] + " " + str(run["race"]))
        wait(lambda r: r["status"] == "running")
        assert client.post(f"/api/runs/{run_id}/qualify/start").status_code == 200
        wait(lambda r: all(q["best_ms"] for q in r["race"]["qualifying"]))
        assert client.post(f"/api/runs/{run_id}/race/start").status_code == 200
        run = wait(lambda r: r["status"] == "completed")
        assert all(r["finished"] and r["laps"] == 2 for r in run["classification"])
        assert sorted(p["kind"] for p in run["race"]["penalties"]) == ["contact", "cut", "no_stop", "no_stop"]
