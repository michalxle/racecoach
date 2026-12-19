import json
import threading
import time

from racecoach.demo import seed
from racecoach.routes import apply_command_result

TRACK = {"id": "monza", "game_id": "monza", "name": "Monza", "layout": "", "length": 5750,
         "geometry": [[0, 0], [100, 0], [100, 100], [0, 100]],
         "sections": [{"id": "1", "name": "Sekcja 1", "start": 0, "end": 1}], "version": "v1", "source": "ai"}


def prepare(logged, capabilities, rain=.4):
    seed(logged.app.state.db)
    station = logged.post("/api/stations", json={"name": "Stanowisko testowe"}).json()
    auth = {"Authorization": "Bearer " + station["token"]}
    heartbeat = {"version": "0.1.0", "game": "idle", "capabilities": capabilities,
                 "catalog": ["track:monza:", "car:ks_mazda_mx5_cup", "weather:3_clear"]}
    assert logged.post("/api/agent/heartbeat", headers=auth, json=heartbeat).status_code == 200
    assert logged.post("/api/tracks", json=TRACK).status_code == 201
    exercise = logged.post("/api/exercises", json={"title": "Monza deszczowo", "track_id": "monza", "car": "ks_mazda_mx5_cup",
                                                    "conditions": {"weather": "3_clear", "rain": rain}}).json()["id"]
    run = logged.post("/api/runs", json={"exercise_id": exercise, "mode": "individual",
                                         "participants": [{"trainee_id": "anna", "station_id": station["id"]}]})
    return station, auth, run


def start(logged, station, auth, run_id):
    for kind, result in (("prepare_session", {"verified": True}),
                         ("start_session", {"actual": {"track_id": "monza", "layout": "", "car": "ks_mazda_mx5_cup", "simulated": False}})):
        if kind == "start_session":
            assert logged.post(f"/api/runs/{run_id}/start").status_code == 200
        command = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == kind)
        assert logged.post(f"/api/agent/commands/{command['id']}/result", headers=auth,
                           json={"status": "succeeded", "result": result}).status_code == 200


def answer_weather(db, station_id, status, result):
    def worker():
        for _ in range(100):
            # Tylko polecenia tego stanowiska: drugi symulowany agent nie może odpowiadać na cudze.
            row = db.one("SELECT id FROM commands WHERE kind='set_weather' AND status='queued' AND station_id=?", (station_id,))
            if row:
                apply_command_result(db, station_id, row["id"], status, result)
                return
            time.sleep(.05)
    thread = threading.Thread(target=worker)
    thread.start()
    return thread


def test_rain_is_refused_early_without_csp_on_station(logged):
    _, _, run = prepare(logged, ["ac.launch"])
    assert run.status_code == 409 and "Custom Shaders Patch" in run.json()["detail"]


def run_weather(logged, run_id):
    return next(r for r in logged.get("/api/runs").json() if r["id"] == run_id)["weather"]


def test_live_weather_change_is_success_only_after_game_confirms(logged):
    station, auth, run = prepare(logged, ["ac.launch", "weather.csp", "weather.rain"])
    assert run.status_code == 201, run.text
    run_id = run.json()["id"]
    start(logged, station, auth, run_id)
    weather = run_weather(logged, run_id)
    assert weather["current"] == {"rain": .4, "wetness": 1.0, "water": .4}  # formularz zaczyna od stanu sesji (A08)
    db = logged.app.state.db
    response = logged.post(f"/api/runs/{run_id}/weather", json={"rain": .1, "wetness": .5, "water": .05, "transition": 20})
    assert response.status_code == 202 and response.json()["state"] == "requested"
    payload = json.loads(db.one("SELECT payload FROM commands WHERE kind='set_weather'")["payload"])
    assert payload["transition"] == 20 and payload["attempt_id"] and payload["change_id"] == response.json()["change_id"]
    command = db.one("SELECT id FROM commands WHERE kind='set_weather'")["id"]
    # Agent: gra przyjęła wartości, trwa przejście – to jeszcze nie sukces.
    apply_command_result(db, station["id"], command, "succeeded", {"state": "transitioning", "confirmed": False,
                                                                   "sim": {"rain": .3, "wetness": .9, "water": .3}})
    change = run_weather(logged, run_id)["changes"][0]
    assert change["state"] == "transitioning" and change["rows"][0]["label"] == "w trakcie przejścia"
    assert run_weather(logged, run_id)["current"] == {"rain": .1, "wetness": .5, "water": .05}
    beat = {"version": "0.2.0", "game": "live", "catalog": [], "weather": {
        "source": "controller", "change_id": payload["change_id"], "state": "applied", "confirmed": True,
        "sim": {"rain": .1, "wetness": .5, "water": .05}}}
    assert logged.post("/api/agent/heartbeat", headers=auth, json=beat).status_code == 200
    assert run_weather(logged, run_id)["changes"][0]["state"] == "applied"


