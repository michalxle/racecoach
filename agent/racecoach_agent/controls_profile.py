"""Profil sterowania RaceCoach ↔ ``Documents/Assetto Corsa/cfg/controls.ini``.

Format pliku jak w Content Managerze: ``[HEADER] INPUT_METHOD=WHEEL``, urządzenia w ``[CONTROLLERS]``
(``CONn`` = nazwa, ``PGUIDn`` = identyfikator produktu DirectInput, ``__IGUIDn`` = instancja), osie
``[STEER] [THROTTLE] [BRAKES] [CLUTCH] [HANDBRAKE]`` (``JOY`` = numer urządzenia z ``[CONTROLLERS]``,
``AXLE``, ``MIN``/``MAX`` −1..1, ``GAMMA``…), przyciski jako sekcje z ``JOY``/``BUTTON``/``KEY``,
siła zwrotna w ``[STEER]`` i ``[FF_*]``.

Profil jest przenośny między stanowiskami: zamiast numeru ``JOY`` zapisuje identyfikator produktu
urządzenia (``"device": "{PGUID}"``), a przy zapisie numery nadawane są od nowa. Profil to
``{"devices": [{"name", "product_guid"}], "sections": {SEKCJA: {KLUCZ: wartość}}}`` – wartości jako tekst
(jak w pliku), żeby nieznane klucze przechodziły bez zmian.
"""
from __future__ import annotations

import re

# Akcje przycisków jak w Content Managerze (ControlsSettings.cs) – kolejność i opisy dla panelu.
BUTTONS = [
    ("GEARUP", "Bieg w górę"), ("GEARDN", "Bieg w dół"), ("HANDBRAKE", "Hamulec ręczny (przycisk)"),
    ("ABSUP", "ABS +"), ("ABSDN", "ABS −"), ("TCUP", "Kontrola trakcji +"), ("TCDN", "Kontrola trakcji −"),
    ("BALANCEUP", "Balans hamulców +"), ("BALANCEDN", "Balans hamulców −"), ("TURBOUP", "Turbo +"), ("TURBODN", "Turbo −"),
    ("ENGINE_BRAKE_UP", "Hamowanie silnikiem +"), ("ENGINE_BRAKE_DN", "Hamowanie silnikiem −"),
    ("KERS", "KERS"), ("DRS", "DRS"), ("MGUK_DELIVERY_UP", "MGU-K oddawanie +"), ("MGUK_DELIVERY_DN", "MGU-K oddawanie −"),
    ("MGUK_RECOVERY_UP", "MGU-K odzysk +"), ("MGUK_RECOVERY_DN", "MGU-K odzysk −"), ("MGUH_MODE", "MGU-H tryb"),
    ("ACTION_HEADLIGHTS", "Światła"), ("ACTION_HEADLIGHTS_FLASH", "Mignięcie światłami"), ("ACTION_HORN", "Klakson"),
    ("GLANCELEFT", "Spojrzenie w lewo"), ("GLANCERIGHT", "Spojrzenie w prawo"), ("GLANCEBACK", "Spojrzenie do tyłu"),
    ("ACTION_CHANGE_CAMERA", "Zmiana kamery"),
]
AXES = [("STEER", "Kierownica"), ("THROTTLE", "Gaz"), ("BRAKES", "Hamulec"), ("CLUTCH", "Sprzęgło"),
        ("HANDBRAKE", "Hamulec ręczny (oś)")]
GEARS = ["GEAR_1", "GEAR_2", "GEAR_3", "GEAR_4", "GEAR_5", "GEAR_6", "GEAR_7", "GEAR_R"]


def parse_ini(text):
    """Sekcje w kolejności z pliku: {SEKCJA: {KLUCZ: wartość}} (bez komentarzy)."""
    sections, current = {}, None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith((";", "#")):
            continue
        match = re.match(r"^\[([^\]]+)\]$", stripped)
        if match:
            current = sections.setdefault(match.group(1).strip().upper(), {})
            continue
        if current is not None and "=" in stripped:
            key, value = stripped.split("=", 1)
            current[key.strip().upper()] = value.split(";", 1)[0].strip()
    return sections


def render_ini(sections):
    lines = []
    for name, values in sections.items():
        lines.append(f"[{name}]")
        lines += [f"{key}={value}" for key, value in values.items()]
        lines.append("")
    return "\n".join(lines)


def import_profile(text):
    """controls.ini stanowiska → profil (urządzenia po identyfikatorze produktu)."""
    sections = parse_ini(text)
    controllers = sections.pop("CONTROLLERS", {})
    devices, by_index = [], {}
    for key, name in controllers.items():
        match = re.match(r"^CON(\d+)$", key)
        if not match:
            continue
        index = match.group(1)
        guid = controllers.get("PGUID" + index, "")
        if not guid or guid == "0":
            continue
        by_index[index] = guid
        if not any(d["product_guid"] == guid for d in devices):
            devices.append({"name": name, "product_guid": guid})
    for values in sections.values():
        for key in ("JOY", "JOY_MODIFICATOR"):
            if key in values:
                values[key] = by_index.get(values[key].strip(), "-1") if values[key].strip() != "-1" else "-1"
    return {"devices": devices, "sections": sections}


def merge(base, overrides):
    """Profil stanowiska z nadpisaniami kursanta (np. siła FFB, kąt skrętu, gamma pedałów, przyciski)."""
    result = {"devices": list((base or {}).get("devices") or []),
              "sections": {name: dict(values) for name, values in ((base or {}).get("sections") or {}).items()}}
    for device in (overrides or {}).get("devices") or []:
        if not any(d["product_guid"] == device["product_guid"] for d in result["devices"]):
            result["devices"].append(device)
    for name, values in ((overrides or {}).get("sections") or {}).items():
        result["sections"].setdefault(name, {}).update(values)
    return result


def export_ini(profile):
    """Profil → tekst controls.ini z numerami JOY nadanymi według listy urządzeń profilu."""
    sections = {name: dict(values) for name, values in (profile.get("sections") or {}).items()}
    devices = list(profile.get("devices") or [])
    used = {v for values in sections.values() for k, v in values.items() if k in ("JOY", "JOY_MODIFICATOR")}
    devices = [d for d in devices if d["product_guid"] in used] or devices
    index = {d["product_guid"]: str(i) for i, d in enumerate(devices)}
    for values in sections.values():
        for key in ("JOY", "JOY_MODIFICATOR"):
            if key in values:
                values[key] = index.get(values[key], "-1")
    # Gra oczekuje tego klucza; profil ułożony w panelu od zera go nie ma, a panel pokazuje tę samą wartość domyślną.
    sections.setdefault("STEER", {}).setdefault("DEBOUNCING_MS", "50")
    header = sections.pop("HEADER", {})
    header["INPUT_METHOD"] = "WHEEL"
    controllers = {}
    for i, device in enumerate(devices):
        controllers[f"CON{i}"] = device["name"]
        controllers[f"PGUID{i}"] = device["product_guid"]
    return render_ini({"HEADER": header, "CONTROLLERS": controllers, **sections})
