"""Kiedy okrążenie się liczy: zasady ustawiane przez instruktora, wspólne dla rankingu, rekordów, historii i analizy.

Stanowisko zapisuje fakty z okrążenia (ile kół było poza torem, kontakty, tarki), a nie tylko wynik. Dlatego zmiana
zasad przelicza także wcześniejsze okrążenia. Te same zasady dostaje stanowisko, żeby kursant od razu widział wynik
(racecoach_agent/coach/laps.py: lap_verdict).

Okrążenie wyjazdowe i okrążenie z pit stopem nie liczą się nigdy – ani jako zaliczone, ani jako „najszybsze niezaliczone”.
"""
from __future__ import annotations

import json
import time

from .db import dump
from .models import LapRules

KEY = "lap_rules"
PIT = "boks"
DRILL = "ćwiczenie zakrętu"      # auto wracało przed zakręt (racecoach_agent/coach/drill.py)


def get_rules(db):
    row = db.one("SELECT value FROM settings WHERE key=?", (KEY,))
    return LapRules.model_validate(json.loads(row["value"]) if row else {}).model_dump()


def verdict(facts, rules):
    """(czy się liczy, powód)."""
    if facts.get("pit"):
        return False, PIT
    if facts.get("drill"):
        return False, DRILL
    if facts.get("data"):
        return False, "dane"
    if rules["offtrack"] and facts.get("tyres_out", 0) > rules["tyres_out"]:
        return False, "poza torem"
    if rules["wall"] and facts.get("wall"):
        return False, "uderzenie w barierę"
    if rules["car"] and facts.get("car"):
        return False, "kontakt z autem"
    if rules["kerb"] and facts.get("kerb", 0) > rules["kerb_limit"]:
        return False, "jazda po tarce"
    return True, ""


def lap_facts(c, row):
    """Fakty okrążenia; starsze okrążenia ich nie zapisywały, więc odtwarzamy je z licznika wyjazdów i incydentów."""
    facts = json.loads(row["facts"]) if row["facts"] else {}
    if not row["facts"]:
        if row["offtracks"]:
            facts["tyres_out"] = 4      # stary agent liczył wyjazd dopiero powyżej 2 kół, bez dokładnej liczby
        if row["outlap"] or row["reason"] == PIT:
            facts["pit"] = True
        if row["reason"] == "dane":
            facts["data"] = True          # niepełne nagranie
    for kind, key in (("contact_wall", "wall"), ("contact_car", "car")):
        # Kontakt bywa potwierdzony chwilę po mecie, już po wysłaniu okrążenia – liczy się zapis incydentu.
        hits = c.execute("SELECT COUNT(*) FROM incidents WHERE attempt_id=? AND lap_no=? AND kind=?",
                         (row["attempt_id"], row["lap_no"], kind)).fetchone()[0]
        facts[key] = max(facts.get(key, 0), hits)
    return facts


def judge(c, rules, where="", args=()):
    """Ocenia okrążenia od nowa i zapisuje tylko zmienione. Zwraca liczbę zmian."""
    changed = 0
    rows = c.execute("SELECT attempt_id,lap_no,valid,reason,offtracks,outlap,facts FROM laps" + (" WHERE " + where if where else ""), args).fetchall()
    for row in rows:
        valid, reason = verdict(lap_facts(c, row), rules)
        if bool(row["valid"]) != valid or row["reason"] != reason:
            c.execute("UPDATE laps SET valid=?,reason=? WHERE attempt_id=? AND lap_no=?",
                      (int(valid), reason, row["attempt_id"], row["lap_no"]))
            changed += 1
    return changed


def best_times(db, attempt_id):
    """Najlepsze zaliczone okrążenie próby i najszybsze niezaliczone (z powodem), jeżeli są."""
    counted = db.one("SELECT lap,lap_no,time_ms FROM laps WHERE attempt_id=? AND valid=1 AND outlap=0 ORDER BY time_ms LIMIT 1", (attempt_id,))
    void = db.one("SELECT lap,lap_no,time_ms,reason FROM laps WHERE attempt_id=? AND valid=0 AND outlap=0 AND reason NOT IN (?,?) ORDER BY time_ms LIMIT 1",
                  (attempt_id, PIT, DRILL))
    return counted, void


def register_lap_rules(app, db):
    from fastapi import Depends

    from .app import instructor, user

    @app.get("/api/lap-rules")
    def read_rules(current=Depends(user)):
        return get_rules(db)

    @app.put("/api/lap-rules")
    def save_rules(body: LapRules, actor=Depends(instructor)):
        rules = body.model_dump()
        with db.transaction() as c:
            c.execute("INSERT OR REPLACE INTO settings VALUES (?,?,?)", (KEY, dump(rules), time.time()))
            changed = judge(c, rules)
            db.audit(actor["id"], "lap_rules.save", KEY, {**rules, "changed": changed}, c)
        return {**rules, "changed": changed}
