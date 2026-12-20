"""Weekend wyścigowy: rozgrzewka, kwalifikacje, wyścig i kary.

Wszystkie etapy to jedna sesja serwera gry, a kolejność na polach ustala gra. Stanowiska zgłaszają możliwe przewinienia
(start przed sygnałem, ścięcie toru z zyskiem, kontakt, brak obowiązkowego postoju) jako propozycje. O karze decyduje
instruktor: zatwierdza ją, odrzuca albo dodaje własną. Kara to sekundy doliczane do czasu wyścigu. Dopóki jakaś propozycja
czeka na decyzję, wynik jest wstępny. Kursant widzi tylko zatwierdzone kary.
"""
from __future__ import annotations

import json
import time

from fastapi import Depends, HTTPException

from .accounts import PUBLIC_NAME
from .app import instructor, require_row, station
from .db import dump, uid
from .models import PenaltyCreate, PenaltyDecision, RaceEvents

# Rodzaj przewinienia: (nazwa, domyślna kara w sekundach).
OFFENCES = {"jump_start": ("Falstart", 10), "cut": ("Ścięcie toru", 3), "contact": ("Kontakt z autem", 5),
            "no_stop": ("Brak obowiązkowego postoju", 30), "own": ("Kara instruktora", 5)}
PAIR_S = 4.0        # ten sam kontakt zgłaszają oba auta; zegary stanowisk różnią się o ułamki sekundy
SAME_S = 1.0        # ponowna wysyłka z kolejki offline
STANDINGS_S = .5    # kolejność liczona raz dla wszystkich stanowisk, które pytają w tej samej chwili


def stage_of(scenario):
    """"practice", "qualify", "race" albo None, gdy sesja nie jest wyścigiem."""
    if not scenario.get("race_laps"):
        return None
    if not scenario.get("grid_start") or scenario.get("race_started_at"):
        return "race"
    return "qualify" if scenario.get("qualify_started_at") else "practice"


def update_scenario(c, run_id, **values):
    """Dopisuje do scenariusza sesji chwile startu etapów. Raz zapisana chwila się nie zmienia."""
    scenario = json.loads(c.execute("SELECT scenario FROM runs WHERE id=?", (run_id,)).fetchone()[0])
    new = {k: v for k, v in values.items() if not scenario.get(k)}
    if new:
        scenario.update(new)
        c.execute("UPDATE runs SET scenario=? WHERE id=?", (dump(scenario), run_id))
    return scenario


def note_stage(db, station_id, coach):
    """Serwer gry sam przechodzi z kwalifikacji do wyścigu, więc etap bierzemy z gry na stanowiskach."""
    stage = ((coach or {}).get("race") or {}).get("stage")
    if stage not in ("qualify", "race"):
        return
    row = db.one("SELECT r.id,r.scenario FROM attempts a JOIN runs r ON r.id=a.run_id WHERE a.station_id=? AND a.status='running' "
                 "ORDER BY a.created DESC LIMIT 1", (station_id,))
    scenario = json.loads(row["scenario"]) if row else {}
    if not scenario.get("race_laps") or not scenario.get("grid_start"):
        return
    key = "race_started_at" if stage == "race" else "qualify_started_at"
    if scenario.get(key) or (stage == "qualify" and (not scenario.get("qualify_min") or scenario.get("race_started_at"))):
        return
    with db.transaction() as c:
        update_scenario(c, row["id"], **{key: time.time()})


# ---------------------------------------------------------------- propozycje kar

def propose(c, attempt_id, kind, at, lap=None, progress=None, reason="", other_id=None):
    """Zapisuje propozycję kary; to samo zdarzenie zgłoszone ponownie nie tworzy drugiej."""
    once = kind in ("jump_start", "no_stop")
    if c.execute("SELECT 1 FROM penalties WHERE attempt_id=? AND kind=? AND auto=1" + ("" if once else " AND ABS(at-?)<?"),
                 (attempt_id, kind) + (() if once else (at, SAME_S))).fetchone():
        return
    c.execute("INSERT INTO penalties(id,attempt_id,other_id,kind,seconds,status,lap,reason,at,progress,auto,created) VALUES (?,?,?,?,?,?,?,?,?,?,1,?)",
              (uid(), attempt_id, other_id, kind, OFFENCES[kind][1], "proposed", lap, reason, at, progress, time.time()))


