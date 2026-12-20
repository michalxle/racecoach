"""Profil sterowania RaceCoach ↔ ``Documents/Assetto Corsa/cfg/controls.ini``.

Format pliku jak w Content Managerze: ``[HEADER] INPUT_METHOD=WHEEL``, urządzenia w ``[CONTROLLERS]``
(``CONn`` = nazwa, ``PGUIDn`` = identyfikator produktu DirectInput, ``__IGUIDn`` = instancja), osie
``[STEER] [THROTTLE] [BRAKES] [CLUTCH] [HANDBRAKE]`` (``JOY`` = numer urządzenia z ``[CONTROLLERS]``,
``AXLE``, ``MIN``/``MAX`` −1..1, ``GAMMA``…), przyciski jako sekcje z ``JOY``/``BUTTON``/``KEY``,
siła zwrotna w ``[STEER]`` i ``[FF_*]``.

Gra nie czyta ``[CONTROLLERS]``: ``JOY`` to dla niej kolejny numer urządzenia w DirectInput na tym komputerze.
Profil jest przenośny między stanowiskami: zamiast numeru ``JOY`` zapisuje identyfikator produktu urządzenia
(drugie takie samo: ``{PGUID}#2``), a przy zapisie agent wstawia numer, pod którym widzi je teraz gra. Profil to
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
    # Pauza i sesja: obsługuje je nasza aplikacja w grze (session.lua).
    ("RACECOACH_PAUSE", "Pauza i powrót do jazdy"), ("RACECOACH_START", "Wyjazd na tor"), ("RACECOACH_PITS", "Powrót do boksu"),
    ("RACECOACH_RESTART", "Sesja od nowa"), ("RACECOACH_FINISH", "Zakończenie jazdy"),
    ("RACECOACH_TALK", "Rozmowa z instruktorem (przytrzymaj)"),
]
AXES = [("STEER", "Kierownica"), ("THROTTLE", "Gaz"), ("BRAKES", "Hamulec"), ("CLUTCH", "Sprzęgło"),
        ("HANDBRAKE", "Hamulec ręczny (oś)")]
GEARS = ["GEAR_1", "GEAR_2", "GEAR_3", "GEAR_4", "GEAR_5", "GEAR_6", "GEAR_7", "GEAR_R"]


# Wartości, które panel pokazuje przy pustym polu (controlspage.tsx). Gra brakujący klucz czyta jako 0 – np. SCALE=0 to
# kierownica, która nie skręca – więc zapisujemy je do pliku.
PEDAL = {"JOY": "-1", "AXLE": "-1", "MIN": "-1", "MAX": "1", "GAMMA": "1"}
BUTTON = {"JOY": "-1", "BUTTON": "-1", "KEY": "-1", "XBOXBUTTON": "-1"}
DEFAULTS = {
    "STEER": {"JOY": "-1", "AXLE": "-1", "LOCK": "900", "SCALE": "1", "STEER_GAMMA": "1", "STEER_FILTER": "0",
              "SPEED_SENSITIVITY": "0", "DEBOUNCING_MS": "50", "FF_GAIN": "1", "FILTER_FF": "0"},
    "FF_TWEAKS": {"MIN_FF": "0.05", "CENTER_BOOST_GAIN": "0", "CENTER_BOOST_RANGE": "0.1"},
    "FF_ENHANCEMENT": {"CURBS": "0.4", "ROAD": "0.5", "SLIPS": "0", "ABS": "0.25"},
    "FF_ENHANCEMENT_2": {"UNDERSTEER": "0"}, "FF_SKIP_STEPS": {"VALUE": "0"},
    "THROTTLE": PEDAL, "BRAKES": PEDAL, "CLUTCH": PEDAL,
    "SHIFTER": {"ACTIVE": "0", "JOY": "-1", **{gear: "-1" for gear in GEARS}},
    **{name: BUTTON for name, _ in BUTTONS},
    "HANDBRAKE": {**PEDAL, **BUTTON},
}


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


def import_profile(text, attached=None):
    """controls.ini stanowiska → profil (urządzenia po identyfikatorze produktu). ``attached``: urządzenia z dinput.attached()
    dla numerów JOY, których plik nie opisuje w [CONTROLLERS]."""
    sections = parse_ini(text)
    controllers = sections.pop("CONTROLLERS", {})
    devices, by_index, copies = [], {}, {}
    listed = sorted((int(m.group(1)), name) for key, name in controllers.items() if (m := re.match(r"^CON(\d+)$", key)))
    for index, name in listed:
        guid = controllers.get(f"PGUID{index}", "")
        if not guid or guid == "0":
            continue
        copies[guid] = copies.get(guid, 0) + 1
        guid = guid if copies[guid] == 1 else f"{guid}#{copies[guid]}"
        by_index[str(index)] = guid
        devices.append({"name": name, "product_guid": guid})
    if not by_index:
        for device in attached or []:
            by_index[str(device["index"])] = device["product_guid"]
            devices.append({"name": device["name"], "product_guid": device["product_guid"]})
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


def without_clutch(text):
    """Kierownica bez osi sprzęgła. Gra nie włącza wtedy automatycznego sprzęgła sama (robi to przy klawiaturze i padzie)."""
    sections = parse_ini(text)
    clutch = sections.get("CLUTCH", {})
    return ((sections.get("HEADER") or {}).get("INPUT_METHOD", "").upper() == "WHEEL"
            and (clutch.get("JOY", "-1") in ("", "-1") or clutch.get("AXLE", "-1") in ("", "-1")))


def missing_devices(profile, attached):
    """Nazwy urządzeń, których używa profil, a których nie ma teraz w komputerze."""
    present = {d["product_guid"].upper() for d in attached}
    used = {v.upper() for values in (profile.get("sections") or {}).values() for k, v in values.items()
            if k in ("JOY", "JOY_MODIFICATOR") and v not in ("", "-1")}
    names = {d["product_guid"].upper(): d["name"] for d in profile.get("devices") or []}
    return [names.get(guid) or "urządzenie spoza profilu" for guid in sorted(used - present)]


def export_ini(profile, attached=None):
    """Profil → tekst controls.ini. ``attached``: urządzenia z dinput.attached(); JOY to ich pozycja na tej liście, a urządzenie
    odłączone zostaje nieprzypisane. Bez listy (nie da się jej odczytać) numery idą według profilu."""
    sections = {name: dict(values) for name, values in (profile.get("sections") or {}).items()}
    devices = list(profile.get("devices") or [])
    if attached:
        devices = sorted(attached, key=lambda d: d["index"])
    else:
        used = {v for values in sections.values() for k, v in values.items() if k in ("JOY", "JOY_MODIFICATOR")}
        devices = [d for d in devices if d["product_guid"] in used] or devices
    index = {d["product_guid"].upper(): str(i) for i, d in enumerate(devices)}
    for values in sections.values():
        for key in ("JOY", "JOY_MODIFICATOR"):
            if key in values:
                values[key] = index.get(values[key].upper(), "-1")
    for name, defaults in DEFAULTS.items():
        sections[name] = {**defaults, **sections.get(name, {})}
    header = sections.pop("HEADER", {})
    if sections["STEER"]["JOY"] != "-1" or not header.get("INPUT_METHOD"):
        header["INPUT_METHOD"] = "WHEEL"   # bez przypisanej kierownicy zostaje klawiatura albo pad z pliku stanowiska
    controllers = {}
    for i, device in enumerate(devices):
        controllers[f"CON{i}"] = device["name"]
        controllers[f"PGUID{i}"] = device["product_guid"].split("#")[0]
        if device.get("instance_guid"):
            controllers[f"__IGUID{i}"] = device["instance_guid"]
    return render_ini({"HEADER": header, "CONTROLLERS": controllers, **sections})
