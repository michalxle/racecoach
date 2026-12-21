from __future__ import annotations

import json
import time

import os

from fastapi import Depends, HTTPException

from .accounts import require_rider
from .app import instructor, require_row, station, user
from .db import LIGHT_SCENARIO, dump, uid
from .models import (AttemptFinish, AttemptReview, CarSettings, Conditions, ExerciseCreate, ExerciseReference, ExerciseUpdate,
                     HardwareProfile, TEMP_MAX_C, PlanItemMigration, QuickRunCreate, RunCreate, RunRepeat, TelemetryBatch, TrackCreate,
                     WeatherChange)
from .lap_rules import DRILL, PIT, best_times
from .telemetry import analyze, load_samples, select_lap, split_laps, store_chunk
from .summary import met
from .trainings import attach, ended_early, finished as queue_finished, settle_plan_item, stop_for_run
from .weather import COMMAND_TTL, add_row, analysis_warning, target_of


def timed_laps(db, attempt_id):
    """Okrążenia z telemetrii z oficjalnym czasem z gry (WN-R3).

    Telemetria dzieli okrążenia na przejściu pozycji przez zero, które w AC leży kilka metrów przed linią
    pomiaru – jej czas różni się od czasu gry o kilka–kilkadziesiąt ms. Gdy agent zgłosił czas okrążenia
    z gry (iLastTime), to on jest czasem okrążenia; czas z telemetrii zostaje w telemetry_duration.
    Różnica ponad 1 s oznacza złe dopasowanie numeru okrążenia – wtedy zostaje czas z telemetrii.
    """
    laps = split_laps(load_samples(db, attempt_id))
    rows = db.all("SELECT lap,time_ms,stint,mixed,valid,outlap,reason FROM laps WHERE attempt_id=? AND time_ms>0 ORDER BY lap_no", (attempt_id,))
    game = {row["lap"]: row["time_ms"] for row in rows}
    facts = {row["lap"]: row for row in rows}
    stints = {row["lap"]: (row["stint"], bool(row["mixed"])) for row in rows}
    for lap in laps:
        # Odcinek jazdy (po pit stopie / zmianie opon, ABS, TC) do wyboru okrążeń w analizie.
        if lap["lap"] in stints:
            lap["stint"], lap["mixed"] = stints[lap["lap"]]
        row = facts.get(lap["lap"])
        # Zaliczenie według zasad instruktora; bez wpisu ze stanowiska decyduje sama telemetria.
        lap["counted"] = lap["usable"] if row is None else bool(row["valid"]) and not row["outlap"] and lap["data_ok"]
        lap["outlap"] = bool(row and (row["outlap"] or row["reason"] in (PIT, DRILL)))
        lap["reason"] = (row["reason"] if row else "") if not lap["counted"] else ""
        if row is not None:
            lap["usable"] = lap["data_ok"]
        lap["telemetry_duration"] = lap["duration"]
        official = game.get(lap["lap"])
        # Okrążenie wyjazdowe: gra mierzy je od ruszenia z boksu, a telemetria dopiero od linii – podajemy czas z gry.
        if official is not None and (abs(official / 1000 - lap["duration"]) < 1.0 or lap["outlap"]):
            lap["duration"], lap["time_source"] = official / 1000, "game"
        else:
            lap["time_source"] = "telemetry"
    return laps


def enqueue(c, station_id, kind, payload, ttl=90):
    command_id = uid()
    c.execute("INSERT INTO commands VALUES (?,?,?,?,?,?,?,?)",
              (command_id, station_id, kind, dump(payload), "queued", time.time(), time.time() + ttl, "{}"))
    return command_id


WEATHER_CAPABILITIES = {"weather.csp", "weather.demo"}


NO_RAIN = ("to stanowisko nie zmienia pogody, bo w grze brakuje Custom Shaders Patch. Ustaw deszcz na 0% "
           "albo zainstaluj dodatek w „Co działa, a co nie”")


def can_rain(state):
    """Czy deszczem na stanowisku da się sterować. Z samym WeatherFX zmienia się tylko niebo i światło; krople, mokry tor
    i przyczepność ma dopiero RainFX (``weather.rain``). Różnicę pokazuje panel i stan każdej zmiany pogody."""
    return bool({"weather.rain", "weather.csp"} & set(state.get("capabilities", [])))


def weather_control(mode, capabilities, server_live=False):
    """Czy sesję można zmieniać na żywo: kontroler CSP na stanowisku, demo, AssettoServer albo most serwera grupowego.

    ``mode`` to tryb scenariusza: wyścig wirtualny ma tryb ``individual`` (każde stanowisko ma własną pogodę).
    """
    if capabilities and all("weather.demo" in caps for caps in capabilities):
        return True
    if mode == "individual":
        return bool(capabilities) and all(WEATHER_CAPABILITIES & set(caps) for caps in capabilities)
    return bool(server_live or (os.getenv("RACECOACH_WEATHER_BRIDGE") and os.getenv("RACECOACH_WEATHER_TOKEN")))


def start_values(conditions):
    """Warunki startowe deszczowego scenariusza – ta sama reguła co w agencie (csp_weather.start_conditions)."""
    rain = max(0.0, min(1.0, float(conditions.get("rain", 0) or 0)))
    return {"rain": rain, "wetness": min(1.0, rain * 4), "water": rain}


def decode_track(row):
    return {**row, "geometry": json.loads(row["geometry"]), "sections": json.loads(row["sections"])}


def open_lap(db, attempt_id, trainee_id):
    return db.one("SELECT lap FROM shared_laps WHERE attempt_id=? AND trainee_id=?", (attempt_id, trainee_id)) \
        or db.one("SELECT lap FROM exercise_references WHERE attempt_id=?", (attempt_id,))


def shared_lap(db, attempt_id, actor):
    """Okrążenie cudzej próby udostępnione kursantowi jako wzorzec ćwiczenia; None = pełny dostęp.

    Kursant widzi z cudzej próby wyłącznie zatwierdzone okrążenie wzorcowe albo udostępnione mu okrążenie instruktora – nie pozostałe okrążenia,
    wskazówki, notatki ani eksport całej próby (audyt A13).
    """
    row = require_row(db, "attempts", attempt_id)
    if actor["role"] != "trainee" or row["trainee_id"] == actor["id"]:
        return None
    shared = open_lap(db, attempt_id, actor["id"])
    if not shared:
        raise HTTPException(403, "Brak dostępu do przejazdu innego kursanta")
    return shared["lap"]


def can_read_attempt(db, attempt_id, actor, whole=False):
    """Prawo odczytu próby; whole=True wymaga dostępu do całej próby (np. eksport, wskazówki)."""
    row = require_row(db, "attempts", attempt_id)
    lap = shared_lap(db, attempt_id, actor)
    if whole and lap is not None:
        raise HTTPException(403, "Z cudzej próby udostępniono tylko okrążenie wzorcowe")
    return row


def finish_attempt(db, attempt_id, status, config, note):
    with db.transaction() as c:
        row = c.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()
        if row["status"] in ("completed", "interrupted", "failed"):
            return
        confirmed = {**json.loads(row["config"]), **config}
        c.execute("UPDATE attempts SET status=?,config=?,note=? WHERE id=?", (status, dump(confirmed), note, attempt_id))
        early = ended_early(status, note, c.execute("SELECT mode FROM runs WHERE id=?", (row["run_id"],)).fetchone()["mode"])
        if row["plan_item_id"]:
            settle_plan_item(c, row["plan_item_id"], status, early)
        queue_finished(c, attempt_id, status, early, note)
        active = c.execute("SELECT COUNT(*) FROM attempts WHERE run_id=? AND status IN ('preparing','ready','running','stopping','attention')", (row["run_id"],)).fetchone()[0]
        if not active:
            failed = c.execute("SELECT COUNT(*) FROM attempts WHERE run_id=? AND status!='completed'", (row["run_id"],)).fetchone()[0]
            c.execute("UPDATE runs SET status=?,ended=? WHERE id=?", ("interrupted" if failed else "completed", time.time(), row["run_id"]))


