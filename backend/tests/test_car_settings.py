"""Ustawienia auta w scenariuszu: opony, zużycie, paliwo, uszkodzenia i asysty."""
import configparser
import json
import sys
from pathlib import Path

import pytest

from racecoach.demo import seed
from racecoach.server_manager import ServerManager, server_car_settings

from test_server_rain import make_server, scenario

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from racecoach_agent import car_settings as car
from racecoach_agent.launcher import Launcher

SETTINGS = {"tyres": "SM", "tyre_wear": 300, "fuel_rate": 150, "damage": 0, "abs": "off", "tc": "on",
            "stability": 0, "auto_clutch": True, "tyre_blankets": False}


def scenario_body(**extra):
    return {"title": "Zużyte opony", "track_id": "demo-loop", "car": "training_gt", "duration": 15, "mode": "either",
            "conditions": {"weather": "3_clear", "air_temp": 22, "road_temp": 29, "grip": 1, "rain": 0, "time": "13:00"},
            **extra}


# --- Model i API centrali -------------------------------------------------------------------------

def test_car_settings_validation(logged):
    c = logged
    seed(c.app.state.db)
    assert c.post("/api/exercises", json=scenario_body(car_settings={**SETTINGS, "tyre_wear": 501})).status_code == 422
    assert c.post("/api/exercises", json=scenario_body(car_settings={**SETTINGS, "damage": 150})).status_code == 422
    assert c.post("/api/exercises", json=scenario_body(car_settings={**SETTINGS, "abs": "maybe"})).status_code == 422
    # Skrót mieszanki trafia do server_cfg.ini – bez średników, spacji i znaków nowej linii.
    assert c.post("/api/exercises", json=scenario_body(car_settings={**SETTINGS, "tyres": "SM;H"})).status_code == 422
    assert c.post("/api/exercises", json=scenario_body(car_settings={**SETTINGS, "tyres": "SM\nX=1"})).status_code == 422


def test_scenario_keeps_car_settings_and_snapshots_them_in_the_session(logged):
    c = logged
    seed(c.app.state.db)
    created = c.post("/api/exercises", json=scenario_body(car_settings=SETTINGS))
    assert created.status_code == 201
    exercise_id = created.json()["id"]
    listed = next(e for e in c.get("/api/exercises").json() if e["id"] == exercise_id)
    assert listed["car_settings"] == SETTINGS
    run = c.post("/api/runs", json={"exercise_id": exercise_id, "mode": "individual",
                                    "participants": [{"trainee_id": "anna", "station_id": "demo-01"}]})
    assert run.status_code == 201, run.text
    snapshot = json.loads(c.app.state.db.one("SELECT scenario FROM runs WHERE id=?", (run.json()["id"],))["scenario"])
    assert snapshot["car_settings"] == SETTINGS
    command = c.app.state.db.one("SELECT payload FROM commands WHERE kind='prepare_session' ORDER BY created DESC")
    assert json.loads(command["payload"])["scenario"]["car_settings"] == SETTINGS


def test_scenario_without_car_settings_stays_unchanged(logged):
    c = logged
    seed(c.app.state.db)
    exercise_id = c.post("/api/exercises", json=scenario_body()).json()["id"]
    assert next(e for e in c.get("/api/exercises").json() if e["id"] == exercise_id)["car_settings"] is None


def test_changing_car_settings_after_a_run_creates_a_new_revision(logged):
    c = logged
    seed(c.app.state.db)
    exercise_id = c.post("/api/exercises", json=scenario_body(car_settings=SETTINGS)).json()["id"]
    db = c.app.state.db
    with db.transaction() as conn:
        conn.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)", ("old-run", "individual", exercise_id, "{}", "completed", 0, 0))
    same = c.put(f"/api/exercises/{exercise_id}", json=scenario_body(title="Nowa nazwa", car_settings=SETTINGS)).json()
    assert same["new_revision"] is False
    changed = c.put(f"/api/exercises/{exercise_id}", json=scenario_body(car_settings={**SETTINGS, "tyre_wear": 100})).json()
    assert changed["new_revision"] is True
    new = next(e for e in c.get("/api/exercises").json() if e["id"] == changed["id"])
    assert new["car_settings"]["tyre_wear"] == 100
    old = db.one("SELECT car_settings,archived FROM exercises WHERE id=?", (exercise_id,))
    assert json.loads(old["car_settings"])["tyre_wear"] == 300 and old["archived"] == 1


