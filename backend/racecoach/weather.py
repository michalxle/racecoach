"""Zmiany pogody podczas jazdy: stan każdej zmiany osobno dla serwera i każdego stanowiska (audyt A02/A03/A07).

Jedna zmiana (change_id) ma wiersz na stanowisko, a w sesji na wspólnym serwerze także wiersz serwera
(station_id NULL). Stany: requested → accepted/transitioning → applied | uncertain | failed | expired.

* ``applied`` – gra na stanowisku raportuje wartości docelowe (ac.getSim), a nie tylko przyjęła polecenie,
* ``uncertain`` – wartości przyjęte, ale efektu nie da się potwierdzić (np. brak RainFX, brak odczytu),
* ``failed`` – odmowa, błąd albo gra po przejściu raportuje inne wartości,
* ``expired`` – stanowisko nie odpowiedziało w czasie ważności polecenia.

Instruktor widzi żądane wartości, stan i ostatni odczyt każdej stacji; analiza ostrzega o każdej zmianie,
także częściowej lub niepewnej.
"""
from __future__ import annotations

import json
import time

from .db import dump, uid

TOLERANCE = 0.08
KEYS = ("rain", "wetness", "water")
FINAL = {"applied", "failed", "expired"}
OPEN = {"requested", "accepted", "transitioning"}
STATE_ORDER = ["requested", "accepted", "transitioning", "uncertain", "applied", "failed", "expired"]
COMMAND_TTL = 30
# Po zakończeniu przejścia na serwerze stanowisko ma tyle sekund, żeby pokazać deszcz w grze.
STATION_GRACE = 20
LABELS = {"requested": "zlecono", "accepted": "przyjęto", "transitioning": "w trakcie przejścia",
          "applied": "potwierdzono w grze", "uncertain": "niepewne", "failed": "nie udało się", "expired": "brak odpowiedzi"}


def target_of(body):
    return {k: round(float(body[k]), 3) for k in KEYS}


def matches(sim, target):
    return all(sim.get(k) is not None and sim[k] >= 0 and abs(sim[k] - target[k]) <= TOLERANCE for k in KEYS)