def test_a02_negative_confirmation_is_never_success(logged):
    station, auth, run = prepare(logged, ["ac.launch", "weather.csp", "weather.rain"])
    run_id = run.json()["id"]
    start(logged, station, auth, run_id)
    db = logged.app.state.db
    logged.post(f"/api/runs/{run_id}/weather", json={"rain": .8, "wetness": 1, "water": .5})
    command = db.one("SELECT id FROM commands WHERE kind='set_weather'")["id"]
    apply_command_result(db, station["id"], command, "succeeded", {"confirmed": False})
    assert run_weather(logged, run_id)["changes"][0]["state"] == "failed"
    logged.post(f"/api/runs/{run_id}/weather", json={"rain": .8, "wetness": 1, "water": .5})
    second = db.one("SELECT id FROM commands WHERE kind='set_weather' AND status='queued'")["id"]
    apply_command_result(db, station["id"], second, "succeeded", {"state": "uncertain", "confirmed": False,
                                                                  "reason": "RainFX jest wyłączony"})
    change = run_weather(logged, run_id)["changes"][0]
    assert change["state"] == "uncertain" and "RainFX" in change["rows"][0]["reason"]


def test_a07_offline_station_does_not_block_and_partial_change_warns(logged):
    station, auth, run = prepare(logged, ["ac.launch", "weather.csp", "weather.rain"])
    run_id = run.json()["id"]
    start(logged, station, auth, run_id)
    db = logged.app.state.db
    with db.transaction() as c:
        c.execute("UPDATE stations SET last_seen=? WHERE id=?", (time.time() - 60, station["id"]))
    response = logged.post(f"/api/runs/{run_id}/weather", json={"rain": .2, "wetness": .3, "water": .1})
    assert response.status_code == 409 and "offline" in response.json()["detail"]
    change = run_weather(logged, run_id)["changes"][0]
    assert change["state"] == "failed" and change["rows"][0]["reason"] == "Stanowisko offline"
    from racecoach.weather import analysis_warning
    assert "niepotwierdzona" in analysis_warning(db, [run_id])


class FakeServerManager:
    """Zastępuje zarządzany serwer: AssettoServer z deszczem CSP albo brak serwera (wyścig wirtualny)."""

    def __init__(self, configured):
        self.configured = self.live_weather = self.rain_supported = configured
        self.started, self.changes = [], []

    def start(self, run_id, scenario, participants):
        self.started.append(scenario)
        return {"host": "192.168.1.2", "port": 9600, "http_port": 8081, "password": "", "csp_weather": True}

    def weather(self, run_id, payload, change_id=None):
        self.changes.append(payload)
        return {"state": "transitioning", "confirmed": False, "source": "assettoserver_rcon"}

    def status(self, run_id):
        return {"alive": True, "kind": "assettoserver", "rain": {"state": "applied"}}

    def stop(self, run_id=None):
        pass