def propose_contact(c, record, at, lap, progress, other_id):
    """Jeden kontakt = jedna propozycja, choć zgłaszają go oba stanowiska. Winnego wskazuje instruktor."""
    own = record["id"]
    for row in c.execute("SELECT p.id,p.attempt_id,p.other_id FROM penalties p JOIN attempts a ON a.id=p.attempt_id "
                         "WHERE a.run_id=? AND p.kind='contact' AND ABS(p.at-?)<?", (record["run_id"], at, PAIR_S)).fetchall():
        pair = {row["attempt_id"], row["other_id"]}
        if own in pair and (other_id is None or other_id in pair or None in pair):
            if None in pair and other_id:
                c.execute("UPDATE penalties SET other_id=? WHERE id=?", (other_id, row["id"]))
            return
        if None in pair and other_id in pair:
            c.execute("UPDATE penalties SET other_id=? WHERE id=?", (own, row["id"]))
            return
    propose(c, own, "contact", at, lap, progress, other_id=other_id)


def check_stop(c, attempt_id, scenario):
    """Po ostatnim okrążeniu wyścigu: czy był obowiązkowy postój (fakt ``stop`` zapisuje stanowisko)."""
    if not scenario.get("required_stop") or not scenario.get("race_laps"):
        return
    laps = c.execute("SELECT facts FROM laps WHERE attempt_id=? AND outlap=0 AND COALESCE(race_lap,1)=1 ORDER BY lap_no LIMIT ?",
                     (attempt_id, scenario["race_laps"])).fetchall()
    if len(laps) >= scenario["race_laps"] and not any(json.loads(l["facts"] or "{}").get("stop") for l in laps):
        propose(c, attempt_id, "no_stop", time.time(), scenario["race_laps"])


def describe(row):
    return {**row, "auto": bool(row["auto"]), "title": OFFENCES[row["kind"]][0]}


def run_penalties(db, run_id):
    rows = db.all(f"SELECT p.id,p.attempt_id,p.other_id,p.kind,p.seconds,p.status,p.lap,p.reason,p.at,p.progress,p.auto,{PUBLIC_NAME} AS name "
                  "FROM penalties p JOIN attempts a ON a.id=p.attempt_id JOIN users u ON u.id=a.trainee_id WHERE a.run_id=? ORDER BY p.at,p.created", (run_id,))
    names = {a["id"]: a["name"] for a in db.all(f"SELECT a.id,{PUBLIC_NAME} AS name FROM attempts a JOIN users u ON u.id=a.trainee_id WHERE a.run_id=?", (run_id,))}
    return [describe({**row, "other_name": names.get(row["other_id"])}) for row in rows]


def approved(db, attempt_id):
    """Kary widoczne dla kursanta."""
    return [{"id": r["id"], "title": OFFENCES[r["kind"]][0], "seconds": r["seconds"], "lap": r["lap"], "reason": r["reason"]} for r in
            db.all("SELECT id,kind,seconds,lap,reason FROM penalties WHERE attempt_id=? AND status='approved' ORDER BY at", (attempt_id,))]


def is_provisional(db, run_id):
    return bool(db.one("SELECT 1 FROM penalties p JOIN attempts a ON a.id=p.attempt_id WHERE a.run_id=? AND p.status='proposed' LIMIT 1", (run_id,)))


# ---------------------------------------------------------------- wyniki

def qualifying(db, run_id):
    """Kolejność kwalifikacji: najlepsze zaliczone okrążenie; bez czasu na końcu."""
    rows = db.all(f"SELECT a.id AS attempt_id,{PUBLIC_NAME} AS name,COUNT(l.lap_no) AS laps,MIN(CASE WHEN l.valid=1 THEN l.time_ms END) AS best_ms "
                  "FROM attempts a JOIN users u ON u.id=a.trainee_id LEFT JOIN laps l ON l.attempt_id=a.id AND l.stage='qualify' AND l.outlap=0 "
                  "WHERE a.run_id=? GROUP BY a.id ORDER BY a.created", (run_id,))
    rows.sort(key=lambda r: (r["best_ms"] is None, r["best_ms"] or 0))
    for position, row in enumerate(rows, 1):
        row["position"] = position
        row["gap_ms"] = row["best_ms"] - rows[0]["best_ms"] if position > 1 and row["best_ms"] else None
    return rows


GAME_PENALTY = {"pits": "obowiązkowy zjazd do boksu", "drive": "przejazd przez aleję", "slow": "zwolnienie", "black": "czarna flaga"}


def game_penalties(db, run_id):
    """Kary, które nałożyła sama gra i które jeszcze trwają – z sygnału życia stanowisk."""
    found = []
    for row in db.all(f"SELECT a.id,a.station_id,{PUBLIC_NAME} AS name,s.state,s.last_seen FROM attempts a JOIN users u ON u.id=a.trainee_id "
                      "JOIN stations s ON s.id=a.station_id WHERE a.run_id=? AND a.status='running'", (run_id,)):
        state = json.loads(row["state"] or "{}")
        penalty = ((state.get("coach") or {}).get("race") or {}).get("game_penalty")
        if penalty and state.get("active_attempt") == row["id"] and time.time() - (row["last_seen"] or 0) < 12:
            found.append({"attempt_id": row["id"], "name": row["name"], "type": penalty["type"], "param": penalty["param"], "liftable": bool(penalty.get("liftable")),
                          "title": GAME_PENALTY.get(penalty["type"], "kara gry")})
    return found


