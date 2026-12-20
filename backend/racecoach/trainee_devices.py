"""Ustawienia kursanta zapamiętane osobno dla każdego modelu sprzętu.

Klawisze klawiatury są wspólne (``trainee_controls``). Osie, przyciski i siła w grze należą do urządzenia, a moc, kąt i efekty
bazy DD do jej rodzaju (``base:<firmware>``) – obie rzeczy w ``trainee_devices``. Model urządzenia to identyfikator produktu USB
z liczbą przycisków i osi, bo dwie różne kierownice na takiej samej bazie mają ten sam identyfikator. Po podłączeniu znanego
sprzętu ustawienia wracają same na każdym stanowisku; przy nieznanym działa konfiguracja stanowiska.

Panel nadal dostaje i oddaje jeden zestaw ustawień – ten dla sprzętu wybranego stanowiska.
"""
from __future__ import annotations

import json
import time

from .db import dump

BASE = "base:"


def model(device):
    """Klucz modelu urządzenia; starszy program stanowiska nie podaje liczby przycisków i osi."""
    guid = device["product_guid"].upper()
    return f"{guid}/{device['buttons']}b{device['axes']}a" if device.get("buttons") is not None else guid


def bound(value):
    return bool(value) and value != "-1"


def empty():
    return {"devices": [], "sections": {}}


def hardware(db, station_id):
    """(urządzenia widziane przez grę albo None, rodzaj bazy DD albo "") na stanowisku."""
    row = db.one("SELECT state FROM stations WHERE id=?", (station_id,)) if station_id else None
    found = (json.loads(row["state"] or "{}") if row else {}).get("hardware") or {}
    return found.get("game_controllers"), found.get("firmware_id") or ""


def split(profile, owner):
    """Ustawienia rozdzielone według właściciela: {"": wspólne, model: ustawienia}. ``owner(sekcja, wartości)`` wskazuje model."""
    parts, names = {"": empty()}, {d["product_guid"].upper(): d for d in profile.get("devices") or []}
    for section, values in (profile.get("sections") or {}).items():
        for key, value in values.items():
            place = "" if key == "KEY" else owner(section, values)
            part = parts.setdefault(place, empty())
            part["sections"].setdefault(section, {})[key] = value
            device = names.get(values.get("JOY", "").upper())
            if place and device and device not in part["devices"]:
                part["devices"].append(device)
    if profile.get("wheel"):
        parts[BASE + profile["wheel"]["firmware"]] = {**empty(), "wheel": profile["wheel"]}
    return parts


def layers(db, trainee_id):
    """{model albo "": {"profile", "updated"}}. Zapis ze starszej wersji (jeden zestaw na osobę) rozdziela po urządzeniach."""
    row = db.one("SELECT overrides,updated FROM trainee_controls WHERE trainee_id=?", (trainee_id,))
    found = {}
    if row:
        old = split(json.loads(row["overrides"]), lambda section, values: values["JOY"].upper() if bound(values.get("JOY")) else "")
        found = {key: {"profile": part, "updated": row["updated"]} for key, part in old.items()}
    for r in db.all("SELECT device,overrides,updated FROM trainee_devices WHERE trainee_id=?", (trainee_id,)):
        found[r["device"]] = {"profile": json.loads(r["overrides"]), "updated": r["updated"]}
    return found


def visible(found, attached, firmware):
    """Klucze ustawień, które dotyczą tego sprzętu; bez listy urządzeń – wszystkie."""
    keys = {""}
    if attached is None:
        keys |= {k for k in found if not k.startswith(BASE)}
    for device in attached or []:
        # Zapis bez liczby przycisków (starszy program stanowiska) przejmuje pierwszy pasujący model.
        guid = device["product_guid"].upper()
        keys.add(model(device) if model(device) in found else guid)
    bases = sorted((k for k in found if k.startswith(BASE)), key=lambda k: found[k]["updated"])
    keys |= {BASE + firmware} if firmware else set(bases[-1:])
    return keys & set(found)


def own_at(db, trainee_id, attached=None, firmware=""):
    """Ustawienia osoby dla podanego sprzętu jako jeden zestaw albo None."""
    found = layers(db, trainee_id)
    result = empty()
    for key in sorted(visible(found, attached, firmware), key=lambda k: (k != "", found[k]["updated"])):
        part = found[key]["profile"]
        result["devices"] += [d for d in part["devices"] if d not in result["devices"]]
        for section, values in part["sections"].items():
            result["sections"].setdefault(section, {}).update(values)
        if part.get("wheel"):
            result["wheel"] = part["wheel"]
    return result if result["sections"] or result.get("wheel") else None


def steering(profile, attached):
    """Urządzenie, które jest kierownicą: przypisane do skrętu albo jedyne podłączone."""
    joy = ((profile or {}).get("sections") or {}).get("STEER", {}).get("JOY", "")
    if bound(joy):
        return next((d for d in attached or [] if d["product_guid"].upper() == joy.upper()), {"name": "", "product_guid": joy})
    return attached[0] if attached and len(attached) == 1 else None


def store(c, db, trainee_id, profile, base, attached=None, firmware=""):
    """Zapis zestawu z panelu. Ustawienia innego sprzętu zostają bez zmian; podłączony sprzęt staje się znany."""
    found, now = layers(db, trainee_id), time.time()
    present = {d["product_guid"].upper(): model(d) for d in attached or []}
    wheel = steering({"sections": {**((base or {}).get("sections") or {}), **{
        k: v for k, v in profile["sections"].items() if bound(v.get("JOY"))}}}, attached)
    station = (base or {}).get("sections") or {}

    def owner(section, values):
        joy = values.get("JOY", "") if bound(values.get("JOY")) else station.get(section, {}).get("JOY", "")
        guid = joy.upper() if bound(joy) else wheel["product_guid"].upper() if wheel else ""
        return present.get(guid, guid)

    parts = {**{key: empty() for key in present.values()}, **split(profile, owner)}
    replaced = visible(found, attached, firmware)
    c.execute("DELETE FROM trainee_devices WHERE trainee_id=?", (trainee_id,))
    c.execute("INSERT OR REPLACE INTO trainee_controls VALUES (?,?,?)", (trainee_id, dump(parts.pop("")), now))
    rows = {key: (layer["profile"], layer["updated"]) for key, layer in found.items() if key and key not in replaced}
    rows.update({key: (part, now) for key, part in parts.items()})
    c.executemany("INSERT INTO trainee_devices VALUES (?,?,?,?)", [(trainee_id, key, dump(part), when) for key, (part, when) in rows.items()])


def new_wheel(db, trainee_id, base, attached):
    """Nazwa kierownicy, na której ta osoba nie zapisała jeszcze ustawień, albo None."""
    wheel = steering(base, attached)
    if not attached or not wheel or not wheel["name"]:
        return None
    found = layers(db, trainee_id)
    return None if model(wheel) in found or wheel["product_guid"].upper() in found else wheel["name"]