def test_quick_run_accepts_car_settings(logged):
    c = logged
    seed(c.app.state.db)
    run = c.post("/api/runs/quick", json={"track_id": "demo-loop", "car": "training_gt", "mode": "individual",
                                          "participants": [{"trainee_id": "anna", "station_id": "demo-01"}],
                                          "car_settings": SETTINGS})
    assert run.status_code == 201, run.text
    snapshot = json.loads(c.app.state.db.one("SELECT scenario FROM runs WHERE id=?", (run.json()["id"],))["scenario"])
    assert snapshot["car_settings"] == SETTINGS


# --- Serwer sesji grupowej ------------------------------------------------------------------------

def test_server_keys_follow_content_manager_presets():
    values = server_car_settings(SETTINGS)
    assert values == {"TYRE_WEAR_RATE": "300", "FUEL_RATE": "150", "DAMAGE_MULTIPLIER": "0", "ABS_ALLOWED": "0",
                      "TC_ALLOWED": "2", "STABILITY_ALLOWED": "0", "AUTOCLUTCH_ALLOWED": "1",
                      "TYRE_BLANKETS_ALLOWED": "0", "LEGAL_TYRES": "SM"}
    assert "LEGAL_TYRES" not in server_car_settings({**SETTINGS, "tyres": ""})


def test_group_server_gets_car_settings_and_restores_operator_config(tmp_path, monkeypatch):
    folder = make_server(tmp_path, monkeypatch, "acServer.exe")
    (folder / "cfg/server_cfg.ini").write_text("[SERVER]\nHTTP_PORT=8081\nNAME=Original\nLEGAL_TYRES=H\nTYRE_WEAR_RATE=100\n")
    manager = ServerManager(tmp_path / "data")
    manager.start("run", {**scenario(0), "car_settings": SETTINGS}, [object()])
    cfg = configparser.ConfigParser()
    cfg.optionxform = str
    cfg.read(folder / "cfg/server_cfg.ini")
    server = cfg["SERVER"]
    assert (server["LEGAL_TYRES"], server["TYRE_WEAR_RATE"], server["FUEL_RATE"], server["DAMAGE_MULTIPLIER"]) == ("SM", "300", "150", "0")
    assert (server["ABS_ALLOWED"], server["TC_ALLOWED"], server["AUTOCLUTCH_ALLOWED"]) == ("0", "2", "1")
    manager.stop("run")
    restored = (folder / "cfg/server_cfg.ini").read_text()
    assert "LEGAL_TYRES=H" in restored and "TYRE_WEAR_RATE=100" in restored and "FUEL_RATE" not in restored


def test_group_server_without_compound_removes_operator_restriction(tmp_path, monkeypatch):
    folder = make_server(tmp_path, monkeypatch, "acServer.exe")
    (folder / "cfg/server_cfg.ini").write_text("[SERVER]\nHTTP_PORT=8081\nLEGAL_TYRES=H\n")
    manager = ServerManager(tmp_path / "data")
    manager.start("run", {**scenario(0), "car_settings": {**SETTINGS, "tyres": ""}}, [object()])
    assert "LEGAL_TYRES" not in (folder / "cfg/server_cfg.ini").read_text()
    manager.stop("run")


def test_group_server_without_car_settings_keeps_operator_values(tmp_path, monkeypatch):
    folder = make_server(tmp_path, monkeypatch, "acServer.exe")
    (folder / "cfg/server_cfg.ini").write_text("[SERVER]\nHTTP_PORT=8081\nLEGAL_TYRES=H\nTYRE_WEAR_RATE=200\n")
    manager = ServerManager(tmp_path / "data")
    manager.start("run", scenario(0), [object()])
    text = (folder / "cfg/server_cfg.ini").read_text()
    assert "LEGAL_TYRES = H" in text or "LEGAL_TYRES=H" in text
    assert "TYRE_WEAR_RATE" in text and "200" in text
    manager.stop("run")