def release_station(db, station_id, note="Stanowisko usunięte"):
    """Kończy próby stanowiska w nierozliczonych sesjach (stanowisko usunięte – agent już ich nie potwierdzi)."""
    for p in db.all("SELECT a.id FROM attempts a JOIN runs r ON r.id=a.run_id WHERE a.station_id=? AND a.status NOT IN "
                    "('completed','interrupted') AND r.status NOT IN ('completed','interrupted')", (station_id,)):
        close_attempt(db, p["id"], note)


def close_attempt(db, attempt_id, note):
    """Zamyka próbę bez potwierdzenia agenta; także „failed”, która blokuje rozliczenie sesji."""
    with db.transaction() as c:
        c.execute("UPDATE attempts SET status='stopping' WHERE id=? AND status='failed'", (attempt_id,))
    finish_attempt(db, attempt_id, "interrupted", {}, note)


def station_car_settings(scenario, station_id):
    """Ustawienia auta kierowcy na danym stanowisku: własne uczestnika albo ze scenariusza."""
    by_station = scenario.get("car_settings_by_station") or {}
    if station_id in by_station:
        return by_station[station_id]
    return scenario.get("car_settings")


def station_scenario(scenario, station_id):
    """Scenariusz wysyłany do agenta: ``car_settings`` już z ustawieniami tego kierowcy."""
    if not scenario.get("car_settings_by_station"):
        return scenario
    return {**scenario, "car_settings": station_car_settings(scenario, station_id)}


SHARED_RATES = ("tyre_wear", "fuel_rate", "damage")


def check_shared_server_rates(scenario, station_ids):
    """Wspólny serwer ma jedno tempo zużycia opon i paliwa oraz jeden poziom uszkodzeń dla wszystkich aut."""
    effective = [station_car_settings(scenario, station_id) for station_id in station_ids]
    rates = {tuple(s[k] for k in SHARED_RATES) for s in effective if s}
    if len(rates) > 1:
        raise HTTPException(422, "W sesji grupowej na wspólnym serwerze zużycie opon, zużycie paliwa i uszkodzenia są "
                                 "wspólne dla wszystkich kierowców – ustaw je jednakowo. Mieszankę opon i asysty można "
                                 "ustawić każdemu osobno; różne tempo zużycia daje wyścig wirtualny (bez serwera)")


class ServerWarming(HTTPException):
    """Serwer gry działa, ale jeszcze ustawia warunki startowe – automatyczny start czeka zamiast się poddać."""


def autostart(db, run_id, server_manager):
    """Start bez kliknięcia, gdy wszystkie stanowiska są gotowe; nieudany zapisuje powód (widać go na karcie sesji)."""
    try:
        # Ta sama bariera co przycisk Start: w sesji grupowej serwer AC musi działać i mieć warunki startowe.
        begin_run(db, run_id, "queue", server_manager)
    except ServerWarming:
        pass          # ponowi retry_autostarts
    except HTTPException as exc:
        if db.one("SELECT 1 FROM runs WHERE id=? AND status='ready'", (run_id,)):
            db.audit("queue", "run.autostart_failed", run_id, {"error": exc.detail})


def retry_autostarts(db, server_manager):
    """Sesje grupowe gotowe wcześniej niż serwer gry ruszają same, gdy serwer potwierdzi warunki (pętla centrali)."""
    for run in db.all("SELECT id FROM runs WHERE status='ready' AND json_extract(scenario,'$.auto_start')=1 "
                      "AND json_extract(scenario,'$.connection') IS NOT NULL "
                      "AND NOT EXISTS (SELECT 1 FROM audit WHERE action='run.autostart_failed' AND target=runs.id)"):
        autostart(db, run["id"], server_manager)


def begin_run(db, run_id, actor_id, server_manager=None):
    """Start przygotowanej sesji: polecenia start_session dla wszystkich uczestników.

    Używane przez przycisk Start i przez kolejkę stanowiska (auto-start po gotowości).
    """
    with db.transaction() as c:
        run = require_row(db, "runs", run_id)
        if run["status"] != "ready":
            raise HTTPException(409, "Wszystkie stanowiska muszą najpierw potwierdzić przygotowanie")
        participants = db.all("SELECT * FROM attempts WHERE run_id=?", (run_id,))
        for p in participants:
            source = require_row(db, "stations", p["station_id"])
            if not source["last_seen"] or time.time() - source["last_seen"] > 12:
                raise HTTPException(409, "Uczestnik utracił połączenie")
        scenario = json.loads(run["scenario"])
        if scenario.get("connection") and server_manager is not None:
            # Bariera startu: serwer działa i potwierdził warunki startowe (audyt A03).
            status = getattr(server_manager, "status", lambda run_id: None)(run_id)
            if status and not status["alive"]:
                raise HTTPException(409, "Proces serwera AC nie działa; zakończ sesję i sprawdź server.log w .local/live/server-backups")
            rain = (status or {}).get("rain") or {}
            if rain.get("state") == "pending":
                raise ServerWarming(409, "Serwer AC jeszcze ustawia warunki startowe; spróbuj za kilka sekund")
            if rain.get("state") == "failed":
                raise HTTPException(409, "Serwer AC nie ustawił warunków startowych: " + rain.get("error", "brak szczegółów"))
        exercise = require_row(db, "exercises", run["exercise_id"])
        from .coaching import coach_payload
        for p in participants:
            from .controls import effective
            coach = coach_payload(db, p, run, exercise)
            c.execute("UPDATE attempts SET reference_ms=? WHERE id=?",
                      (((coach["reference"] or {}).get("trace") or {}).get("time_ms"), p["id"]))
            enqueue(c, p["station_id"], "start_session", {"run_id": run_id, "attempt_id": p["id"],
                                                          "scenario": station_scenario(scenario, p["station_id"]),
                                                          "coach": coach,
                                                          # Sterowanie z panelu (stanowisko + kursant) – agent zapisze je przed grą.
                                                          "controls": effective(db, p["station_id"], p["trainee_id"])},
                    ttl=120)
        c.execute("UPDATE runs SET status='starting' WHERE id=?", (run_id,))
        db.audit(actor_id, "run.start", run_id, conn=c)


COMMAND_NAMES = {"prepare_session": "przygotowanie", "start_session": "uruchomienie gry", "stop_session": "zatrzymanie",
                 "set_weather": "zmiana pogody", "race_start": "sygnał startu", "set_assist": "zmiana ABS/TC",
                 "pit_call": "wezwanie do boksu", "pit_cancel": "odwołanie wezwania do boksu"}


def run_issues(db, run_id):
    """Ostatni problem każdego stanowiska sesji (nieudane polecenie z powodem) – do wyświetlenia przy sesji."""
    rows = db.all("SELECT c.kind,c.status,c.result,s.name AS station FROM commands c JOIN stations s ON s.id=c.station_id "
                  "WHERE json_extract(c.payload,'$.run_id')=? AND c.status IN ('failed','rejected','unknown','expired') "
                  "ORDER BY c.created DESC", (run_id,))
    issues, seen = [], set()
    for row in rows:
        if row["station"] in seen or row["kind"] not in COMMAND_NAMES:
            continue
        seen.add(row["station"])
        error = json.loads(row["result"] or "{}").get("error") or "brak szczegółów"
        if error == "Anulowane przez instruktora":
            continue
        issues.append({"station": row["station"], "step": COMMAND_NAMES[row["kind"]], "status": row["status"], "error": error})
    failed = db.one("SELECT detail FROM audit WHERE action='run.autostart_failed' AND target=? ORDER BY created DESC LIMIT 1", (run_id,))
    if failed and db.one("SELECT 1 FROM runs WHERE id=? AND status='ready'", (run_id,)):
        issues.append({"station": "Sesja", "step": "automatyczny start", "status": "failed",
                       "error": json.loads(failed["detail"]).get("error") or "brak szczegółów"})
    return issues


