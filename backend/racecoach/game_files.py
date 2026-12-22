"""Assetto Corsa na komputerze centrali: zdjęcia aut do miniatur w panelu i na ekranach stanowisk.

Instruktor ma grę u siebie (do oglądania powtórek), więc zdjęcia czytamy wprost z jej folderu, bez przesyłania ze stanowisk.
Folder wykrywamy w bibliotekach Steam; instruktor może wskazać inny w Integracjach. Auto, którego tu nie ma
(np. mod tylko na stanowiskach), panel pokazuje z ikoną zastępczą.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .app import instructor, station, user
from .db import dump

KEY = "game_dir"
CAR = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
MAX_PREVIEW = 3_000_000      # zdjęcie z gry ma ok. 130 kB; większe pliki z modów pomijamy
FRESH_S = 60                 # co tyle sekund sprawdzamy, czy w grze przybyło aut


class GameDir(BaseModel):
    dir: str = Field(default="", max_length=500)


def has_game(folder):
    return bool(folder) and (Path(folder) / "content" / "cars").is_dir()


def steam_roots():
    """Gdzie może być Steam: ścieżka z rejestru i typowe miejsca."""
    roots = []
    try:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"), (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
            try:
                with winreg.OpenKey(hive, key) as handle:
                    for name in ("SteamPath", "InstallPath"):
                        try:
                            roots.append(winreg.QueryValueEx(handle, name)[0])
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:          # poza Windows: tylko typowe miejsca
        pass
    return roots + [r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam", os.path.expanduser("~/.steam/steam"),
              os.path.expanduser("~/.local/share/Steam")]


def steam_libraries():
    """Foldery bibliotek Steam: każdy Steam i dyski dopisane w jego libraryfolders.vdf."""
    libraries = []
    for root in map(Path, steam_roots()):
        libraries.append(root)
        vdf = root / "steamapps" / "libraryfolders.vdf"
        try:
            libraries += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="replace"))]
        except OSError:
            pass
    seen, unique = set(), []
    for lib in libraries:
        if str(lib).lower() not in seen:
            seen.add(str(lib).lower())
            unique.append(lib)
    return unique


def detect():
    """Folder gry znaleziony w bibliotekach Steam albo None."""
    for lib in steam_libraries():
        folder = lib / "steamapps" / "common" / "assettocorsa"
        if has_game(folder):
            return str(folder)
    return None


def first_preview(car_folder):
    """Zdjęcie auta: pierwszy (alfabetycznie) lakier z preview.jpg – to samo malowanie, które stanowisko wybiera domyślnie."""
    skins = car_folder / "skins"
    try:
        for skin in sorted((p for p in skins.iterdir() if p.is_dir()), key=lambda p: p.name.lower()):
            picture = skin / "preview.jpg"
            if picture.is_file() and 0 < picture.stat().st_size <= MAX_PREVIEW:
                return picture
    except OSError:
        pass
    return None


def car_info(car_folder):
    try:
        raw = (car_folder / "ui" / "ui_car.json").read_bytes().decode("utf-8-sig", errors="replace")
        info = json.loads(re.sub(r"[\x00-\x1f]", " ", raw))
        return {"name": str(info.get("name") or car_folder.name)[:120], "brand": str(info.get("brand") or "")[:60],
                "class": str(info.get("class") or "")[:40]}
    except (OSError, ValueError):
        return {"name": car_folder.name, "brand": "", "class": ""}


class GameFiles:
    """Folder gry centrali i spis aut ze zdjęciem; spis odświeża się, gdy w folderze aut coś się zmieni."""

    def __init__(self, db):
        self.db = db
        self.cache = {"dir": None, "stamp": None, "checked": 0.0, "cars": {}}

    def chosen(self):
        row = self.db.one("SELECT value FROM settings WHERE key=?", (KEY,))
        return json.loads(row["value"]) if row else ""

    def folder(self):
        """(folder, skąd): ustawiony w panelu, z RACECOACH_GAME_DIR albo wykryty w Steam; (None, None) bez gry."""
        chosen = self.chosen()
        if chosen:
            return (chosen, "settings") if has_game(chosen) else (None, "settings")
        env = os.environ.get("RACECOACH_GAME_DIR", "")
        if env:
            return (env, "env") if has_game(env) else (None, "env")
        found = detect()
        return (found, "auto") if found else (None, None)

    def cars(self):
        now = time.time()
        if now - self.cache["checked"] < FRESH_S and self.cache["dir"] is not None:
            return self.cache["cars"]
        folder, _ = self.folder()
        self.cache["checked"] = now
        if not folder:
            self.cache.update(dir="", cars={})
            return {}
        root = Path(folder) / "content" / "cars"
        try:
            stamp = root.stat().st_mtime
        except OSError:
            stamp = None
        if folder == self.cache["dir"] and stamp == self.cache["stamp"]:
            return self.cache["cars"]
        cars = {}
        try:
            for car in root.iterdir():
                if car.is_dir() and CAR.match(car.name):
                    picture = first_preview(car)
                    if picture:
                        cars[car.name] = {"preview": picture, **car_info(car)}
        except OSError:
            pass
        self.cache.update(dir=folder, stamp=stamp, cars=cars)
        return cars

    def described(self):
        """{auto: {name, brand, class}} – tylko auta ze zdjęciem; ścieżki plików zostają na centrali."""
        return {car: {k: entry[k] for k in ("name", "brand", "class")} for car, entry in self.cars().items()}

    def forget(self):
        self.cache.update(dir=None, checked=0.0)

    def preview(self, car):
        if not CAR.match(car or ""):
            raise HTTPException(404, "Nie ma zdjęcia tego auta")
        entry = self.cars().get(car)
        if not entry:
            raise HTTPException(404, "Nie ma zdjęcia tego auta w grze na komputerze centrali")
        # Zdjęcie zmienia się rzadko (nowy lakier, aktualizacja auta); dzień w pamięci przeglądarki wystarczy.
        return FileResponse(entry["preview"], media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


def register_game_files(app, db):
    files = GameFiles(db)
    app.state.game_files = files

    def status():
        folder, source = files.folder()
        return {"dir": folder or "", "chosen": files.chosen(), "source": source, "found": bool(folder),
                "cars": len(files.cars()) if folder else 0, "detected": detect() or ""}

    @app.get("/api/game")
    def game(actor=Depends(instructor)):
        return status()

    @app.put("/api/game")
    def set_game(body: GameDir, actor=Depends(instructor)):
        chosen = body.dir.strip().strip('"')
        if chosen and not has_game(chosen):
            raise HTTPException(422, "W tym folderze nie ma Assetto Corsa (brak content\\cars). Wskaż folder assettocorsa z biblioteki Steam")
        with db.transaction() as c:
            if chosen:
                c.execute("INSERT INTO settings(key,value,updated) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,"
                          "updated=excluded.updated", (KEY, dump(chosen), time.time()))
            else:
                c.execute("DELETE FROM settings WHERE key=?", (KEY,))
            db.audit(actor["id"], "game.dir", KEY, {"dir": chosen}, c)
        files.forget()
        return status()

    @app.get("/api/cars/previews")
    def previews(actor=Depends(user)):
        return files.described()

    @app.get("/api/cars/{car}/preview")
    def preview(car: str, actor=Depends(user)):
        return files.preview(car)

    @app.get("/api/agent/station/cars/{car}/preview")
    def station_preview(car: str, source=Depends(station)):
        return files.preview(car)