# --- Agent: assists.ini ---------------------------------------------------------------------------

def test_assists_file_changes_only_its_keys_and_is_restored(tmp_path):
    docs = tmp_path / "docs"
    (docs / "cfg").mkdir(parents=True)
    original = "[ASSISTS]\nIDEAL_LINE=1\nAUTO_SHIFTER=1\nABS=1\nDAMAGE=100\nTYRE_WEAR=1\n"
    (docs / "cfg/assists.ini").write_text(original)
    assists = car.AssistsFile(docs, tmp_path / "state")
    assists.apply(SETTINGS)
    cfg = configparser.ConfigParser()
    cfg.optionxform = str
    cfg.read(docs / "cfg/assists.ini")
    values = cfg["ASSISTS"]
    assert (values["ABS"], values["TRACTION_CONTROL"], values["DAMAGE"], values["TYRE_WEAR"], values["FUEL_RATE"]) == ("0", "2", "0", "3", "1.5")
    assert (values["AUTO_CLUTCH"], values["TYRE_BLANKETS"], values["STABILITY_CONTROL"]) == ("1", "0", "0")
    assert values["IDEAL_LINE"] == "1" and values["AUTO_SHIFTER"] == "1"
    assert assists.pending_restore()
    assists.restore()
    assert (docs / "cfg/assists.ini").read_text() == original
    assert not assists.pending_restore()


def test_missing_assists_file_is_removed_after_the_session(tmp_path):
    docs = tmp_path / "docs"
    assists = car.AssistsFile(docs, tmp_path / "state")
    assists.apply(SETTINGS)
    assert (docs / "cfg/assists.ini").exists()
    assists.restore()
    assert not (docs / "cfg/assists.ini").exists() and not assists.pending_restore()


def test_no_car_settings_leaves_assists_untouched(tmp_path):
    docs = tmp_path / "docs"
    (docs / "cfg").mkdir(parents=True)
    (docs / "cfg/assists.ini").write_text("[ASSISTS]\nABS=2\n")
    assists = car.AssistsFile(docs, tmp_path / "state")
    assert assists.apply(None) is None
    assert not assists.pending_restore()
    assert (docs / "cfg/assists.ini").read_text() == "[ASSISTS]\nABS=2\n"


def test_launcher_refuses_new_session_while_assists_backup_is_pending(tmp_path):
    launcher = Launcher(tmp_path, tmp_path / "docs", tmp_path / "state")
    launcher.assists.apply(SETTINGS)
    assert launcher.assists.pending_restore()
    if sys.platform == "win32":
        launcher.restore()
        assert not launcher.assists.pending_restore()


# --- Agent: sprawdzenie odczytem z gry ------------------------------------------------------------

GAME_OK = {"fuel_rate": 1.5, "tyre_rate": 3.0, "damage_rate": 0.0, "tyre_blankets": 0, "stability": 0.0,
           "auto_clutch": 1, "tyre_compound": "Semislicks (SM)", "abs": 0.0, "tc": 0.12}


def test_game_values_matching_the_scenario_are_verified():
    assert car.check(SETTINGS, GAME_OK) == {"state": "verified", "issues": [], "unchecked": []}
    # Gra może podać tempo w procentach zamiast mnożnika.
    assert car.check(SETTINGS, {**GAME_OK, "fuel_rate": 150.0, "tyre_rate": 300.0})["state"] == "verified"
    assert car.check(SETTINGS, {**GAME_OK, "tyre_compound": "sm"})["state"] == "verified"


def test_mismatches_are_reported_in_polish():
    result = car.check(SETTINGS, {**GAME_OK, "tyre_rate": 1.0, "tyre_compound": "Hard (H)", "abs": 0.3})
    assert result["state"] == "mismatch"
    text = " ".join(result["issues"])
    assert "zużycie opon" in text and "mieszanka opon" in text and "ABS" in text


def test_missing_compound_reading_is_unverified_not_mismatch():
    result = car.check(SETTINGS, {**GAME_OK, "tyre_compound": ""})
    assert result["state"] == "unverified" and result["unchecked"] == ["mieszanka opon"]
    assert car.check(SETTINGS, {})["state"] == "unverified"