INSERT_EXERCISE = ("INSERT INTO exercises(id,revision,title,track_id,car,conditions,duration,mode,hardware_profile,car_settings,drill,created) "
                   "VALUES (?,?,?,?,?,?,?,?,?,?,?,(julianday('now')-2440587.5)*86400.0)")


def register_training_routes(app, db):
    @app.get("/api/tracks")
    def tracks(actor=Depends(user)):
        return [decode_track(row) for row in db.all("SELECT * FROM tracks ORDER BY name")]

    @app.post("/api/tracks", status_code=201)
    def add_track(body: TrackCreate, actor=Depends(instructor)):
        if db.one("SELECT id FROM tracks WHERE id=?", (body.id,)):
            raise HTTPException(409, "Ta wersja toru już istnieje; nadaj nowy identyfikator")
        with db.transaction() as c:
            c.execute("INSERT INTO tracks(id,name,layout,length,geometry,sections,version,source,game_id) VALUES (?,?,?,?,?,?,?,?,?)",
                      (body.id, body.name, body.layout, body.length, dump(body.geometry), dump([s.model_dump() for s in body.sections]), body.version, body.source, body.game_id or body.id))
            db.audit(actor["id"], "track.import", body.id, {"version": body.version}, c)
        return {"id": body.id}

    @app.get("/api/exercises")
    def exercises(actor=Depends(user)):
        rows = db.all("SELECT e.*,t.name AS track_name,t.layout FROM exercises e JOIN tracks t ON t.id=e.track_id WHERE e.kind='scenario' ORDER BY e.title")
        for row in rows:
            row["archived"] = bool(row["archived"])
            used = db.one("SELECT COUNT(*) AS n,MAX(created) AS last FROM runs WHERE exercise_id=?", (row["id"],))
            row["runs"], row["last_used"] = used["n"], used["last"]
            row["conditions"] = json.loads(row["conditions"])
            row["hardware_profile"] = json.loads(row["hardware_profile"]) if row["hardware_profile"] else None
            row["car_settings"] = json.loads(row["car_settings"]) if row["car_settings"] else None
            row["drill"] = json.loads(row["drill"]) if row["drill"] else None
            row["reference"] = db.one("SELECT attempt_id,lap FROM exercise_references WHERE exercise_id=?", (row["id"],))
        return rows

    @app.post("/api/exercises", status_code=201)
    def add_exercise(body: ExerciseCreate, actor=Depends(instructor)):
        require_row(db, "tracks", body.track_id)
        row_id = uid()
        with db.transaction() as c:
            c.execute(INSERT_EXERCISE, (row_id, 1, *exercise_values(body)))
            db.audit(actor["id"], "exercise.create", row_id, body.model_dump(), c)
        return {"id": row_id}

    def exercise_values(body):
        return (body.title, body.track_id, body.car, dump(body.conditions.model_dump()), body.duration, body.mode,
                dump(body.hardware_profile.model_dump()) if body.hardware_profile else None,
                dump(body.car_settings.model_dump()) if body.car_settings else None,
                dump(body.drill.model_dump()) if body.drill else None)

    def same_setup(old, body):
        """Czy tor, auto, warunki, czas, tryb, profil i ustawienia auta są takie same (porównanie modeli, nie tekstu JSON)."""
        stored = json.loads(old["conditions"])
        # Starsze scenariusze mogły mieć temperaturę toru, której gra i tak nie ustawia.
        stored["road_temp"] = max(0, min(stored.get("road_temp", 29), TEMP_MAX_C))
        stored["air_temp"] = max(0, min(stored.get("air_temp", 22), TEMP_MAX_C))
        conditions = Conditions.model_validate(stored).model_dump()
        profile = json.loads(old["hardware_profile"]) if old["hardware_profile"] else None
        new_profile = body.hardware_profile.model_dump() if body.hardware_profile else None
        settings = CarSettings.model_validate(json.loads(old["car_settings"])).model_dump() if old["car_settings"] else None
        new_settings = body.car_settings.model_dump() if body.car_settings else None
        drill = json.loads(old["drill"]) if old["drill"] else None
        return (old["track_id"], old["car"], conditions, old["duration"], old["mode"], profile, settings, drill) == \
            (body.track_id, body.car, body.conditions.model_dump(), body.duration, body.mode, new_profile, new_settings,
             body.drill.model_dump() if body.drill else None)

    def open_plan_items(c, exercise_id):
        """Pozycje planów, które można świadomie przenieść na inną rewizję: niezaczęte, bez aktywnej próby."""
        rows = c.execute("SELECT i.id,i.title,i.status,i.sequence,p.title AS plan_title,u.name AS trainee_name FROM plan_items i "
                         "JOIN plans p ON p.id=i.plan_id JOIN users u ON u.id=p.trainee_id WHERE i.exercise_id=? "
                         "AND i.status IN ('planned','ready','repeat','cut') AND NOT EXISTS (SELECT 1 FROM attempts a WHERE a.plan_item_id=i.id "
                         "AND a.status IN ('preparing','ready','running','stopping','attention')) ORDER BY u.name,i.sequence",
                         (exercise_id,)).fetchall()
        return [dict(r) for r in rows]

    @app.put("/api/exercises/{exercise_id}")
    def edit_exercise(exercise_id: str, body: ExerciseUpdate, actor=Depends(instructor)):
        """Edycja scenariusza. Bez przejazdów - zmiana w miejscu. Z przejazdami - nowa rewizja.

        Przejazdy zapisują kopię scenariusza, ale rekordy osobiste, wzorzec i zaliczenia liczą się per ćwiczenie,
        więc zmiana toru, auta lub warunków po pierwszym przejeździe tworzy nową rewizję (nowy identyfikator),
        a stara trafia do archiwum. Pozycje planów zostają przy starej wersji; instruktor przenosi wybrane
        przez /migrate (audyt A01). Sama zmiana nazwy nie tworzy rewizji.
        """
        require_row(db, "tracks", body.track_id)
        values = exercise_values(body)
        with db.transaction() as c:
            # Sprawdzenia w tej samej transakcji co zapis: dwa formularze nie utworzą dwóch rewizji (A04).
            raw = c.execute("SELECT * FROM exercises WHERE id=?", (exercise_id,)).fetchone()
            if not raw or raw["kind"] != "scenario":
                raise HTTPException(404, "Nie znaleziono scenariusza")
            old = dict(raw)
            if old["archived"]:
                hint = " Aktualna wersja: " + old["successor_id"] + "." if old["successor_id"] else ""
                raise HTTPException(409, "Ta wersja scenariusza jest w archiwum; edytuj aktualną albo najpierw ją przywróć." + hint)
            if body.expected_revision is not None and body.expected_revision != old["revision"]:
                raise HTTPException(409, "Ktoś zmienił ten scenariusz po otwarciu formularza (rewizja "
                                         f"{old['revision']}). Odśwież listę i wprowadź zmiany ponownie.")
            if c.execute("SELECT id FROM runs WHERE exercise_id=? AND status NOT IN ('completed','interrupted') LIMIT 1", (exercise_id,)).fetchone():
                raise HTTPException(409, "Sesja z tym scenariuszem trwa; zakończ ją przed edycją.")
            used = c.execute("SELECT id FROM runs WHERE exercise_id=? LIMIT 1", (exercise_id,)).fetchone()
            only_title = same_setup(old, body)
            if not used or only_title:
                c.execute("UPDATE exercises SET title=?,track_id=?,car=?,conditions=?,duration=?,mode=?,hardware_profile=?,car_settings=?,drill=?,"
                          "revision=revision+? WHERE id=?", (*values, 0 if only_title else 1, exercise_id))
                if not only_title:
                    c.execute("DELETE FROM exercise_references WHERE exercise_id=?", (exercise_id,))
                db.audit(actor["id"], "exercise.update", exercise_id, body.model_dump(), c)
                return {"id": exercise_id, "new_revision": False, "open_items": []}
            row_id = uid()
            c.execute(INSERT_EXERCISE, (row_id, old["revision"] + 1, *values))
            c.execute("UPDATE exercises SET archived=1,successor_id=? WHERE id=?", (row_id, exercise_id))
            db.audit(actor["id"], "exercise.revision", row_id, {"previous": exercise_id, **body.model_dump()}, c)
            items = open_plan_items(c, exercise_id)
        return {"id": row_id, "new_revision": True, "previous_id": exercise_id, "open_items": items}

    @app.get("/api/exercises/{exercise_id}/open-items")
    def exercise_open_items(exercise_id: str, actor=Depends(instructor)):
        require_row(db, "exercises", exercise_id)
        with db.transaction() as c:
            return open_plan_items(c, exercise_id)

    @app.post("/api/exercises/{exercise_id}/migrate")
    def migrate_items(exercise_id: str, body: PlanItemMigration, actor=Depends(instructor)):
        """Jawne przeniesienie wybranych, niezaczętych pozycji planów na inną (aktualną) wersję scenariusza."""
        with db.transaction() as c:
            target = c.execute("SELECT * FROM exercises WHERE id=?", (body.to,)).fetchone()
            if not target or target["kind"] != "scenario" or target["archived"]:
                raise HTTPException(409, "Docelowa wersja scenariusza nie jest dostępna")
            allowed = {i["id"] for i in open_plan_items(c, exercise_id)}
            refused = [i for i in body.plan_item_ids if i not in allowed]
            if refused:
                raise HTTPException(409, "Część pozycji jest w trakcie, zakończona albo należy do innego scenariusza; nie przeniesiono niczego")
            for item in body.plan_item_ids:
                c.execute("UPDATE plan_items SET exercise_id=?,revision=revision+1 WHERE id=?", (body.to, item))
            db.audit(actor["id"], "plan.item.migrate", exercise_id, body.model_dump(), c)
        return {"moved": body.plan_item_ids}

    @app.delete("/api/exercises/{exercise_id}")
    def delete_exercise(exercise_id: str, actor=Depends(instructor)):
        """Usuwa scenariusz bez historii; scenariusz z przejazdami lub w planach trafia do archiwum."""
        row = require_row(db, "exercises", exercise_id)
        if row["kind"] != "scenario":
            raise HTTPException(404, "Nie znaleziono scenariusza")
        with db.transaction() as c:
            if c.execute("SELECT id FROM runs WHERE exercise_id=? AND status NOT IN ('completed','interrupted') LIMIT 1", (exercise_id,)).fetchone():
                raise HTTPException(409, "Scenariusz jest używany w trwającej sesji")
            history = c.execute("SELECT id FROM runs WHERE exercise_id=? LIMIT 1", (exercise_id,)).fetchone() or \
                c.execute("SELECT id FROM plan_items WHERE exercise_id=? LIMIT 1", (exercise_id,)).fetchone()
            if history:
                c.execute("UPDATE exercises SET archived=1 WHERE id=?", (exercise_id,))
            else:
                # Wpisy w kolejkach stanowisk dotyczące usuwanego scenariusza znikają razem z nim.
                c.execute("DELETE FROM station_queue WHERE exercise_id=?", (exercise_id,))
                c.execute("DELETE FROM exercise_references WHERE exercise_id=?", (exercise_id,))
                c.execute("DELETE FROM exercises WHERE id=?", (exercise_id,))
            db.audit(actor["id"], "exercise.archive" if history else "exercise.delete", exercise_id, conn=c)
        return {"ok": True, "archived": bool(history)}

    @app.post("/api/exercises/{exercise_id}/restore")
    def restore_exercise(exercise_id: str, actor=Depends(instructor)):
        require_row(db, "exercises", exercise_id)
        with db.transaction() as c:
            c.execute("UPDATE exercises SET archived=0,kind='scenario' WHERE id=?", (exercise_id,))
            db.audit(actor["id"], "exercise.restore", exercise_id, conn=c)
        return {"ok": True}

    @app.post("/api/exercises/{exercise_id}/reference")
    def set_reference(exercise_id: str, body: ExerciseReference, actor=Depends(instructor)):
        require_row(db, "exercises", exercise_id)
        attempt = require_row(db, "attempts", body.attempt_id)
        run = require_row(db, "runs", attempt["run_id"])
        if run["exercise_id"] != exercise_id or attempt["status"] not in ("completed", "interrupted"):
            raise HTTPException(422, "Wzorzec musi być zakończoną próbą tego ćwiczenia")
        select_lap(split_laps(load_samples(db, body.attempt_id)), body.lap)
        with db.transaction() as c:
            c.execute("INSERT OR REPLACE INTO exercise_references VALUES (?,?,?,?,?)", (exercise_id, body.attempt_id, body.lap, actor["id"], time.time()))
            db.audit(actor["id"], "exercise.reference", exercise_id, body.model_dump(), c)
        return {"ok": True}

    @app.get("/api/runs")
    def runs(actor=Depends(instructor)):
        # Tytuł z migawki sesji: późniejsza zmiana nazwy scenariusza nie zmienia historii (audyt A05).
        rows = db.all("SELECT r.id,r.mode,r.exercise_id,r.status,r.created,r.ended,CASE WHEN r.status IN ('completed','interrupted') "
                      "THEN json_remove(r.scenario,'$.track.geometry') ELSE r.scenario END AS scenario,"
                      "COALESCE(json_extract(r.scenario,'$.title'),e.title) AS title FROM runs r "
                      "JOIN exercises e ON e.id=r.exercise_id ORDER BY r.created DESC LIMIT 100")
        for row in rows:
            row["scenario"] = json.loads(row["scenario"])
            connection = row["scenario"].pop("connection", None)
            server_weather = bool((connection or {}).get("csp_weather"))
            row["participants"] = db.all("SELECT a.id,a.status,a.station_id,a.trainee_id,u.name AS trainee_name,s.name AS station_name FROM attempts a JOIN users u ON u.id=a.trainee_id JOIN stations s ON s.id=a.station_id WHERE a.run_id=?", (row["id"],))
            states = db.all("SELECT s.state FROM attempts a JOIN stations s ON s.id=a.station_id WHERE a.run_id=?", (row["id"],))
            row["weather_control"] = weather_control(row["scenario"].get("mode", row["mode"]), [json.loads(s["state"]).get("capabilities", []) for s in states],
                                                    server_weather and app.state.server_manager.live_weather)
            if row["status"] not in ("completed", "interrupted"):
                # Stan pogody tylko dla aktywnych sesji (panel odświeża listę co 1,5 s).
                from .weather import summary
                row["weather"] = summary(db, row["id"], row["scenario"])
                row["issues"] = run_issues(db, row["id"])
            if connection and row["status"] not in ("completed", "interrupted"):
                status = getattr(app.state.server_manager, "status", lambda run_id: None)(row["id"])
                if status:
                    row["server"] = status
            if row["scenario"].get("race_laps"):
                from .coaching import classification
                row["classification"] = classification(db, row["id"], row["scenario"]["race_laps"])
                from .race import race_info
                row["race"] = race_info(db, row["id"], row["scenario"])
                if row["status"] in ("running", "stopping"):
                    from .extras import live_standings, race_started
                    row["race_started"] = race_started(row["scenario"])
                    row["standings"] = live_standings(app, db, row["id"])
        return rows

    @app.post("/api/runs", status_code=201)
    def create_run(body: RunCreate, actor=Depends(instructor)):
        exercise = require_row(db, "exercises", body.exercise_id)
        if exercise["archived"]:
            raise HTTPException(409, "Scenariusz jest w archiwum; przywróć go albo wybierz aktualną wersję")
        return prepare_run(body, exercise, actor, auto_start=body.auto_start)

    @app.post("/api/runs/{run_id}/repeat", status_code=201)
    def repeat_run(run_id: str, body: RunRepeat, actor=Depends(instructor)):
        """Ta sama sesja jeszcze raz: scenariusz (aktualna wersja), skład, stanowiska i opcje."""
        run = require_row(db, "runs", run_id)
        if run["status"] not in ("completed", "interrupted"):
            raise HTTPException(409, "Sesja jeszcze trwa; zakończ ją przed powtórzeniem")
        from .extras import current_version
        old = json.loads(run["scenario"])
        exercise = current_version(db, run["exercise_id"])
        # Powtórka zachowuje własne ustawienia auta kierowców z poprzedniej sesji.
        own_settings = old.get("car_settings_by_station") or {}
        participants = [{"trainee_id": a["trainee_id"], "station_id": a["station_id"],
                         **({"car_settings": own_settings[a["station_id"]]} if own_settings.get(a["station_id"]) else {})}
                        for a in db.all("SELECT trainee_id,station_id FROM attempts WHERE run_id=? ORDER BY created", (run_id,))]
        options = {k: old[k] for k in ("race_laps", "collisions", "show_rivals", "ghost", "voice", "grid_start", "pit_time_s", "qualify_min", "required_stop") if k in old}
        request = RunCreate(exercise_id=exercise["id"], mode=run["mode"], participants=participants, auto_start=body.auto_start, **options)
        return prepare_run(request, exercise, actor, auto_start=body.auto_start)

    @app.post("/api/runs/quick", status_code=201)
    def quick_run(body: QuickRunCreate, actor=Depends(instructor)):
        """Szybki przejazd bez scenariusza: ukryte ćwiczenie typu 'quick' przechowuje tor, auto i warunki."""
        track = require_row(db, "tracks", body.track_id)
        exercise_id = uid()
        from .content import merged_content
        car = next((c["name"] for c in merged_content(db)["cars"] if c["id"] == body.car), body.car)
        title = (body.title or "").strip() or f"Szybki przejazd · {track['name']} · {car}"
        with db.transaction() as c:
            c.execute("INSERT INTO exercises(id,title,track_id,car,conditions,duration,mode,revision,hardware_profile,kind,car_settings) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (exercise_id, title[:150], body.track_id, body.car, dump(body.conditions.model_dump()), body.duration, "either", 1, None, "quick",
                       dump(body.car_settings.model_dump()) if body.car_settings else None))
        try:
            options = RunCreate(exercise_id=exercise_id, **body.model_dump(include=set(RunCreate.model_fields) - {"exercise_id"}))
            return prepare_run(options, require_row(db, "exercises", exercise_id), actor, auto_start=body.auto_start)
        except Exception:
            with db.transaction() as c:
                if not c.execute("SELECT id FROM runs WHERE exercise_id=?", (exercise_id,)).fetchone():
                    c.execute("DELETE FROM exercises WHERE id=?", (exercise_id,))
            raise

    app.state.quick_run = quick_run

    def c_pending_replay(station_id):
        return db.one("SELECT id FROM commands WHERE station_id=? AND kind='replay_start' AND status IN ('queued','accepted','running') "
                      "AND expires>?", (station_id, time.time()))

    def prepare_run(body, exercise, actor, auto_start=False):
        from .packages_api import installing
        track = decode_track(require_row(db, "tracks", exercise["track_id"]))
        if exercise["mode"] not in (body.mode, "either"):
            raise HTTPException(422, "Ćwiczenie nie obsługuje tego trybu")
        scenario = {"exercise_id": exercise["id"], "revision": exercise["revision"], "track_key": track["id"],
                    "track_id": track["game_id"], "layout": track["layout"], "track": track, "car": exercise["car"],
                    "conditions": json.loads(exercise["conditions"]), "duration": exercise["duration"], "mode": body.mode,
                    "hardware_profile": json.loads(exercise["hardware_profile"]) if exercise["hardware_profile"] else None,
                    "car_settings": json.loads(exercise["car_settings"]) if exercise["car_settings"] else None,
                    "race_laps": body.race_laps, "collisions": body.collisions, "show_rivals": body.show_rivals,
                    "title": exercise["title"], "ghost": body.ghost, "voice": body.voice, "grid_start": body.grid_start or bool(body.qualify_min),
                    "auto_start": auto_start, "pit_time_s": body.pit_time_s if body.race_laps else 0,
                    "qualify_min": body.qualify_min, "required_stop": bool(body.race_laps and body.required_stop),
                    "quick": exercise["kind"] == "quick", "drill": json.loads(exercise["drill"]) if exercise["drill"] else None}
        if any(p.car_settings for p in body.participants):
            # Tylko własne ustawienia kierowców; pozostali jadą z ustawieniami scenariusza.
            scenario["car_settings_by_station"] = {p.station_id: p.car_settings.model_dump()
                                                   for p in body.participants if p.car_settings}
        sources = []
        for p in body.participants:
            source = require_row(db, "stations", p.station_id)
            require_rider(db, p.trainee_id)
            if not source["last_seen"] or time.time() - source["last_seen"] > 12:
                raise HTTPException(409, "Stanowisko " + source["name"] + " jest offline")
            state = json.loads(source["state"])
            if state.get("game") != "idle":
                raise HTTPException(409, "Stanowisko musi być bezczynne")
            if p.plan_item_id:
                item = require_row(db, "plan_items", p.plan_item_id)
                plan = require_row(db, "plans", item["plan_id"])
                if plan["trainee_id"] != p.trainee_id or item["exercise_id"] != exercise["id"] or item["mode"] not in (body.mode, "either"):
                    raise HTTPException(422, "Pozycja planu nie pasuje do kursanta, ćwiczenia lub trybu")
                if item["status"] == "skipped":
                    raise HTTPException(409, "Ten trening jest pominięty w planie. Zmień jego status, żeby go przejechać")
            rain = json.loads(exercise["conditions"]).get("rain", 0)
            # Deszcz zawsze wymaga CSP z WeatherFX na stanowisku: lokalnie steruje nim agent, w grupie - AssettoServer.
            if rain and not source["simulated"] and not can_rain(state):
                raise HTTPException(409, f"{source['name']}: {NO_RAIN}")
            if installing(db, p.station_id):
                raise HTTPException(409, f"{source['name']}: trwa instalacja pakietów – poczekaj, aż stanowisko wróci")
            if c_pending_replay(p.station_id) or state.get("replay"):
                raise HTTPException(409, f"{source['name']} odtwarza teraz przejazd w grze; zakończ odtwarzanie i spróbuj ponownie")
            if not source["simulated"]:
                required = {f"track:{track['game_id']}:{track['layout']}", "car:" + exercise["car"]}
                if not required.issubset(state.get("catalog", [])):
                    raise HTTPException(409, "Stanowisko nie potwierdziło wymaganej zawartości")
            sources.append(source)
        if len({s["simulated"] for s in sources}) > 1:
            raise HTTPException(422, "Sesja nie może łączyć stanowisk demo i rzeczywistych")
        if bool(sources[0]["simulated"]) != (track["source"] == "demo"):
            raise HTTPException(422, "Tor demonstracyjny jest dostępny wyłącznie w demo")
        run_id = uid()
        try:
            with db.transaction() as c:
                # The lock and transaction keep double-clicks and concurrent instructors from reserving a station twice.
                for p in body.participants:
                    busy = c.execute("SELECT id FROM attempts WHERE (station_id=? OR trainee_id=?) AND status IN ('preparing','ready','running','stopping','attention')", (p.station_id, p.trainee_id)).fetchone()
                    if busy:
                        raise HTTPException(409, "Stanowisko lub kursant ma już aktywną próbę")
                if body.mode == "multiplayer" and body.race_laps and not sources[0]["simulated"] and not app.state.server_manager.configured:
                    # Wyścig wirtualny (jak w SimTrainer): każdy jedzie u siebie, klasyfikację liczy centrala z okrążeń.
                    if body.qualify_min:
                        raise HTTPException(409, "Kwalifikacje wymagają wspólnego serwera. Włącz go w Stanowiska → Pakiety i serwer "
                                                 "albo wyłącz kwalifikacje w opcjach sesji")
                    scenario["mode"], scenario["virtual_race"] = "individual", True
                elif body.mode == "multiplayer" and not sources[0]["simulated"]:
                    other = c.execute("SELECT r.id FROM runs r JOIN attempts a ON a.run_id=r.id JOIN stations s ON s.id=a.station_id WHERE r.mode='multiplayer' AND s.simulated=0 AND r.status NOT IN ('completed','interrupted') LIMIT 1").fetchone()
                    if other:
                        raise HTTPException(409, "Zarządzany serwer ma już aktywną lub nieuzgodnioną sesję grupową")
                    # Na wspólnym serwerze wyścig zaczyna się rozgrzewką i rusza na sygnał instruktora (server_manager.start).
                    scenario["grid_start"] = bool(body.race_laps)
                    check_shared_server_rates(scenario, [p.station_id for p in body.participants])
                    if (app.state.group_server.job or {}).get("state") == "running":
                        raise HTTPException(409, "Trwa instalacja serwera sesji grupowych – spróbuj za chwilę")
                    app.state.release_server_ports()
                    try:
                        scenario["connection"] = app.state.server_manager.start(run_id, scenario, body.participants)
                    except (RuntimeError, OSError) as exc:
                        raise HTTPException(409, str(exc))
                c.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)", (run_id, body.mode, exercise["id"], dump(scenario), "preparing", time.time(), None))
                attempts = []
                for p in body.participants:
                    attempt_id = uid()
                    c.execute("INSERT INTO attempts(id,run_id,trainee_id,station_id,plan_item_id,status,created) VALUES (?,?,?,?,?,?,?)", (attempt_id, run_id, p.trainee_id, p.station_id, p.plan_item_id, "preparing", time.time()))
                    enqueue(c, p.station_id, "prepare_session", {"run_id": run_id, "attempt_id": attempt_id,
                                                                 "scenario": station_scenario(scenario, p.station_id)}, ttl=120)
                    attempts.append(attempt_id)
                    attach(c, attempt_id, p.trainee_id, p.plan_item_id)
                db.audit(actor["id"], "run.prepare", run_id, {"attempts": attempts}, c)
        except Exception:
            # Serwer uruchomiony dla sesji, której nie udało się zapisać, nie może zostać bez właściciela.
            if scenario.get("connection"):
                app.state.server_manager.stop(run_id)
            raise
        return {"id": run_id, "attempts": attempts, "status": "preparing"}

    app.state.prepare_run = prepare_run

    @app.post("/api/runs/{run_id}/start")
    def start_run(run_id: str, actor=Depends(instructor)):
        begin_run(db, run_id, actor["id"], app.state.server_manager)
        return {"ok": True}

    def end_run(run_id, actor):
        abandoned = []
        with db.transaction() as c:
            run = require_row(db, "runs", run_id)
            if run["status"] in ("completed", "interrupted"):
                return {"ok": True}
            for p in db.all("SELECT * FROM attempts WHERE run_id=? AND status NOT IN ('completed','interrupted','stopping')", (run_id,)):
                source = require_row(db, "stations", p["station_id"])
                offline = not source["last_seen"] or time.time() - source["last_seen"] > 12
                # Usunięte stanowisko albo ponowne „Zakończ” bez odpowiedzi stanowiska: sesję zamyka centrala,
                # inaczej kursant i stanowisko zostałyby zajęte bez końca.
                if source["archived"] or (p["status"] == "attention" and offline):
                    abandoned.append(p["id"])
                if not source["archived"]:
                    enqueue(c, p["station_id"], "stop_session", {"run_id": run_id, "attempt_id": p["id"]})
                c.execute("UPDATE attempts SET status='stopping' WHERE id=?", (p["id"],))
            c.execute("UPDATE commands SET status='rejected',result=? WHERE kind IN ('start_session','prepare_session') AND json_extract(payload,'$.run_id')=? AND status IN ('queued','accepted')", (dump({"error": "Anulowane przez instruktora"}), run_id))
            c.execute("UPDATE runs SET status='stopping' WHERE id=?", (run_id,))
            if actor["role"] == "instructor":
                stop_for_run(c, run_id)
            db.audit(actor["id"], "run.stop", run_id, conn=c)
        for attempt_id in abandoned:
            close_attempt(db, attempt_id, "Zakończone bez potwierdzenia stanowiska")
        if abandoned and require_row(db, "runs", run_id)["status"] in ("completed", "interrupted"):
            app.state.server_manager.stop(run_id)
        return {"ok": True}

    app.state.stop_run = end_run

    @app.post("/api/runs/{run_id}/stop")
    def stop_run(run_id: str, actor=Depends(instructor)):
        return end_run(run_id, actor)

    @app.post("/api/runs/{run_id}/weather", status_code=202)
    def weather(run_id: str, body: WeatherChange, actor=Depends(instructor)):
        """Zleca zmianę warunków. Odpowiedź nie oznacza wykonania: stan każdej stacji i serwera jest
        w /api/runs (pole weather) i zmienia się, gdy gra potwierdzi wartości (audyt A02/A03/A07)."""
        run = require_row(db, "runs", run_id)
        if run["status"] != "running":
            raise HTTPException(409, "Zmiana pogody wymaga trwającej sesji")
        scenario = json.loads(run["scenario"])
        mode = scenario.get("mode", run["mode"])
        participants = db.all("SELECT a.id AS attempt_id,a.station_id,a.status,s.name,s.simulated,s.state,s.last_seen FROM attempts a "
                              "JOIN stations s ON s.id=a.station_id WHERE a.run_id=?", (run_id,))
        change_id, target, transition = uid(), target_of(body.model_dump()), body.transition
        driving = [p for p in participants if p["status"] == "running"]
        if not driving:
            raise HTTPException(409, "Żaden kursant nie jeździ w tej chwili")
        if all(p["simulated"] for p in participants):
            with db.transaction() as c:
                for p in driving:
                    add_row(c, change_id, run_id, p["station_id"], target, transition, "applied",
                            {"sim": target, "simulated": True, "read_at": time.time()})
                db.audit(actor["id"], "weather.requested", run_id, {"change_id": change_id, **body.model_dump()}, c)
            return {"change_id": change_id, "state": "applied", "simulated": True}
        if mode == "individual":
            # Trening indywidualny albo wyścig wirtualny: równoległe polecenia do wszystkich stanowisk naraz.
            with db.transaction() as c:
                sent = 0
                for p in driving:
                    online = p["last_seen"] and time.time() - p["last_seen"] < 12
                    if not online:
                        add_row(c, change_id, run_id, p["station_id"], target, transition, "failed", {"reason": "Stanowisko offline"})
                    elif "weather.csp" not in json.loads(p["state"]).get("capabilities", []):
                        add_row(c, change_id, run_id, p["station_id"], target, transition, "failed",
                                {"reason": "Brak Custom Shaders Patch z WeatherFX"})
                    elif target["rain"] > 0 and not can_rain(json.loads(p["state"])):
                        add_row(c, change_id, run_id, p["station_id"], target, transition, "failed", {"reason": NO_RAIN})
                    else:
                        command_id = enqueue(c, p["station_id"], "set_weather", {"run_id": run_id, "attempt_id": p["attempt_id"],
                                                                              "change_id": change_id, **body.model_dump()}, ttl=COMMAND_TTL)
                        add_row(c, change_id, run_id, p["station_id"], target, transition, "requested", command_id=command_id)
                        sent += 1
                db.audit(actor["id"], "weather.requested", run_id, {"change_id": change_id, "stations": sent, **body.model_dump()}, c)
            if not sent:
                raise HTTPException(409, "Żadne stanowisko nie może teraz ustawić tych warunków (offline, brak CSP z WeatherFX albo gra nie pokazuje deszczu)")
            return {"change_id": change_id, "state": "requested", "stations": sent}
        # Wspólny serwer: serwer zmienia warunki, a stanowiska raportują, co faktycznie pokazuje gra.
        with db.transaction() as c:
            add_row(c, change_id, run_id, None, target, transition, "requested")
            for p in driving:
                add_row(c, change_id, run_id, p["station_id"], target, transition, "requested")
            db.audit(actor["id"], "weather.requested", run_id, {"change_id": change_id, **body.model_dump()}, c)
        try:
            result = app.state.server_manager.weather(run_id, body.model_dump(), change_id=change_id)
        except Exception as exc:
            with db.transaction() as c:
                c.execute("UPDATE weather_changes SET state='failed',detail=?,updated=? WHERE change_id=?",
                          (dump({"reason": str(exc)}), time.time(), change_id))
                db.audit(actor["id"], "weather.failed", run_id, {"change_id": change_id, "error": str(exc)}, c)
            raise HTTPException(409, "Serwer AC nie przyjął zmiany pogody: " + str(exc))
        state = result.get("state", "applied")
        from .weather import record_server_status
        if state in ("applied", "transitioning"):
            record_server_status(db, change_id, state, {"server": target})
        return {"change_id": change_id, "state": state}

    @app.post("/api/stations/{station_id}/profile")
    def profile(station_id: str, body: HardwareProfile, actor=Depends(instructor)):
        source = require_row(db, "stations", station_id)
        state = json.loads(source["state"])
        if not source["last_seen"] or time.time() - source["last_seen"] > 12 or state.get("game") != "idle":
            raise HTTPException(409, "Zmiana profilu wymaga bezczynnego stanowiska online")
        if "hardware.profile" not in state.get("capabilities", []):
            raise HTTPException(409, "Agent nie udostępnia konfiguracji sprzętu")
        with db.transaction() as c:
            if c.execute("SELECT id FROM attempts WHERE station_id=? AND status IN ('preparing','ready','running','stopping','attention')", (station_id,)).fetchone():
                raise HTTPException(409, "Stanowisko jest zarezerwowane do sesji")
            command = enqueue(c, station_id, "hardware_profile", body.model_dump())
            db.audit(actor["id"], "hardware.profile", station_id, body.model_dump(), c)
        return {"command_id": command, "status": "queued"}

    @app.get("/api/attempts")
    def attempts(actor=Depends(user)):
        query = "SELECT a.*,u.name AS trainee_name,u.role='instructor' AS by_instructor,s.name AS station_name,COALESCE(json_extract(r.scenario,'$.title'),e.title) AS exercise_title,r.mode," + LIGHT_SCENARIO + " FROM attempts a JOIN users u ON u.id=a.trainee_id JOIN stations s ON s.id=a.station_id JOIN runs r ON r.id=a.run_id JOIN exercises e ON e.id=r.exercise_id"
        args = ()
        if actor["role"] == "trainee":
            query += " WHERE (a.trainee_id=? OR a.id IN (SELECT attempt_id FROM exercise_references) OR a.id IN (SELECT attempt_id FROM shared_laps WHERE trainee_id=?))"
            args = (actor["id"], actor["id"])
        rows = db.all(query + " ORDER BY a.created DESC LIMIT 200", args)
        for row in rows:
            for key in ("config", "result", "scenario"):
                row[key] = json.loads(row[key])
            row["by_instructor"] = bool(row["by_instructor"])
            row["scenario"].pop("connection", None)
            summary = json.loads(row.pop("summary") or "{}")
            row["next_goal"] = row["goal"] or summary.get("goal")
            row["criteria_met"] = met(db, row) if row["status"] in ("completed", "interrupted") and not row["result"].get("decision") else None
            row["sample_count"] = db.one("SELECT COALESCE(SUM(count),0) AS n FROM telemetry_chunks WHERE attempt_id=?", (row["id"],))["n"]
            row["best"], row["void"] = best_times(db, row["id"])
            if actor["role"] == "trainee" and row["trainee_id"] != actor["id"]:
                shared = open_lap(db, row["id"], actor["id"])
                own = db.one("SELECT 1 FROM shared_laps WHERE attempt_id=? AND trainee_id=?", (row["id"], actor["id"]))
                row.update(trainee_id="reference", trainee_name=f"Instruktor: {row['trainee_name']}" if own else "Wzorzec instruktora", station_name="Stanowisko wzorca", plan_item_id=None,
                           goal=None, next_goal=None, criteria_met=None,
                           note="", result={}, config={}, shared_lap=shared["lap"] if shared else None)
        return rows

    @app.get("/api/attempts/{attempt_id}/laps")
    def laps(attempt_id: str, actor=Depends(user)):
        can_read_attempt(db, attempt_id, actor)
        only = shared_lap(db, attempt_id, actor)
        return [{k: v for k, v in lap.items() if k != "points"} for lap in timed_laps(db, attempt_id)
                if only is None or lap["lap"] == only]

    @app.get("/api/attempts/{attempt_id}/analysis")
    def analysis(attempt_id: str, reference_id: str | None = None, lap: int | None = None,
                 reference_lap: int | None = None, actor=Depends(user)):
        own = can_read_attempt(db, attempt_id, actor)
        target = can_read_attempt(db, reference_id or attempt_id, actor)
        # Cudza próba (wzorzec) tylko na zatwierdzonym okrążeniu, niezależnie od parametrów zapytania.
        own_only, target_only = shared_lap(db, attempt_id, actor), shared_lap(db, reference_id or attempt_id, actor)
        if own_only is not None:
            lap = own_only
        if target_only is not None:
            reference_lap = target_only
        a = json.loads(require_row(db, "runs", own["run_id"])["scenario"])
        b = json.loads(require_row(db, "runs", target["run_id"])["scenario"])
        if any(a.get(k) != b.get(k) for k in ("track_key", "layout")) or a["track"]["version"] != b["track"]["version"]:
            raise HTTPException(422, "Porównanie wymaga tego samego toru, layoutu i wersji sekcji")
        warnings = []
        for key, label in (("car", "Różne samochody"), ("conditions", "Różne warunki początkowe")):
            if a[key] != b[key]:
                warnings.append(label)
        if station_car_settings(a, own["station_id"]) != station_car_settings(b, target["station_id"]):
            warnings.append("Różne ustawienia auta (opony, zużycie, paliwo, uszkodzenia lub asysty)")
        def comparable_config(raw):
            config = json.loads(raw)
            result = {k: config.get(k) for k in ("track_id", "layout", "car", "game_version", "shared_version", "assists", "assists_file_sha256", "conditions_requested", "car_applied")}
            hardware = config.get("hardware", {})
            result["hardware"] = {k: hardware.get(k) for k in ("firmware", "degrees", "strength", "max_strength")}
            return result
        if comparable_config(own["config"]) != comparable_config(target["config"]):
            warnings.append("Różnice lub niepełna zgodność zapisanej konfiguracji klientów")
        if a["track"]["source"] != "demo":
            config = json.loads(own["config"])
            confirmation = config.get("conditions_confirmation")
            if confirmation == "uncertain":
                warnings.append("Warunki startowe niepewne: " + (config.get("weather_note") or "gra nie potwierdziła efektu"))
            read = config.get("conditions_read")
            if read:
                warnings += ["Inne warunki niż w scenariuszu: " + text for text in read.get("issues") or []]
            elif confirmation not in ("verified", "uncertain"):
                warnings.append("Warunki startowe pochodzą z konfiguracji; gra ich nie potwierdziła odczytem")
            car_check = config.get("car_confirmation")
            if car_check and car_check.get("state") == "mismatch":
                warnings.append("Ustawienia auta niezgodne ze scenariuszem: " + "; ".join(car_check.get("issues", [])))
        changed = analysis_warning(db, list({own["run_id"], target["run_id"]}))
        legacy = db.one("SELECT id FROM audit WHERE action IN ('weather.changed','weather.requested') AND target IN (?,?) LIMIT 1",
                        (own["run_id"], target["run_id"]))
        if changed or legacy:
            warnings.append(changed or "Warunki zmieniały się podczas jazdy; sprawdź dziennik pogody")
        own_laps = timed_laps(db, attempt_id)
        target_id = reference_id or attempt_id
        current = reference = None
        try:
            current = select_lap(own_laps, lap, any_usable=True)
            reference = select_lap(own_laps if target_id == attempt_id else timed_laps(db, target_id), reference_lap)
        except HTTPException:
            pass
        from .live_car import lap_warnings
        if current is None or reference is None or (target_id == attempt_id and reference["lap"] == current["lap"]):
            # Brak drugiego okrążenia do porównania (albo wybrane niepełne/nieważne): analiza jednego okrążenia.
            from .telemetry import analyze_single, pick_single_lap
            single = current if current is not None and reference is not None else pick_single_lap(own_laps, lap)
            result = analyze_single(single, a["track"]["sections"], a["track"]["length"])
            notes = ["Analiza jednego okrążenia – brak drugiego pełnego okrążenia do porównania"]
            if result["partial"]:
                notes.append(f"Okrążenie niepełne: dane od {result['coverage'][0] * 100:.0f}% do {result['coverage'][1] * 100:.0f}% "
                             "długości toru; sekcje poza tym fragmentem pominięto")
            if not result["valid"]:
                notes.append("Okrążenie niezaliczone: " + (single.get("reason") or "poza torem") + " – czas nie wchodzi do rankingu")
            warnings = notes + [w for w in warnings if not w.startswith(("Różne", "Różnice"))]
            warnings += lap_warnings(db, attempt_id, single["lap"], attempt_id, single["lap"])
            return {**result, "track": a["track"], "warnings": warnings, "attempt_id": attempt_id,
                    "reference_id": attempt_id, "simulated": a["track"]["source"] == "demo"}
        warnings += lap_warnings(db, attempt_id, current["lap"], target_id, reference["lap"])
        return {**analyze(current, reference, a["track"]["sections"], a["track"]["length"]), "track": a["track"],
                "warnings": warnings, "attempt_id": attempt_id, "reference_id": target_id,
                "simulated": a["track"]["source"] == "demo"}

    @app.get("/api/attempts/{attempt_id}/export")
    def export(attempt_id: str, actor=Depends(user)):
        record = can_read_attempt(db, attempt_id, actor, whole=True)
        scenario = json.loads(require_row(db, "runs", record["run_id"])["scenario"])
        scenario.pop("connection", None)
        return {"schema": "racecoach.telemetry.v1", "attempt_id": attempt_id, "scenario": scenario,
                "config": json.loads(record["config"]), "samples": load_samples(db, attempt_id)}

    # Ekran stanowiska korzysta z tych samych odczytów (po sprawdzeniu, że stanowisko może widzieć próbę).
    app.state.attempt_handlers = {**getattr(app.state, "attempt_handlers", {}), "laps": laps, "analysis": analysis,
                                  "export": export, "list": attempts}

    @app.post("/api/attempts/{attempt_id}/review")
    def review(attempt_id: str, body: AttemptReview, actor=Depends(instructor)):
        record = require_row(db, "attempts", attempt_id)
        if record["status"] not in ("completed", "interrupted", "failed"):
            raise HTTPException(409, "Ocena wymaga zakończenia próby")
        run = require_row(db, "runs", record["run_id"])
        updated = False
        with db.transaction() as c:
            result = {"decision": body.decision, "reviewer": actor["id"], "reviewed_at": time.time()}
            if record["plan_item_id"] and body.decision != "none":
                item = c.execute("SELECT exercise_id FROM plan_items WHERE id=?", (record["plan_item_id"],)).fetchone()
                # Zaliczenie dotyczy tylko tej wersji ćwiczenia, którą kursant faktycznie przejechał (A01).
                if item and item["exercise_id"] == run["exercise_id"]:
                    c.execute("UPDATE plan_items SET status=? WHERE id=?", (body.decision, record["plan_item_id"]))
                    updated = True
                else:
                    result["plan_item_skipped"] = "Pozycja planu wskazuje teraz inną wersję scenariusza"
            c.execute("UPDATE attempts SET note=?,result=? WHERE id=?", (body.note, dump(result), attempt_id))
            if body.goal is not None:
                c.execute("UPDATE attempts SET goal=? WHERE id=?", (body.goal.strip() or None, attempt_id))
            db.audit(actor["id"], "attempt.review", attempt_id, {**body.model_dump(), "plan_item_updated": updated}, c)
        return {"ok": True, "plan_item_updated": updated,
                "warning": None if updated or not record["plan_item_id"] or body.decision == "none" else
                "Ocena zapisana przy próbie. Pozycja planu dotyczy już innej wersji scenariusza, więc jej status się nie zmienił."}

    @app.post("/api/agent/attempts/{attempt_id}/telemetry")
    def ingest(attempt_id: str, body: TelemetryBatch, source=Depends(station)):
        record = require_row(db, "attempts", attempt_id)
        if record["station_id"] != source["id"]:
            raise HTTPException(403, "Próba należy do innego stanowiska")
        # Delayed uploads are accepted after completion so an offline buffer can drain.
        inserted = store_chunk(db, attempt_id, body.chunk_id, [s.model_dump(exclude_none=True) for s in body.samples])
        return {"ok": True, "inserted": inserted, "last_seq": body.samples[-1].seq}

    @app.post("/api/agent/attempts/{attempt_id}/finish")
    def finish(attempt_id: str, body: AttemptFinish, source=Depends(station)):
        record = require_row(db, "attempts", attempt_id)
        if record["station_id"] != source["id"]:
            raise HTTPException(403, "Próba należy do innego stanowiska")
        finish_attempt(db, attempt_id, body.status, body.config, body.note)
        if body.summary:
            # Także gdy próbę zamknął wcześniej instruktor, a stanowisko odezwało się później.
            with db.transaction() as c:
                c.execute("UPDATE attempts SET summary=? WHERE id=?", (dump(body.summary), attempt_id))
        run = require_row(db, "runs", record["run_id"])
        if run["status"] in ("completed", "interrupted"):
            app.state.server_manager.stop(run["id"])
        return {"ok": True}