def race_info(db, run_id, scenario):
    """Etap, kary i kwalifikacje do karty sesji w panelu."""
    stage = stage_of(scenario)
    penalties = run_penalties(db, run_id)
    info = {"stage": stage, "penalties": penalties, "provisional": any(p["status"] == "proposed" for p in penalties)}
    if stage == "race":
        info["game_penalties"] = game_penalties(db, run_id)
    if scenario.get("qualify_min"):
        info["qualifying"] = qualifying(db, run_id)
        started = scenario.get("qualify_started_at")
        info["qualify_ends"] = started + scenario["qualify_min"] * 60 if started and stage == "qualify" else None
    return info


def attempt_result(db, attempt):
    """Wynik wyścigu w podsumowaniu jazdy; None poza wyścigiem i przed jego ukończeniem."""
    from .coaching import classification
    scenario = json.loads(require_row(db, "runs", attempt["run_id"])["scenario"])
    if not scenario.get("race_laps"):
        return None
    table = classification(db, attempt["run_id"], scenario["race_laps"])
    mine = next((r for r in table if r["attempt_id"] == attempt["id"]), None)
    if not mine or not mine["laps"]:
        return None
    return {"position": mine["position"], "drivers": len(table), "finished": mine["finished"], "total_ms": mine["total_ms"],
            "penalty_s": mine["penalty_s"], "penalties": approved(db, attempt["id"]), "provisional": is_provisional(db, attempt["run_id"])}


def station_race(app, db, station_id):
    """Dane do okienka wyścigu i komentarza na stanowisku (odpowiedź na sygnał życia)."""
    row = db.one("SELECT a.id,a.run_id,r.scenario FROM attempts a JOIN runs r ON r.id=a.run_id WHERE a.station_id=? AND a.status='running' "
                 "AND json_extract(r.scenario,'$.race_laps') IS NOT NULL ORDER BY a.created DESC LIMIT 1", (station_id,))
    if not row:
        return None
    scenario = json.loads(row["scenario"])
    stage = stage_of(scenario)
    if stage == "practice":
        return {"attempt_id": row["id"], "stage": stage}
    cache = app.state.standings_cache
    with app.state.standings_lock:
        if row["run_id"] not in cache or time.monotonic() - cache[row["run_id"]][0] > STANDINGS_S or cache[row["run_id"]][1] != stage:
            from .extras import live_standings
            table = qualifying(db, row["run_id"]) if stage == "qualify" else live_standings(app, db, row["run_id"])
            for key in [k for k, v in cache.items() if time.monotonic() - v[0] > 60]:
                del cache[key]
            cache[row["run_id"]] = (time.monotonic(), stage, table)
        table = cache[row["run_id"]][2]
    index = next(i for i, r in enumerate(table) if r["attempt_id"] == row["id"])

    def neighbour(i, gap):
        return {"name": table[i]["name"], "gap_s": gap} if 0 <= i < len(table) else None
    info = {"attempt_id": row["id"], "stage": stage, "position": index + 1, "drivers": len(table)}
    if stage == "qualify":
        best = [r["best_ms"] for r in table]
        difference = lambda a, b: round((best[a] - best[b]) / 1000, 3) if 0 <= b and a < len(best) and best[a] and best[b] else None  # noqa: E731
        info.update(best_ms=best[index], ahead=neighbour(index - 1, difference(index, index - 1)), behind=neighbour(index + 1, difference(index + 1, index)))
        if not best[index]:
            info["position"] = None
        return info
    # Przed pierwszym przejazdem przez linię nikt nie ma jeszcze miejsca w wyścigu.
    if not table[index]["distance"] and not table[index]["laps"]:
        info["position"] = None
    behind = table[index + 1]["interval_s"] if index + 1 < len(table) else None
    penalties = approved(db, row["id"])
    info.update(ahead=neighbour(index - 1, table[index]["interval_s"]), behind=neighbour(index + 1, behind),
                penalties=penalties, penalty_s=sum(p["seconds"] for p in penalties))
    return info