def test_factory_assists_are_not_judged():
    settings = {**SETTINGS, "abs": "factory", "tc": "factory"}
    assert car.check(settings, {**GAME_OK, "abs": 0.4, "tc": 0.0})["state"] == "verified"


def test_confirm_car_waits_for_the_compound_to_appear(tmp_path):
    readings = iter([{**GAME_OK, "tyre_compound": ""}, {**GAME_OK, "tyre_compound": ""}, GAME_OK])

    class Reader:
        def car_state(self):
            return next(readings)
    launcher = Launcher(tmp_path, tmp_path / "docs", tmp_path / "state")
    result = launcher.confirm_car(Reader(), SETTINGS, attempts=5, pause=0)
    assert result["car_confirmation"]["state"] == "verified"
    assert result["car_applied"]["tyre_compound"] == "Semislicks (SM)"
    assert result["car_settings_requested"] == SETTINGS


def test_confirm_car_survives_unreadable_memory(tmp_path):
    class Reader:
        def car_state(self):
            raise OSError("brak gry")
    result = Launcher(tmp_path, tmp_path / "docs", tmp_path / "state").confirm_car(Reader(), SETTINGS, attempts=2, pause=0)
    assert result["car_confirmation"]["state"] == "unverified"


# --- Analiza: ostrzeżenia -------------------------------------------------------------------------

def set_snapshot(db, run_id, **changes):
    scenario = json.loads(db.one("SELECT scenario FROM runs WHERE id=?", (run_id,))["scenario"])
    for key, value in changes.items():
        if key == "track_source":
            scenario["track"]["source"] = value
        else:
            scenario[key] = value
    with db.transaction() as conn:
        conn.execute("UPDATE runs SET scenario=? WHERE id=?", (json.dumps(scenario), run_id))


def warnings_for(c, attempt_id, reference_id):
    response = c.get(f"/api/attempts/{attempt_id}/analysis", params={"reference_id": reference_id})
    assert response.status_code == 200, response.text
    return " ".join(response.json().get("warnings", []))


def test_analysis_warns_when_compared_runs_had_different_car_settings(logged):
    c = logged
    seed(c.app.state.db)
    db = c.app.state.db
    assert "Różne ustawienia auta" not in warnings_for(c, "seed-attempt-0", "seed-attempt-1")
    set_snapshot(db, "seed-run-0", car_settings=SETTINGS)
    assert "Różne ustawienia auta" in warnings_for(c, "seed-attempt-0", "seed-attempt-1")
    set_snapshot(db, "seed-run-1", car_settings=SETTINGS)
    assert "Różne ustawienia auta" not in warnings_for(c, "seed-attempt-0", "seed-attempt-1")


def test_analysis_warns_when_the_game_did_not_apply_car_settings(logged):
    c = logged
    seed(c.app.state.db)
    db = c.app.state.db
    attempt = db.one("SELECT run_id,config FROM attempts WHERE id='seed-attempt-0'")
    config = json.loads(attempt["config"] or "{}")
    config["car_confirmation"] = {"state": "mismatch", "unchecked": [],
                                  "issues": ["mieszanka opon: w grze „Hard (H)”, w scenariuszu SM"]}
    with db.transaction() as conn:
        conn.execute("UPDATE attempts SET config=? WHERE id='seed-attempt-0'", (json.dumps(config),))
    # Demo nie ma gry, więc ostrzeżeń o odczycie z gry nie pokazuje; stanowisko rzeczywiste – tak.
    assert "niezgodne" not in warnings_for(c, "seed-attempt-0", "seed-attempt-0")
    set_snapshot(db, attempt["run_id"], track_source="export")
    assert "Ustawienia auta niezgodne ze scenariuszem: mieszanka opon" in warnings_for(c, "seed-attempt-0", "seed-attempt-0")


# --- Ustawienia auta osobno dla każdego kierowcy -------------------------------------------------

from fastapi import HTTPException

from racecoach.server_manager import merge_car_settings
from racecoach.training import check_shared_server_rates, station_car_settings, station_scenario

OWN = {**SETTINGS, "tyres": "H", "abs": "on", "tc": "factory", "auto_clutch": False, "tyre_blankets": True, "stability": 30}


class Driver:
    def __init__(self, station_id):
        self.station_id = station_id


