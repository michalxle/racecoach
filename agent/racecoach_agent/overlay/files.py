"""Pliki gry potrzebne nakładkom: mapa toru, ustawienia ekranu i aplikacje RaceCoach w AC.

Aplikacje Python w Assetto Corsie (folder acapps) czytają z apps/python/RaceCoach dwa pliki
zapisywane przez agenta: overlay.json (cel, wiadomość, wskazówki, czasy, układ okienek) i
reference.json (wzorzec do delty i minimapy). Działają także przy pełnym ekranie wyłącznym,
gdy okno nakładek nad grą nie może być widoczne.
"""
from __future__ import annotations

import configparser
import json
import logging
import shutil
import time
from pathlib import Path

log = logging.getLogger("racecoach.overlay")
APPS = Path(__file__).resolve().parent.parent / "acapps"
LUA_APPS = Path(__file__).resolve().parent.parent / "luaapps"
MAP_KEYS = ("WIDTH", "HEIGHT", "MARGIN", "SCALE_FACTOR", "X_OFFSET", "Z_OFFSET", "DRAWING_SIZE")


def install_apps(game_dir):
    """Kopiuje aplikacje RaceCoach do <gra>/apps/python i apps/lua (tylko zmienione pliki)."""
    installed = []
    sources = [(p, "apps/python", "*.py") for p in sorted(APPS.iterdir()) if p.is_dir()]
    sources += [(p, "apps/lua", "*.*") for p in sorted(LUA_APPS.iterdir()) if p.is_dir()] if LUA_APPS.is_dir() else []
    for source, folder, pattern in sources:
        target = Path(game_dir) / folder / source.name
        try:
            target.mkdir(parents=True, exist_ok=True)
            for file in source.glob(pattern):
                destination = target / file.name
                if not destination.exists() or destination.read_bytes() != file.read_bytes():
                    shutil.copyfile(file, destination)
            installed.append(target)
        except OSError as exc:
            log.warning("Nie udało się zainstalować aplikacji %s: %s", source.name, exc)
    return installed


def apps_state(game_dir):
    """"ok", "missing" albo "outdated" – aplikacje RaceCoach w folderze gry wobec plików tego agenta."""
    states = set()
    for base, folder, pattern in ((APPS, "apps/python", "*.py"), (LUA_APPS, "apps/lua", "*.*")):
        for source in (p for p in base.iterdir() if p.is_dir()):
            for file in source.glob(pattern):
                installed = Path(game_dir) / folder / source.name / file.name
                states.add("missing" if not installed.is_file() else "ok" if installed.read_bytes() == file.read_bytes() else "outdated")
    return "ok" if states <= {"ok"} else "missing" if "ok" not in states and "outdated" not in states else "outdated"


def parse_map_ini(text):
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str
    parser.read_string(text)
    section = parser["PARAMETERS"] if parser.has_section("PARAMETERS") else {}
    out = {}
    for key in MAP_KEYS:
        try:
            out[key] = float(str(section.get(key, "0")).split(";")[0].strip() or 0)
        except ValueError:
            out[key] = 0.0
    return out


def track_map(game_dir, track, layout=""):
    """{'png': ścieżka, 'ini': parametry} mapy z gry (jak aplikacja „Map” w AC) albo None."""
    base = Path(game_dir) / "content/tracks" / track
    if layout:
        base = base / layout
    png, ini = base / "map.png", base / "data/map.ini"
    try:
        params = parse_map_ini(ini.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, configparser.Error):
        return None
    if not png.is_file() or not params.get("SCALE_FACTOR"):
        return None
    return {"png": png, "ini": params}


def track_preview(game_dir, track, layout=""):
    """Zdjęcie toru z ekranu wyboru w grze albo None."""
    base = Path(game_dir) / "content/tracks" / track / "ui"
    for path in ((base / layout / "preview.png",) if layout else ()) + (base / "preview.png",):
        if path.is_file():
            return path
    return next(iter(sorted(base.glob("*/preview.png"))), None)


def _video(documents):
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        parser.read_string((Path(documents) / "cfg/video.ini").read_text(encoding="utf-8", errors="ignore"))
    except (OSError, configparser.Error):
        return None
    return parser


def screen_size(documents):
    parser = _video(documents)
    try:
        w, h = int(float(parser.get("VIDEO", "WIDTH"))), int(float(parser.get("VIDEO", "HEIGHT")))
        if w > 0 and h > 0:
            return {"w": w, "h": h}
    except (AttributeError, configparser.Error, ValueError):
        pass
    return {"w": 1920, "h": 1080}


def exclusive_fullscreen(documents):
    """Pełny ekran wyłączny (video.ini FULLSCREEN=1) przykrywa każde okno – zostają aplikacje w grze."""
    parser = _video(documents)
    try:
        return int(float(parser.get("VIDEO", "FULLSCREEN"))) != 0
    except (AttributeError, configparser.Error, ValueError):
        return False


_UNSET = object()


