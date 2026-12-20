"""Kalendarz zajęć z zapisami i poczekalnią, widok sali i rozmowa z instruktorem."""
import base64
import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from racecoach import intercom as central
from racecoach.security import password_hash
from tests.test_station_controls import place  # noqa: F401


@pytest.fixture
def school(place):
    exercise = place.c.post("/api/exercises", json={"title": "Monza", "track_id": "monza", "car": "ks_mazda_mx5_cup"}).json()["id"]
    place.body = lambda **more: {"title": "Wtorkowy trening", "mode": "individual", "starts": time.time() + 3600, "duration": 60,
                                 "exercise_ids": [exercise], "capacity": 2, **more}
    place.exercise = exercise

    def create(**more):
        made = place.c.post("/api/classes", json=place.body(**more))
        assert made.status_code == 201, made.text
        return made.json()["id"]
    place.create = create
    place.one = lambda i: next(x for x in place.c.get("/api/classes").json() if x["id"] == i)
    place.person = {}
    with place.db.transaction() as c:
        for who in ("ola", "jan"):
            c.execute("INSERT INTO users VALUES (?,?,?,?,?,?)", (who, f"{who}@local", who.title() + " Testowa", "trainee", password_hash("haslo-kursanta"), time.time()))
            c.execute("INSERT INTO trainees VALUES (?,'')", (who,))
    for who in ("anna", "piotr", "ola"):
        place.person[who] = TestClient(place.c.app)
        email = place.db.one("SELECT email FROM users WHERE id=?", (who,))["email"]
        assert place.person[who].post("/api/auth/login", json={"email": email, "password": "haslo-kursanta"}).status_code == 200
    return place


def test_sign_up_waiting_list_and_automatic_promotion(school):
    row = school.create(open_signup=True, trainee_ids=["jan"])
    places = {who: school.person[who].post(f"/api/classes/{row}/signup").json()["reserve"] for who in ("anna", "piotr", "ola")}
    assert places == {"anna": 0, "piotr": 1, "ola": 2}
    assert school.person["anna"].post(f"/api/classes/{row}/signup").status_code == 409
    (mine,) = school.person["ola"].get("/api/classes/open").json()
    assert (mine["taken"], mine["waiting"], mine["reserve"], mine["mine"]) == (2, 2, 2, True) and "members" not in mine
    assert school.person["anna"].delete(f"/api/classes/{row}/signup").status_code == 200
    assert [(m["trainee_id"], m["reserve"]) for m in school.one(row)["members"]] == [("jan", 0), ("piotr", 0), ("ola", 1)]
    assert school.c.put(f"/api/classes/{row}", json=school.body(open_signup=True, capacity=3)).status_code == 200
    assert school.one(row)["members"][2]["reserve"] == 0
    # Dwa zajęcia naraz się wykluczają, następne po nich już nie.
    other = school.create(open_signup=True)
    assert "masz już zajęcia" in school.person["ola"].post(f"/api/classes/{other}/signup").json()["detail"]
    later = school.create(open_signup=True, starts=time.time() + 7300)
    assert school.person["ola"].post(f"/api/classes/{later}/signup").status_code == 201


def test_closed_and_cancelled_classes(school):
    row = school.create(trainee_ids=["anna"])
    assert school.person["piotr"].get("/api/classes/open").json() == []
    assert school.person["piotr"].post(f"/api/classes/{row}/signup").status_code == 409
    assert school.person["piotr"].get("/api/classes").status_code == 403
    assert school.c.delete(f"/api/classes/{row}").json()["cancelled"] is True
    assert school.person["anna"].get("/api/classes/open").json()[0]["status"] == "cancelled"
    assert school.c.delete(f"/api/classes/{row}").json()["cancelled"] is False
    assert school.c.get("/api/classes").json() == []
    assert school.c.post("/api/classes", json=school.body(trainee_ids=["anna", "ola", "jan"])).status_code == 422


def test_waiting_room_admits_only_the_assigned_person(school):
    row = school.create(trainee_ids=["anna", "piotr"])
    seat = lambda who, station: school.c.put(f"/api/classes/{row}/seats", json={"trainee_id": who, "station_id": station})
    assert school.c.post(f"/api/classes/{row}/room", json={"open": True}).status_code == 409            # nikt nie ma stanowiska
    assert seat("anna", school.id).status_code == 200 and seat("piotr", school.other).status_code == 200
    school.login("ola")
    assert school.data()["seat"] is None and school.data()["user"]["id"] == "ola"
    assert school.c.post(f"/api/classes/{row}/room", json={"open": True}).status_code == 200
    data = school.data()
    assert data["user"] is None and data["seat"]["title"] == "Wtorkowy trening" and set(data["seat"]) == {"nickname", "title", "starts"}
    assert school.login("piotr").status_code == 403
    enter = lambda password: school.screen.post("/api/agent/station/seat", json={"password": password})
    assert enter("zle").status_code == 401 and enter("haslo-kursanta").status_code == 200
    assert school.data()["user"]["id"] == "anna"
    # Zamiana stanowisk w otwartej poczekalni wylogowuje poprzednią osobę.
    assert seat("piotr", school.id).status_code == 200
    assert school.data()["user"] is None and [m["station_id"] for m in school.one(row)["members"]] == [None, school.id]
    assert school.person["anna"].delete(f"/api/classes/{row}/signup").status_code == 409
    assert school.c.post(f"/api/classes/{row}/finish").status_code == 200
    assert school.data()["seat"] is None and enter("haslo-kursanta").status_code == 409