def group_body(exercise_id, anna=None, piotr=None, mode="multiplayer"):
    return {"exercise_id": exercise_id, "mode": mode, "participants": [
        {"trainee_id": "anna", "station_id": "demo-01", **({"car_settings": anna} if anna else {})},
        {"trainee_id": "piotr", "station_id": "demo-02", **({"car_settings": piotr} if piotr else {})}]}


def prepared_scenarios(db):
    rows = db.all("SELECT station_id,payload FROM commands WHERE kind='prepare_session' ORDER BY created")
    return {r["station_id"]: json.loads(r["payload"])["scenario"] for r in rows}


def test_each_driver_gets_own_car_settings_in_group_session(logged):
    c = logged
    seed(c.app.state.db)
    exercise_id = c.post("/api/exercises", json=scenario_body(car_settings=SETTINGS)).json()["id"]
    run = c.post("/api/runs", json=group_body(exercise_id, piotr=OWN))
    assert run.status_code == 201, run.text
    sent = prepared_scenarios(c.app.state.db)
    assert sent["demo-01"]["car_settings"] == SETTINGS      # Anna: jak w scenariuszu
    assert sent["demo-02"]["car_settings"] == OWN           # Piotr: własne
    snapshot = json.loads(c.app.state.db.one("SELECT scenario FROM runs WHERE id=?", (run.json()["id"],))["scenario"])
    assert snapshot["car_settings_by_station"] == {"demo-02": OWN}


def test_driver_settings_work_without_scenario_settings(logged):
    c = logged
    seed(c.app.state.db)
    exercise_id = c.post("/api/exercises", json=scenario_body()).json()["id"]
    assert c.post("/api/runs", json=group_body(exercise_id, anna=OWN)).status_code == 201
    sent = prepared_scenarios(c.app.state.db)
    assert sent["demo-01"]["car_settings"] == OWN and sent["demo-02"]["car_settings"] is None


def test_start_command_carries_each_drivers_settings(logged):
    c = logged
    seed(c.app.state.db)
    db = c.app.state.db
    exercise_id = c.post("/api/exercises", json=scenario_body(car_settings=SETTINGS)).json()["id"]
    run = c.post("/api/runs", json=group_body(exercise_id, piotr=OWN)).json()
    from racecoach.training import begin_run
    with db.transaction() as conn:
        conn.execute("UPDATE runs SET status='ready' WHERE id=?", (run["id"],))
    begin_run(db, run["id"], "instructor")
    rows = db.all("SELECT station_id,payload FROM commands WHERE kind='start_session'")
    sent = {r["station_id"]: json.loads(r["payload"])["scenario"]["car_settings"] for r in rows}
    assert sent == {"demo-01": SETTINGS, "demo-02": OWN}


def test_repeat_keeps_driver_overrides(logged):
    c = logged
    seed(c.app.state.db)
    db = c.app.state.db
    exercise_id = c.post("/api/exercises", json=scenario_body(car_settings=SETTINGS)).json()["id"]
    run = c.post("/api/runs", json=group_body(exercise_id, piotr=OWN)).json()
    with db.transaction() as conn:
        conn.execute("UPDATE runs SET status='completed' WHERE id=?", (run["id"],))
        conn.execute("UPDATE attempts SET status='completed' WHERE run_id=?", (run["id"],))
        conn.execute("DELETE FROM commands")
    again = c.post(f"/api/runs/{run['id']}/repeat", json={"auto_start": False})
    assert again.status_code == 201, again.text
    sent = prepared_scenarios(db)
    assert sent["demo-01"]["car_settings"] == SETTINGS and sent["demo-02"]["car_settings"] == OWN


def test_station_helpers():
    scenario = {"car_settings": SETTINGS, "car_settings_by_station": {"s2": OWN}}
    assert station_car_settings(scenario, "s1") == SETTINGS and station_car_settings(scenario, "s2") == OWN
    assert station_scenario(scenario, "s2")["car_settings"] == OWN
    plain = {"car_settings": SETTINGS}
    assert station_scenario(plain, "s1") is plain