def add_row(c, change_id, run_id, station_id, target, transition, state, detail=None, command_id=None):
    now = time.time()
    c.execute("INSERT INTO weather_changes VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (uid(), change_id, run_id, station_id, dump(target), transition, state, dump(detail or {}), command_id, now, now))


def _update(c, row, state, detail):
    if row["state"] in FINAL:
        return
    merged = {**json.loads(row["detail"]), **(detail or {})}
    c.execute("UPDATE weather_changes SET state=?,detail=?,updated=? WHERE id=?", (state, dump(merged), time.time(), row["id"]))


def record_server_status(db, change_id, state, detail):
    """Wynik przejścia na AssettoServer (wątek RCON)."""
    with db.transaction() as c:
        row = c.execute("SELECT * FROM weather_changes WHERE change_id=? AND station_id IS NULL", (change_id,)).fetchone()
        if row:
            _update(c, dict(row), state, detail)


def record_command_result(c, command_id, status, result):
    """Wynik polecenia set_weather od agenta (w transakcji zapisu wyniku polecenia)."""
    row = c.execute("SELECT * FROM weather_changes WHERE command_id=?", (command_id,)).fetchone()
    if not row:
        return
    row = dict(row)
    if status in ("accepted", "running"):
        _update(c, row, "accepted", {})
    elif status == "succeeded":
        state = result.get("state")
        if state not in ("accepted", "transitioning", "applied", "uncertain", "failed"):
            # Stary agent: tylko jawne confirmed=True jest przyjęciem; confirmed=False to błąd (A02).
            state = "uncertain" if result.get("confirmed") is True else "failed"
        if state == "applied" and result.get("confirmed") is not True:
            state = "uncertain"
        _update(c, row, state, {"sim": result.get("sim"), "rain_fx": result.get("rain_fx"), "reason": result.get("reason") or "",
                                "read_at": time.time()})
    else:
        _update(c, row, "failed", {"reason": result.get("error") or "Stanowisko odrzuciło polecenie"})


def record_heartbeat(db, station_id, weather):
    """Odczyt pogody z gry w sygnale życia stanowiska."""
    if not weather:
        return
    with db.transaction() as c:
        if weather.get("source") == "controller" and weather.get("change_id"):
            row = c.execute("SELECT * FROM weather_changes WHERE change_id=? AND station_id=?",
                            (weather["change_id"], station_id)).fetchone()
            if row and weather.get("state") in ("transitioning", "applied", "uncertain", "failed"):
                state = weather["state"]
                if state == "applied" and weather.get("confirmed") is not True:
                    state = "uncertain"
                _update(c, dict(row), state, {"sim": weather.get("sim"), "rain_fx": weather.get("rain_fx"),
                                              "reason": weather.get("reason") or "", "read_at": time.time()})
            return
        if weather.get("source") != "probe":
            return
        # Sesja na serwerze: porównanie odczytu stanowiska z celem zmiany, którą serwer już wykonał.
        rows = c.execute("SELECT w.* FROM weather_changes w WHERE w.station_id=? AND w.state IN ('requested','accepted','transitioning','uncertain') "
                         "ORDER BY w.created DESC", (station_id,)).fetchall()
        for raw in rows:
            row = dict(raw)
            server = c.execute("SELECT state,updated FROM weather_changes WHERE change_id=? AND station_id IS NULL", (row["change_id"],)).fetchone()
            target = json.loads(row["target"])
            if weather.get("missing"):
                if server and server["state"] == "applied" and time.time() - server["updated"] > STATION_GRACE:
                    _update(c, row, "uncertain", {"reason": "Brak odczytu z gry – skrypt CSP RaceCoach nie działa na stanowisku"})
                continue
            sim = weather.get("sim") or {}
            detail = {"sim": sim, "rain_fx": weather.get("rain_fx"), "read_at": time.time()}
            if any(target[k] > 0 for k in KEYS) and weather.get("rain_fx") is False:
                _update(c, row, "uncertain", {**detail, "reason": "Gra na tym stanowisku nie ma modułu deszczu (RainFX): zmieniają się chmury i światło, ale nie deszcz i przyczepność"})
            elif server and server["state"] == "failed":
                _update(c, row, "failed", {**detail, "reason": "Serwer nie ustawił warunków"})
            elif server and server["state"] == "applied":
                if matches(sim, target):
                    _update(c, row, "applied", {**detail, "reason": ""})
                elif time.time() - server["updated"] > STATION_GRACE:
                    _update(c, row, "uncertain", {**detail, "reason": "Gra na stanowisku pokazuje inne wartości niż serwer"})
                else:
                    _update(c, row, "transitioning", detail)
            else:
                _update(c, row, "transitioning", detail)


def expire(c, run_id):
    """Polecenia bez odpowiedzi po czasie ważności nie są ani sukcesem, ani w toku."""
    c.execute("UPDATE weather_changes SET state='expired',updated=? WHERE run_id=? AND state IN ('requested','accepted') AND created<?",
              (time.time(), run_id, time.time() - COMMAND_TTL - 15))


def summary(db, run_id, scenario):
    """Stan pogody sesji dla panelu: aktualny cel (do formularza) i ostatnie zmiany ze stanem stacji."""
    with db.transaction() as c:
        expire(c, run_id)
    rows = db.all("SELECT w.*,s.name AS station_name FROM weather_changes w LEFT JOIN stations s ON s.id=w.station_id "
                  "WHERE w.run_id=? ORDER BY w.created DESC", (run_id,))
    changes, order = {}, []
    for row in rows:
        if row["change_id"] not in changes:
            changes[row["change_id"]] = {"change_id": row["change_id"], "target": json.loads(row["target"]),
                                         "transition": row["transition"], "created": row["created"], "rows": []}
            order.append(row["change_id"])
        detail = json.loads(row["detail"])
        changes[row["change_id"]]["rows"].append({
            "station_id": row["station_id"], "name": row["station_name"] or "Serwer AC", "state": row["state"],
            "label": LABELS.get(row["state"], row["state"]), "reason": detail.get("reason") or "",
            "sim": detail.get("sim"), "read_at": detail.get("read_at"), "updated": row["updated"]})
    recent = [changes[k] for k in order[:3]]
    for change in recent:
        states = [r["state"] for r in change["rows"]]
        change["state"] = ("applied" if all(s == "applied" for s in states) else
                           "transitioning" if any(s in OPEN for s in states) else
                           "partial" if any(s == "applied" for s in states) else
                           "failed" if all(s in ("failed", "expired") for s in states) else "uncertain")
    from .training import start_values
    current = recent[0]["target"] if recent else start_values(scenario.get("conditions", {}))
    # Co naprawdę pokazuje gra: żądany deszcz nie jest „aktualnym”, jeżeli stanowisko go nie potwierdziło.
    readings = []
    for row in db.all("SELECT s.name,s.state,s.last_seen FROM attempts a JOIN stations s ON s.id=a.station_id "
                      "WHERE a.run_id=? AND a.status='running'", (run_id,)):
        report = json.loads(row["state"] or "{}").get("weather") or {}
        sim = report.get("sim") or {}
        if row["last_seen"] and time.time() - row["last_seen"] < 12 and all((sim.get(k) or 0) >= 0 for k in KEYS) and sim:
            readings.append({"name": row["name"], "sim": {k: sim.get(k) or 0 for k in KEYS}, "matches": matches(sim, current)})
    if readings and not any(r["matches"] for r in readings) and not any(c["state"] == "transitioning" for c in recent[:1]):
        return {"current": readings[0]["sim"], "requested": current, "confirmed": False, "readings": readings, "changes": recent}
    return {"current": current, "requested": current, "confirmed": bool(readings), "readings": readings, "changes": recent}


def analysis_warning(db, run_ids):
    """Ostrzeżenie analizy o zmianach pogody, także nieudanych lub częściowych (A07)."""
    marks = ",".join("?" * len(run_ids))
    rows = db.all(f"SELECT state FROM weather_changes WHERE run_id IN ({marks})", tuple(run_ids))
    if not rows:
        return None
    if all(r["state"] == "applied" for r in rows):
        return "Warunki zmieniały się podczas jazdy; sprawdź historię pogody sesji"
    return "Warunki zmieniały się podczas jazdy, a część zmian jest niepotwierdzona, nieudana lub bez odpowiedzi stanowiska"