def test_class_starts_rides_on_the_assigned_stations(school):
    row = school.create(trainee_ids=["anna", "piotr"])
    school.state()
    start = lambda: school.c.post(f"/api/classes/{row}/start", json={"exercise_id": school.exercise})
    assert start().status_code == 409
    for who, station in (("anna", school.id), ("piotr", school.other)):
        school.c.put(f"/api/classes/{row}/seats", json={"trainee_id": who, "station_id": station})
    school.db.connection.execute("UPDATE stations SET last_seen=0 WHERE id=?", (school.other,))
    result = start()
    assert result.status_code == 201, result.text
    assert result.json()["started"] == 1 and "offline" in result.json()["problems"][0]
    assert school.db.one("SELECT trainee_id FROM attempts WHERE station_id=? AND status='preparing'", (school.id,))["trainee_id"] == "anna"
    # W trakcie jazdy nie można po cichu przekazać stanowiska komuś innemu.
    school.login("anna")
    school.c.post(f"/api/classes/{row}/room", json={"open": True})
    assert school.c.put(f"/api/classes/{row}/seats", json={"trainee_id": "piotr", "station_id": school.id}).status_code == 409


def test_deleting_trainee_and_station_cleans_the_classes(school):
    row = school.create(trainee_ids=["ola", "jan"])
    school.c.put(f"/api/classes/{row}/seats", json={"trainee_id": "jan", "station_id": school.id})
    assert school.c.delete("/api/trainees/ola").status_code == 200
    assert school.c.delete(f"/api/stations/{school.id}").status_code == 200
    (left,) = school.one(row)["members"]
    assert left["trainee_id"] == "jan" and left["station_id"] is None


def test_hall_needs_the_code_and_shows_only_nicknames(school):
    guest = TestClient(school.c.app)
    assert guest.get("/api/hall").status_code == 403
    assert guest.post("/api/hall/link").status_code == 401 and school.person["anna"].post("/api/hall/link").status_code == 403
    code = school.c.post("/api/hall/link").json()["code"]
    school.state(coach={"live": {"current_ms": 1000, "lap_no": 2}})
    school.c.post(f"/api/stations/{school.other}/queue", json={"trainee_id": "jan", "exercise_id": school.exercise})
    school.db.connection.execute("UPDATE attempts SET status='running',station_id=? WHERE id='seed-attempt-1'", (school.id,))
    reply = guest.get("/api/hall", params={"kod": code.lower()})
    assert reply.status_code == 200, reply.text
    tiles = {x["id"]: x for x in reply.json()["stations"]}
    assert tiles[school.id]["state"] == "driving" and tiles[school.id]["lap_no"] == 2 and tiles[school.other]["queue"][0]["title"] == "Monza"
    for secret in ("@", "Kowalska", "Testowa", "notes"):
        assert secret not in reply.text
    for _ in range(20):
        assert guest.get("/api/hall", params={"kod": code}).status_code == 200                # dobry kod nie zużywa limitu prób
    assert school.c.post("/api/hall/link").json()["code"] != code
    assert guest.get("/api/hall", params={"kod": code}).status_code == 403
    school.c.delete("/api/hall/link")
    assert guest.get("/api/hall", params={"kod": ""}).status_code == 403
    assert guest.get("/api/hall", params={"kod": "ąę"}).status_code == 403


def test_hall_shows_the_group_drive(school):
    school.state(telemetry={"x": 1.0, "z": 2.0, "progress": .2, "lap": 1})
    code = school.c.post("/api/hall/link").json()["code"]
    with school.db.transaction() as c:
        scenario = json.loads(c.execute("SELECT scenario FROM runs WHERE id='seed-run-1'").fetchone()[0])
        c.execute("UPDATE runs SET mode='multiplayer',status='running',scenario=? WHERE id='seed-run-1'", (json.dumps({**scenario, "track_key": "monza"}),))
        c.execute("UPDATE attempts SET status='running',station_id=? WHERE run_id='seed-run-1'", (school.id,))
    group = school.c.get("/api/hall", params={"kod": code}).json()["group"]
    assert group["track"]["geometry"] and group["cars"][0]["x"] == 1.0 and group["table"][0]["position"] == 1
    assert school.c.get("/api/hall", params={"kod": code, "track": group["track_key"]}).json()["group"]["track"] is None