def register_race(app, db):
    import threading
    app.state.standings_cache, app.state.standings_lock = {}, threading.Lock()

    @app.post("/api/runs/{run_id}/qualify/start")
    def qualify_start(run_id: str, actor=Depends(instructor)):
        run = require_row(db, "runs", run_id)
        scenario = json.loads(run["scenario"])
        if not scenario.get("qualify_min"):
            raise HTTPException(409, "Ta sesja nie ma kwalifikacji")
        if run["status"] != "running":
            raise HTTPException(409, "Kwalifikacje można zacząć, gdy kursanci są w grze")
        if stage_of(scenario) != "practice":
            raise HTTPException(409, "Kwalifikacje już się zaczęły")
        if scenario.get("connection"):
            try:
                app.state.server_manager.race_start(run_id, 1)
            except Exception as exc:
                raise HTTPException(409, "Serwer AC nie rozpoczął kwalifikacji: " + str(exc))
        with db.transaction() as c:
            scenario = update_scenario(c, run_id, qualify_started_at=time.time())
            db.audit(actor["id"], "race.qualify", run_id, {"minutes": scenario["qualify_min"]}, c)
        return {"started_at": scenario["qualify_started_at"], "minutes": scenario["qualify_min"]}

    @app.post("/api/agent/attempts/{attempt_id}/race-events")
    def race_events(attempt_id: str, body: RaceEvents, source=Depends(station)):
        record = require_row(db, "attempts", attempt_id)
        if record["station_id"] != source["id"]:
            raise HTTPException(403, "Próba należy do innego stanowiska")
        scenario = json.loads(require_row(db, "runs", record["run_id"])["scenario"])
        if scenario.get("race_laps"):
            with db.transaction() as c:
                for event in body.events:
                    reason = "zysk ok. " + f"{event.gain_ms / 1000:.1f} s".replace(".", ",") if event.gain_ms else ""
                    propose(c, attempt_id, event.kind, event.at, event.lap, event.progress, reason)
        return {"ok": True}

    def race_run(run_id):
        run = require_row(db, "runs", run_id)
        if not json.loads(run["scenario"]).get("race_laps"):
            raise HTTPException(409, "Kary dotyczą tylko wyścigu")
        return run

    @app.post("/api/runs/{run_id}/penalties", status_code=201)
    def add_penalty(run_id: str, body: PenaltyCreate, actor=Depends(instructor)):
        race_run(run_id)
        if not db.one("SELECT 1 FROM attempts WHERE id=? AND run_id=?", (body.attempt_id, run_id)):
            raise HTTPException(422, "Wybierz uczestnika tego wyścigu")
        row_id, now = uid(), time.time()
        with db.transaction() as c:
            c.execute("INSERT INTO penalties(id,attempt_id,kind,seconds,status,lap,reason,at,auto,created,decided,decided_by) VALUES (?,?,?,?,?,?,?,?,0,?,?,?)",
                      (row_id, body.attempt_id, "own", body.seconds, "approved", body.lap, body.reason, now, now, now, actor["id"]))
            db.audit(actor["id"], "penalty.add", body.attempt_id, body.model_dump(), c)
        return {"id": row_id}

    @app.post("/api/penalties/{penalty_id}")
    def decide(penalty_id: str, body: PenaltyDecision, actor=Depends(instructor)):
        """Zatwierdzenie, odrzucenie albo cofnięcie kary – także po wyścigu; wynik liczy się od nowa."""
        row = require_row(db, "penalties", penalty_id)
        who = body.attempt_id or row["attempt_id"]
        if who not in (row["attempt_id"], row["other_id"]):
            raise HTTPException(422, "Karę może dostać tylko uczestnik tego zdarzenia")
        other = row["other_id"] if who == row["attempt_id"] else row["attempt_id"]
        with db.transaction() as c:
            c.execute("UPDATE penalties SET status=?,seconds=?,attempt_id=?,other_id=?,decided=?,decided_by=? WHERE id=?",
                      (body.status, body.seconds or row["seconds"], who, other, time.time(), actor["id"], penalty_id))
            db.audit(actor["id"], "penalty." + body.status, penalty_id, {**body.model_dump(), "before": row["status"]}, c)
        return {"ok": True}

    @app.post("/api/attempts/{attempt_id}/game-penalty/clear", status_code=202)
    def clear_game_penalty(attempt_id: str, actor=Depends(instructor)):
        """Instruktor zdejmuje karę nałożoną przez grę; wynik polecenia potwierdza odczyt z gry."""
        from .training import enqueue
        record = require_row(db, "attempts", attempt_id)
        penalty = next((p for p in game_penalties(db, record["run_id"]) if p["attempt_id"] == attempt_id), None)
        if not penalty:
            raise HTTPException(409, "Gra nie ma już dla tego kierowcy żadnej kary")
        if not penalty["liftable"]:
            raise HTTPException(409, "Na tym serwerze gry kary nie da się zdjąć z panelu. Umożliwia to AssettoServer")
        with db.transaction() as c:
            command = enqueue(c, record["station_id"], "clear_game_penalty", {"attempt_id": attempt_id}, ttl=20)
            db.audit(actor["id"], "penalty.game.clear", attempt_id, conn=c)
        return {"command_id": command}

    @app.get("/api/runs/{run_id}/penalties")
    def list_penalties(run_id: str, actor=Depends(instructor)):
        require_row(db, "runs", run_id)
        return run_penalties(db, run_id)