def group(logged, server, race_laps=None):
    seed(logged.app.state.db)
    logged.app.state.server_manager = server
    assert logged.post("/api/tracks", json=TRACK).status_code == 201
    stations = []
    for name in ("Stanowisko A", "Stanowisko B"):
        station = logged.post("/api/stations", json={"name": name}).json()
        auth = {"Authorization": "Bearer " + station["token"]}
        heartbeat = {"version": "0.1.0", "game": "idle", "capabilities": ["ac.launch", "weather.csp", "weather.rain"],
                     "catalog": ["track:monza:", "car:ks_mazda_mx5_cup", "weather:3_clear"]}
        assert logged.post("/api/agent/heartbeat", headers=auth, json=heartbeat).status_code == 200
        stations.append((station, auth))
    exercise = logged.post("/api/exercises", json={"title": "Monza w deszczu", "track_id": "monza", "car": "ks_mazda_mx5_cup",
                                                    "conditions": {"weather": "3_clear", "rain": .6}}).json()["id"]
    body = {"exercise_id": exercise, "mode": "multiplayer",
            "participants": [{"trainee_id": t, "station_id": s["id"]} for t, (s, _) in zip(("anna", "piotr"), stations)]}
    if race_laps:
        body["race_laps"] = race_laps
    run = logged.post("/api/runs", json=body)
    assert run.status_code == 201, run.text
    run_id = run.json()["id"]
    for station, auth in stations:
        command = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == "prepare_session")
        logged.post(f"/api/agent/commands/{command['id']}/result", headers=auth, json={"status": "succeeded", "result": {"verified": True}})
    assert logged.post(f"/api/runs/{run_id}/start").status_code == 200
    for station, auth in stations:
        command = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == "start_session")
        logged.post(f"/api/agent/commands/{command['id']}/result", headers=auth, json={"status": "succeeded", "result": {
            "actual": {"track_id": "monza", "layout": "", "car": "ks_mazda_mx5_cup", "simulated": False}}})
    return run_id, stations


def test_group_rain_runs_on_assettoserver_and_changes_live(logged):
    server = FakeServerManager(configured=True)
    run_id, stations = group(logged, server)
    assert server.started[0]["conditions"]["rain"] == .6
    listed = next(r for r in logged.get("/api/runs").json() if r["id"] == run_id)
    assert listed["weather_control"] is True and "connection" not in listed["scenario"]
    response = logged.post(f"/api/runs/{run_id}/weather", json={"rain": .2, "wetness": .3, "water": .1, "transition": 10})
    assert response.status_code == 202 and response.json()["state"] == "transitioning"  # przyjęcie to nie wykonanie (A03)
    assert server.changes == [{"rain": .2, "wetness": .3, "water": .1, "transition": 10}]
    change_id = response.json()["change_id"]
    from racecoach.weather import record_server_status
    db = logged.app.state.db
    record_server_status(db, change_id, "applied", {"server": {"rain": .2}})
    (first, first_auth), (second, second_auth) = stations
    probe = lambda rain: {"version": "0.2.0", "game": "live", "catalog": [], "weather": {
        "source": "probe", "sim": {"rain": rain, "wetness": .3, "water": .1}, "rain_fx": True}}
    logged.post("/api/agent/heartbeat", headers=first_auth, json=probe(.2))
    logged.post("/api/agent/heartbeat", headers=second_auth, json=probe(0))
    change = next(r for r in logged.get("/api/runs").json() if r["id"] == run_id)["weather"]["changes"][0]
    states = {row["name"]: row["state"] for row in change["rows"]}
    assert states == {"Serwer AC": "applied", "Stanowisko A": "applied", "Stanowisko B": "transitioning"}
    with db.transaction() as c:  # po czasie łaski stanowisko bez deszczu jest niepewne, nie potwierdzone
        c.execute("UPDATE weather_changes SET updated=updated-60 WHERE station_id IS NULL")
    logged.post("/api/agent/heartbeat", headers=second_auth, json=probe(0))
    change = next(r for r in logged.get("/api/runs").json() if r["id"] == run_id)["weather"]["changes"][0]
    assert change["state"] == "partial"


def test_virtual_race_changes_weather_on_every_station(logged):
    server = FakeServerManager(configured=False)
    run_id, stations = group(logged, server, race_laps=3)
    assert server.started == []
    listed = next(r for r in logged.get("/api/runs").json() if r["id"] == run_id)
    assert listed["weather_control"] is True
    db = logged.app.state.db
    response = logged.post(f"/api/runs/{run_id}/weather", json={"rain": .3, "wetness": .4, "water": .1})
    assert response.status_code == 202, response.text
    assert response.json()["stations"] == 2  # oba polecenia od razu, bez czekania na pierwsze stanowisko (A07)
    commands = db.all("SELECT station_id FROM commands WHERE kind='set_weather'")
    assert {c["station_id"] for c in commands} == {s["id"] for s, _ in stations}