def test_shared_server_requires_common_wear_fuel_and_damage():
    # Różne mieszanki i asysty są w porządku, różne tempo zużycia – nie.
    check_shared_server_rates({"car_settings": SETTINGS, "car_settings_by_station": {"s2": OWN}}, ["s1", "s2"])
    with pytest.raises(HTTPException) as error:
        check_shared_server_rates({"car_settings": SETTINGS,
                                   "car_settings_by_station": {"s2": {**OWN, "tyre_wear": 100}}}, ["s1", "s2"])
    assert error.value.status_code == 422 and "wyścig wirtualny" in error.value.detail
    # Kierowca bez ustawień nie koliduje z innymi.
    check_shared_server_rates({"car_settings": None, "car_settings_by_station": {"s2": OWN}}, ["s1", "s2"])


def test_server_merge_allows_what_any_driver_needs():
    merged = merge_car_settings([SETTINGS, OWN])
    assert merged["tyres"] == "H;SM"                      # obie mieszanki dozwolone
    assert merged["abs"] == "factory"                      # Anna bez ABS, Piotr z ABS → serwer dopuszcza
    assert merged["tc"] == "factory"
    assert merged["auto_clutch"] is True and merged["tyre_blankets"] is True and merged["stability"] == 30
    assert merged["tyre_wear"] == 300
    same = merge_car_settings([SETTINGS, SETTINGS])
    assert same["abs"] == "off" and same["tc"] == "on" and same["tyres"] == "SM"
    # Kierowca bez ustawień: serwer niczego mu nie zabrania ani nie ogranicza mieszanki.
    free = merge_car_settings([SETTINGS, None])
    assert free["abs"] == "factory" and free["tyres"] == "" and free["auto_clutch"] is True
    assert merge_car_settings([None, None]) is None


def test_group_server_config_combines_drivers(tmp_path, monkeypatch):
    folder = make_server(tmp_path, monkeypatch, "acServer.exe")
    manager = ServerManager(tmp_path / "data")
    manager.start("run", {**scenario(0), "car_settings": SETTINGS, "car_settings_by_station": {"s2": OWN}},
                  [Driver("s1"), Driver("s2")])
    cfg = configparser.ConfigParser()
    cfg.optionxform = str
    cfg.read(folder / "cfg/server_cfg.ini")
    server = cfg["SERVER"]
    assert (server["LEGAL_TYRES"], server["ABS_ALLOWED"], server["TC_ALLOWED"]) == ("H;SM", "1", "1")
    assert (server["AUTOCLUTCH_ALLOWED"], server["TYRE_BLANKETS_ALLOWED"], server["STABILITY_ALLOWED"]) == ("1", "1", "1")
    assert server["TYRE_WEAR_RATE"] == "300"
    manager.stop("run")


def test_analysis_compares_each_drivers_own_settings(logged):
    c = logged
    seed(c.app.state.db)
    db = c.app.state.db
    station = db.one("SELECT station_id FROM attempts WHERE id='seed-attempt-0'")["station_id"]
    set_snapshot(db, "seed-run-0", car_settings=SETTINGS, car_settings_by_station={station: OWN})
    set_snapshot(db, "seed-run-1", car_settings=OWN)
    # Kierowca seed-attempt-0 jechał na własnych ustawieniach (OWN), tak samo jak seed-attempt-1.
    assert "Różne ustawienia auta" not in warnings_for(c, "seed-attempt-0", "seed-attempt-1")
    set_snapshot(db, "seed-run-1", car_settings=SETTINGS)
    assert "Różne ustawienia auta" in warnings_for(c, "seed-attempt-0", "seed-attempt-1")


def test_session_template_remembers_driver_settings(logged):
    c = logged
    seed(c.app.state.db)
    saved = c.post("/api/session-templates", json={"name": "Grupa z oponami", "mode": "multiplayer", "options": {},
                                                    "participants": [{"trainee_id": "anna", "station_id": "demo-01", "car_settings": OWN},
                                                                     {"trainee_id": "piotr", "station_id": "demo-02"}]})
    assert saved.status_code == 201, saved.text
    template = next(t for t in c.get("/api/session-templates").json() if t["name"] == "Grupa z oponami")
    assert template["participants"][0]["car_settings"] == OWN
    assert template["participants"][1]["car_settings"] is None