# ------------------------------------------------------------------ rozmowa
def test_talk_reaches_only_the_chosen_stations_and_the_answer_returns(school, monkeypatch):
    monkeypatch.setattr(central, "WAIT_S", .2)
    ear = lambda client, after=None: client.get("/api/agent/voice", params={} if after is None else {"after": after})
    first, second = ear(school.screen), ear(school.second)
    assert first.content == b""
    start = int(first.headers["X-Voice-Next"])
    talk = lambda to, data=b"\1\2" * 100: school.c.post("/api/voice/talk", params={"to": to}, content=data)
    assert talk(school.id).json() == {"sent": 1, "deaf": []}
    assert ear(school.screen, start).content == b"\1\2" * 100
    assert ear(school.second, int(second.headers["X-Voice-Next"])).content == b""
    assert ear(school.screen, 999).content == b""                        # po restarcie centrali stary numer zaczyna od nowa
    assert talk("brak").status_code == 404 and talk(school.id, b"123").status_code == 422
    assert school.person["anna"].post("/api/voice/talk", params={"to": school.id}, content=b"12").status_code == 403
    answer = lambda: school.screen.post("/api/agent/voice", content=b"\3\4").json()
    assert answer() == {"heard": False}
    after = school.c.get("/api/voice/listen").json()["next"]
    assert answer() == {"heard": True}
    (item,) = school.c.get("/api/voice/listen", params={"after": after}).json()["items"]
    assert item["station_id"] == school.id and base64.b64decode(item["audio"]) == b"\3\4"


def test_two_instructors_do_not_talk_over_each_other():
    hub = central.Hub()
    assert hub.push("station:1", b"a", "ewa") and not hub.push("station:1", b"b", "adam")
    hub.channels["station:1"]["owner"] = ("ewa", time.monotonic() - 2)
    assert hub.push("station:1", b"b", "adam")


class Speaker:
    def __init__(self):
        self.log = []

    def hold(self, who): self.log.append("+" + who)

    def release(self, who): self.log.append("-" + who)

    def say(self, text, **_): self.log.append(text)


def wait_for(check, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not check():
        time.sleep(.01)
    assert check()


def test_station_plays_the_instructor_and_lowers_the_game(monkeypatch):
    from racecoach_agent import intercom
    monkeypatch.setattr(intercom, "QUIET_S", .05)
    replies = [("0", b""), ("1", b"ab"), ("2", b"cd")]

    def handle(request):
        if replies:
            number, data = replies.pop(0)
            return httpx.Response(200, content=data, headers={"X-Voice-Next": number})
        time.sleep(.02)
        return httpx.Response(200, headers={"X-Voice-Next": "2"})

    class Player:
        sounds, closed = [], 0

        def write(self, data): self.sounds.append(data)

        def busy(self): return False

        def close(self): Player.closed += 1
    speaker = Speaker()
    phone = intercom.Intercom(speaker, lambda: False, lambda: None, player=Player())
    phone.epoch = 1
    client = httpx.Client(base_url="http://x", transport=httpx.MockTransport(handle))
    thread = threading.Thread(target=phone.listen, args=(client, 1), daemon=True)
    thread.start()
    wait_for(lambda: speaker.log[-1:] == ["-intercom"] and b"".join(Player.sounds) == b"abcd")
    assert speaker.log[0] == "+intercom" and Player.closed
    phone.close()
    thread.join(3)
    assert not thread.is_alive()


def test_driver_answers_only_while_holding_the_button_in_a_ride(tmp_path):
    from racecoach_agent import intercom
    sent, driving = [], [False]
    file = tmp_path / "talk.json"

    def handle(request):
        sent.append(request.content)
        return httpx.Response(200, json={"heard": False})

    def recorder(active):
        for n in range(3):
            if active():
                yield bytes([n, 0])
        file.write_text('{"on": false}', encoding="utf-8")
    speaker = Speaker()
    phone = intercom.Intercom(speaker, lambda: driving[0], lambda: file, recorder=recorder)
    phone.epoch = 1
    assert not phone.pressed()
    file.write_text('{"on": true}', encoding="utf-8")
    assert not phone.pressed()                                            # poza jazdą mikrofon się nie włącza
    driving[0] = True
    client = httpx.Client(base_url="http://x", transport=httpx.MockTransport(handle))
    threading.Thread(target=phone.answer, args=(client, 1), daemon=True).start()
    wait_for(lambda: "Instruktor teraz nie słucha." in speaker.log)
    phone.close()
    assert sent == [b"\0\0\1\0", b"\2\0"] and speaker.log[:2] == ["+answer", "-answer"]


def test_game_volume_returns_when_nobody_talks_any_more():
    from racecoach_agent.ducking import Ducker, SharedDucker
    calls = []

    class Fake(Ducker):
        def duck(self): calls.append(("duck", threading.get_ident()))

        def restore(self): calls.append(("restore", threading.get_ident()))
    shared = SharedDucker(Fake())
    shared.duck("voice")
    shared.duck("intercom")
    shared.restore("voice")
    assert [c[0] for c in calls] == ["duck"]
    shared.restore("intercom")
    shared.restore("intercom")
    wait_for(lambda: len(calls) == 2)
    assert calls[1][0] == "restore" and len({c[1] for c in calls}) == 1 and calls[0][1] != threading.get_ident()