class AppFiles:
    """Zapis plików czytanych przez aplikacje RaceCoach w grze."""

    def __init__(self, game_dir, documents):
        self.folder = Path(game_dir) / "apps/python/RaceCoach"
        self.documents = documents
        self.last = None
        # Brak zapisu po starcie agenta: pierwszy update zawsze nadpisuje pliki z poprzedniej sesji (A09).
        self.reference_id = _UNSET

    def _write(self, name, data):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            temporary = self.folder / (name + ".tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self.folder / name)
            return True
        except OSError as exc:
            log.debug("Nie można zapisać %s: %s", name, exc)
            return False

    def write_pitlane(self, guide):
        """Linia alei serwisowej toru bieżącej sesji (pitlane.py) dla aplikacji Lua w grze."""
        if guide:
            data = {k: guide[k] for k in ("entry_progress", "entry_index", "length_m", "x", "y", "z")}
        else:
            data = {"none": True}
        return self._write("pitlane.json", {"id": time.time(), **data})

    def write_replay(self, data):
        """Nagranie do odtworzenia w grze (None = koniec). Osobny mały plik mówi grze, że pojawiło się nowe."""
        if data is None:
            (self.folder / "replay.json").unlink(missing_ok=True)
            return self._write("replay_id.json", {"none": True})
        return self._write("replay.json", data) and self._write("replay_id.json", {"id": time.time()})

    def read_setup(self, car):
        """Ustawienia z menu setupu podane przez grę (aplikacja Lua) albo []."""
        try:
            data = json.loads((self.folder / "setup.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return data["items"] if isinstance(data, dict) and data.get("car") == car and isinstance(data.get("items"), list) else []

    def clear_setup(self):
        (self.folder / "setup.json").unlink(missing_ok=True)

    def take_request(self):
        """Prośba kursanta z gry (aplikacja Lua), np. "finish" po potwierdzeniu końca jazdy; każda odczytana raz."""
        path = self.folder / "session_request.json"
        try:
            action = json.loads(path.read_text(encoding="utf-8")).get("action")
        except (OSError, ValueError, AttributeError):
            return None     # brak pliku albo zapis w toku
        path.unlink(missing_ok=True)
        return action

    def clear_request(self):
        for name in ("session_request.json", "talk.json"):
            (self.folder / name).unlink(missing_ok=True)

    def update(self, state, reference, desktop_overlay):
        live = state.get("live") or {}
        session = state.get("session") or {}
        data = {"goal": session.get("goal") or session.get("exercise") or "", "message": state.get("message"),
                "tips": state.get("tips"), "best_ms": live.get("best_ms"), "void": live.get("void"), "pb_ms": state.get("pb_ms"),
                "ref_label": (state.get("ref") or {}).get("label", ""), "layout": state.get("layout") or {},
                "screen": screen_size(self.documents), "desktop_overlay": bool(desktop_overlay),
                # Okienka rysowane przez aplikację Lua (hud.lua): aplikacje Python ich nie powtarzają.
                "in_game": list(state.get("in_game") or []),
                "ghost": bool(state.get("ghost")), "show_rivals": bool(state.get("show_rivals")),
                # Trwająca jazda dla przycisków sesji (session.lua); None = bez jazdy.
                "ride": state.get("ride"),
                "targets": state.get("targets") or [],
                "race": {k: state["race"].get(k) for k in ("stage", "laps", "count", "done", "left_s", "stop", "table")} if state.get("race") else None,
                # Ćwiczony odcinek toru: aplikacja Lua wraca autem przed zakręt (drill.lua).
                "drill": state.get("drill"),
                # Wezwanie do boksu: aplikacja Lua rysuje wtedy drogę do alei zamiast znacznika wzorca.
                "pit": {k: (state.get("pit") or {}).get(k) for k in ("active", "status", "ready", "box")} if state.get("pit") else None,
                # Po przeładowaniu w boksie aplikacja Lua sama sadza kursanta w aucie.
                "enter_car": state.get("enter_car"),
                # Powtórka: kamera wybrana w panelu; wyścig: polecenie zdjęcia kary nałożonej przez grę.
                "replay": state.get("replay"), "clear_penalty": state.get("clear_penalty")}
        # Pamięć podręczna zmienia się dopiero po udanym zapisie – nieudany zapis zostanie ponowiony.
        if data != self.last and self._write("overlay.json", {**data, "id": time.time()}):
            self.last = data
        rid = (reference or {}).get("id")
        if rid != self.reference_id:
            if reference:
                written = self._write("reference.json", {"id": time.time(), "time_ms": reference["time_ms"], "len_m": reference["len_m"],
                                                         "t": reference["t"], "x": reference["x"], "z": reference["z"],
                                                         "corners": reference.get("meta", {}).get("corners", []),
                                                         "label": reference.get("label", "")})
            else:
                written = self._write("reference.json", {"id": time.time(), "none": True})
            if written:
                self.reference_id = rid
