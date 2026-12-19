"""Pakiety stanowiska: sprawdzanie przy starcie i instalacja zlecana z panelu albo przez START-Stanowisko.bat.

Wersje i sumy sha256 są ustalone w ``packages.json`` (wspólnym dla stanowiska i centrali). Zasady:

* biblioteki Pythona trafiają do osobnego folderu ``agent/libs/<wersja>``; działająca zmienia się jednym wpisem
  ``active``, więc nieudana instalacja niczego nie psuje,
* Custom Shaders Patch jest rozpakowywany na pliki gry jak w instrukcji autora (własne dodatki użytkownika zostają),
  a każdy zastąpiony plik ma kopię; błąd, zanik zasilania albo awaria w trakcie = powrót do poprzedniego stanu,
* nic nie instaluje się przy uruchomionej grze.
"""
from __future__ import annotations

import argparse
import configparser
import hashlib
import importlib.metadata
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path, PurePosixPath

log = logging.getLogger("racecoach.packages")
ROOT = Path(__file__).resolve().parents[1]          # folder agent/
CATALOG = json.loads((Path(__file__).with_name("packages.json")).read_text(encoding="utf-8"))
LIBS = ROOT / "libs"
DDCONTROL = ROOT / "ddcontrol"
# Biblioteka, którą trzeba umieć wczytać, żeby funkcja działała.
IMPORTS = {"overlay": "PySide6.QtWebEngineWidgets", "voice": "edge_tts", "ducking": "pycaw.pycaw", "base": "hid, serial"}
DISTRIBUTION = {"overlay": "PySide6", "voice": "edge-tts", "ducking": "pycaw", "base": "hidapi"}
GROUPS = tuple(IMPORTS)
CSP_REQUIRED = ("dwrite.dll", "extension/config/data_manifest.ini")
RAIN_FILE = "extension/config/rain_fx.ini"        # moduł RainFX: tylko w wersjach z Patreona autora
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class InstallError(RuntimeError):
    """Komunikat dla instruktora: co się nie udało i co zrobić."""


def python_tag():
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def number(version):
    return tuple(int(n) for n in re.findall(r"\d+", str(version or "")))


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ------------------------------------------------------------------ biblioteki Pythona
def libraries(groups=GROUPS, python=None):
    """Pliki z katalogu dla tej wersji Pythona."""
    python = python or python_tag()
    return [f for f in CATALOG["libraries"] if f["group"] in groups and (f["python"] == "any" or python in f["python"])]


def active_libs(folder=None):
    folder = folder or LIBS
    try:
        path = folder / (folder / "active").read_text(encoding="utf-8").strip()
        return path if path.is_dir() and path.parent == folder else None
    except OSError:
        return None


def activate(folder=None):
    """Na początku każdego procesu agenta: biblioteki zainstalowane z panelu mają pierwszeństwo przed .venv."""
    path = active_libs(folder)
    if path and str(path) not in sys.path:
        sys.path.insert(0, str(path))
        os.environ["PYTHONPATH"] = os.pathsep.join([str(path)] + [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and p != str(path)])
    return path


def probe(group, extra=None):
    """(działa, powód) – wczytanie biblioteki w osobnym procesie, bo uszkodzona potrafi go zamknąć."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    if extra:
        env["PYTHONPATH"] = str(extra) + os.pathsep + env.get("PYTHONPATH", "")
    try:
        result = subprocess.run([sys.executable, "-c", "import " + IMPORTS[group]], env=env, capture_output=True, text=True, errors="replace",
                                timeout=60, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if result.returncode == 0:
        return True, ""
    return False, (result.stderr.strip().splitlines() or ["biblioteka się nie wczytuje"])[-1][:200]


def installed_version(group):
    try:
        return importlib.metadata.version(DISTRIBUTION[group])
    except importlib.metadata.PackageNotFoundError:
        return ""


def install_libraries(files, source, folder=None):
    """Instaluje komplet bibliotek obok działających, sprawdza je i dopiero wtedy przełącza. ``source``: folder z plikami .whl."""
    folder = folder or LIBS
    if not files:
        raise InstallError(f"Brak bibliotek dla Pythona {python_tag()} na tym stanowisku. Zainstaluj Python 3.12 i uruchom START-Stanowisko.bat ponownie")
    name = python_tag() + "-" + hashlib.sha256("".join(sorted(f["sha256"] for f in files)).encode()).hexdigest()[:12]
    target, staged = folder / name, folder / (name + ".new")
    folder.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(staged, ignore_errors=True)
    try:
        wheels = [str(Path(source) / f["file"]) for f in files]
        result = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-index", "--no-deps", "--no-compile",
                                 "--no-warn-script-location", "-q", "--target", str(staged), *wheels],
                                capture_output=True, text=True, errors="replace", timeout=900, creationflags=NO_WINDOW)
        if result.returncode:
            raise InstallError("Nie udało się zainstalować bibliotek: " + (result.stderr.strip().splitlines() or ["pip nie podał przyczyny"])[-1][:300])
        for group in sorted({f["group"] for f in files}):
            works, reason = probe(group, staged)
            if not works:
                raise InstallError(f"Zainstalowana biblioteka się nie wczytuje ({DISTRIBUTION[group]}): {reason}")
        if target.exists():
            # Naprawa tej samej wersji: stary folder może być właśnie w użyciu, więc nowy dostaje inną nazwę.
            name = f"{name}-{int(time.time())}"
            target = folder / name
        staged.replace(target)
        pointer = folder / "active.tmp"
        pointer.write_text(name, encoding="utf-8")
        pointer.replace(folder / "active")
    except (OSError, subprocess.SubprocessError) as exc:
        raise InstallError(f"Nie udało się zainstalować bibliotek: {exc}") from exc
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    return name


def clean_libraries(folder=None):
    """Po udanym uruchomieniu nowej wersji: starsze foldery bibliotek nie są już potrzebne."""
    folder = folder or LIBS
    current = active_libs(folder)
    if current:
        for path in folder.iterdir():
            if path.is_dir() and path != current:
                shutil.rmtree(path, ignore_errors=True)


# ------------------------------------------------------------------ pliki gry z kopią i cofaniem
def safe_members(archive, allowed):
    """Pozycje paczki o bezpiecznych ścieżkach; cokolwiek poza ``allowed`` (nazwy z najwyższego poziomu) odrzuca paczkę."""
    members = []
    for item in archive.infolist():
        if item.is_dir():
            continue
        parts = PurePosixPath(item.filename).parts
        if "\\" in item.filename or ":" in item.filename or item.filename.startswith("/") or ".." in parts or parts[0] not in allowed:
            raise InstallError("Paczka zawiera niedozwolony plik: " + item.filename[:80])
        members.append((item, "/".join(parts)))
    return members


class FileTransaction:
    """Zastępowanie plików w folderze z dziennikiem na dysku, żeby przerwaną instalację dało się cofnąć po restarcie."""

    def __init__(self, target, work):
        self.target, self.work = Path(target), Path(work)
        self.journal = self.work / "journal.json"
        self.backup = self.work / "kopia"

    def begin(self, names, size=0):
        """``names``: pliki do zapisania albo usunięcia, ``size``: ile zajmą nowe pliki."""
        shutil.rmtree(self.work, ignore_errors=True)
        self.backup.mkdir(parents=True)
        existing = [n for n in names if (self.target / n).exists()]
        need = sum((self.target / n).stat().st_size for n in existing) + size
        if shutil.disk_usage(self.target).free < need + 600_000_000:
            raise InstallError("Za mało miejsca na dysku z grą – zwolnij co najmniej 1 GB")
        for name in existing:
            (self.backup / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.target / name, self.backup / name)
        # Dziennik powstaje dopiero po kompletnej kopii: od tej chwili każdą przerwę da się cofnąć.
        temporary = self.journal.with_suffix(".tmp")
        temporary.write_text(json.dumps({"target": str(self.target), "replaced": existing, "added": [n for n in names if n not in set(existing)]}), encoding="utf-8")
        temporary.replace(self.journal)

    def commit(self):
        self.journal.unlink(missing_ok=True)
        shutil.rmtree(self.work, ignore_errors=True)

    def rollback(self):
        """Przywraca poprzedni stan; zwraca False, gdy nie ma czego cofać."""
        try:
            state = json.loads(self.journal.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        target = Path(state["target"])
        for name in state["replaced"]:
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.backup / name, target / name)
        for name in state["added"]:
            (target / name).unlink(missing_ok=True)
            folder = (target / name).parent
            while folder != target and folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
                folder = folder.parent
        self.commit()
        return True


# ------------------------------------------------------------------ Custom Shaders Patch
def csp_info(game_dir):
    """Wersja zainstalowanego CSP i to, co potrafi. Pusta wersja = nie ma albo jest uszkodzony."""
    game = Path(game_dir)
    present = [(game / name).is_file() for name in CSP_REQUIRED]
    info = {"present": any(present), "complete": all(present), "version": "", "build": "",
            "weather": (game / "extension/config/weather_fx.ini").is_file(), "rain": (game / RAIN_FILE).is_file()}
    if present[0]:
        try:
            with (game / "dwrite.dll").open("rb") as f:
                info["complete"] = info["complete"] and f.read(2) == b"MZ"
        except OSError:
            info["complete"] = False
    manifest = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        manifest.read(game / CSP_REQUIRED[1], encoding="utf-8-sig")
        info["version"] = manifest.get("VERSION", "SHADERS_PATCH", fallback="").strip()
        info["build"] = manifest.get("VERSION", "SHADERS_PATCH_BUILD", fallback="").strip()
    except (configparser.Error, OSError, UnicodeDecodeError):
        info["complete"] = False
    return info


def install_csp(archive_path, game_dir, game_running=lambda: False, progress=lambda percent: None):
    """Rozpakowuje CSP na folder gry; przy dowolnym błędzie gra zostaje w poprzednim stanie."""
    game = Path(game_dir)
    if game_running():
        raise InstallError("Zamknij Assetto Corsę przed instalacją Custom Shaders Patch")
    if not (game / "acs.exe").is_file():
        raise InstallError("Nie znaleziono Assetto Corsy na tym stanowisku")
    transaction = FileTransaction(game, game / "racecoach-instalacja")
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = safe_members(archive, ("dwrite.dll", "extension"))
            names = {name for _, name in members}
            if not all(name in names for name in CSP_REQUIRED):
                raise InstallError("Ten plik nie jest pełną paczką Custom Shaders Patch (brakuje dwrite.dll albo extension/config/data_manifest.ini)")
            # Plik ustawień deszczu po poprzedniej wersji udawałby, że nowa też ma ten moduł.
            stale = [n for n in (RAIN_FILE,) if n not in names and (game / n).is_file()]
            transaction.begin([*sorted(names), *stale])
            for name in stale:
                (game / name).unlink()
            for index, (item, name) in enumerate(members):
                path = game / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, path.open("wb") as target:
                    shutil.copyfileobj(source, target, 1 << 20)
                if index % 20 == 0:
                    progress(round(index * 100 / len(members)))
        info = csp_info(game)
        if not info["complete"] or not info["version"]:
            raise InstallError("Po rozpakowaniu Custom Shaders Patch jest niekompletny")
    except PermissionError as exc:
        transaction.rollback()
        raise InstallError("Windows nie pozwala zapisywać w folderze gry. Uruchom START-Stanowisko.bat na koncie, które ma dostęp do folderu "
                           "Assetto Corsy, albo wyłącz dla niego ochronę folderów") from exc
    except (OSError, zipfile.BadZipFile) as exc:
        transaction.rollback()
        raise InstallError(f"Nie udało się zainstalować Custom Shaders Patch: {exc}") from exc
    except InstallError:
        transaction.rollback()
        raise
    transaction.commit()
    return info


# ------------------------------------------------------------------ tory i auta z centrali
MOD_FOLDERS = ("content/cars/", "content/tracks/", "content/driver/", "content/fonts/", "content/texture/", "content/objects3D/",
               "extension/config/cars/", "extension/config/tracks/")


def mods_state(data_dir):
    """{"car:id" albo "track:id": suma paczki} – co zainstalował RaceCoach."""
    try:
        return json.loads((Path(data_dir) / "mods.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def install_mod(archive_path, game_dir, data_dir, items, digest, game_running=lambda: False, progress=lambda percent: None):
    """Dokłada tor albo auto. Tego, czego nie zainstalował RaceCoach, nie rusza: pomija foldery i wspólne pliki, które już są w grze."""
    game, owned = Path(game_dir), mods_state(data_dir)
    if game_running():
        raise InstallError("Zamknij Assetto Corsę przed instalacją")
    if not (game / "acs.exe").is_file():
        raise InstallError("Nie znaleziono Assetto Corsy na tym stanowisku")
    folders = {f"content/{i['kind']}s/{i['id']}/": f"{i['kind']}:{i['id']}" for i in items}
    wanted = {folder: key for folder, key in folders.items() if key in owned or not (game / folder).exists()}
    if not wanted:
        raise InstallError("Ten tor albo auto jest już w grze i nie pochodzi z RaceCoach, więc zostaje bez zmian")
    transaction = FileTransaction(game, game / "racecoach-instalacja")
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = []
            for item, name in safe_members(archive, ("content", "extension")):
                if not name.startswith(MOD_FOLDERS):
                    raise InstallError("Paczka zawiera niedozwolony plik: " + name[:80])
                folder = "/".join(name.split("/")[:3]) + "/"
                if folder in wanted or (not name.startswith(("content/cars/", "content/tracks/")) and not (game / name).exists()):
                    members.append((item, name))
            names = {name for _, name in members}
            # Nowa wersja tego samego toru: pliki, których już nie ma, też znikają.
            stale = [p.relative_to(game).as_posix() for folder in wanted for p in (game / folder).rglob("*") if p.is_file()]
            stale = [n for n in stale if n not in names]
            transaction.begin([*sorted(names), *stale], sum(item.file_size for item, _ in members))
            for name in stale:
                (game / name).unlink()
            for index, (item, name) in enumerate(members):
                path = game / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, path.open("wb") as target:
                    shutil.copyfileobj(source, target, 1 << 20)
                if index % 20 == 0:
                    progress(round(index * 100 / len(members)))
        owned.update({key: digest for key in wanted.values()})
        temporary = Path(data_dir) / "mods.tmp"
        temporary.write_text(json.dumps(owned), encoding="utf-8")
        temporary.replace(Path(data_dir) / "mods.json")
    except PermissionError as exc:
        transaction.rollback()
        raise InstallError("Windows nie pozwala zapisywać w folderze gry – sprawdź uprawnienia do folderu Assetto Corsy") from exc
    except (OSError, zipfile.BadZipFile) as exc:
        transaction.rollback()
        raise InstallError(f"Nie udało się zainstalować: {exc}") from exc
    except InstallError:
        transaction.rollback()
        raise
    transaction.commit()
    return sorted(wanted.values())


def recover_game(game_dir):
    """Przy starcie agenta: instalacja przerwana awarią wraca do stanu sprzed niej."""
    transaction = FileTransaction(game_dir, Path(game_dir) / "racecoach-instalacja")
    if transaction.rollback():
        log.warning("Cofnięto przerwaną instalację w folderze gry")
        return True
    shutil.rmtree(transaction.work, ignore_errors=True)
    return False


# ------------------------------------------------------------------ sterownik bazy DD (wheel-control)
def ddcontrol_path(folder=None):
    """(folder, wersja) sterownika zainstalowanego z panelu albo (None, "")."""
    folder = folder or DDCONTROL
    try:
        active = json.loads((folder / "active.json").read_text(encoding="utf-8"))
        path = folder / active["folder"]
        return (path, active["version"]) if path.parent == folder and (path / "ddcontrol/core.py").is_file() else (None, "")
    except (OSError, ValueError, KeyError):
        return None, ""


def install_ddcontrol(archive_path, commit, label, folder=None):
    folder = folder or DDCONTROL
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise InstallError("Niepoprawna wersja sterownika bazy")
    target, staged = folder / commit[:12], folder / (commit[:12] + ".new")
    shutil.rmtree(staged, ignore_errors=True)
    try:
        with zipfile.ZipFile(archive_path) as archive:
            for item in archive.infolist():
                parts = PurePosixPath(item.filename).parts
                if item.is_dir():
                    continue
                if "\\" in item.filename or ":" in item.filename or item.filename.startswith("/") or ".." in parts:
                    raise InstallError("Paczka zawiera niedozwolony plik: " + item.filename[:80])
                path = staged.joinpath(*parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.read(item))
        if not (staged / "ddcontrol/core.py").is_file():
            raise InstallError("Ta wersja wheel-control nie zawiera sterownika (ddcontrol/core.py) – wybierz inną")
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import ddcontrol.openffboard.driver, ddcontrol.ffbeast.driver, ddcontrol.gamepads")
        result = subprocess.run([sys.executable, "-c", code, str(staged)], capture_output=True, text=True, errors="replace", timeout=60,
                                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, creationflags=NO_WINDOW)
        if result.returncode:
            raise InstallError("Ta wersja wheel-control nie uruchamia się na stanowisku: " + (result.stderr.strip().splitlines() or [""])[-1][:200])
        if not target.exists():
            staged.replace(target)
        pointer = folder / "active.tmp"
        pointer.write_text(json.dumps({"folder": target.name, "version": label, "commit": commit}, ensure_ascii=False), encoding="utf-8")
        pointer.replace(folder / "active.json")
    except (OSError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        raise InstallError(f"Nie udało się zainstalować sterownika bazy: {exc}") from exc
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    return label


# ------------------------------------------------------------------ nagrane frazy głosu
def voice_pack_state(data_dir):
    try:
        return json.loads((Path(data_dir) / "voice-pack.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def install_voice_pack(archive_path, data_dir, digest):
    folder = Path(data_dir) / "voice-cache"
    folder.mkdir(parents=True, exist_ok=True)
    count = 0
    try:
        with zipfile.ZipFile(archive_path) as archive:
            for item in archive.infolist():
                if not re.fullmatch(r"[0-9a-f]{20}\.mp3", item.filename):
                    raise InstallError("Paczka głosu zawiera niedozwolony plik")
                target = folder / item.filename
                temporary = target.with_suffix(".part")
                temporary.write_bytes(archive.read(item))
                temporary.replace(target)
                count += 1
    except (OSError, zipfile.BadZipFile) as exc:
        raise InstallError(f"Nie udało się zapisać nagranych fraz: {exc}") from exc
    (Path(data_dir) / "voice-pack.json").write_text(json.dumps({"sha256": digest, "count": count}), encoding="utf-8")
    return count


# ------------------------------------------------------------------ stan pakietów
def steam_running():
    if os.name != "nt":
        return True
    try:
        result = subprocess.run(["tasklist", "/FI", "IMAGENAME eq steam.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace",
                                timeout=10, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return True
    return '"steam.exe"' in result.stdout.lower()


def library_report(group):
    """Stan jednej biblioteki: brak, nie wczytuje się, starsza niż ustalona albo działa."""
    version = installed_version(group)
    wanted = next((f["version"] for f in libraries((group,)) if f["name"].lower() == DISTRIBUTION[group].lower()), "")
    if not version:
        return {"state": "missing", "version": "", "wanted": wanted}
    works, reason = probe(group)
    if not works:
        return {"state": "error", "version": version, "wanted": wanted, "reason": reason}
    return {"state": "outdated" if wanted and number(version) < number(wanted) else "ok", "version": version, "wanted": wanted}


def csp_report(game_dir, seen=None):
    """``seen``: ostatni wynik wczytania w grze {"build", "loaded"}. Plików nie da się sprawdzić bez uruchomienia gry."""
    info = csp_info(game_dir)
    wanted = CATALOG["csp"]["version"]
    report = {"version": info["version"], "build": info["build"], "wanted": wanted, "weather": info["weather"], "rain": info["rain"], "loaded": None}
    if not info["present"]:
        return {**report, "state": "missing", "rain": False, "weather": False}
    if not info["complete"]:
        return {**report, "state": "error", "reason": "Instalacja jest niekompletna albo uszkodzona"}
    if seen and seen.get("build") == info["build"]:
        report["loaded"] = seen.get("loaded")
        if seen.get("loaded") is False:
            return {**report, "state": "error", "reason": "Custom Shaders Patch jest w folderze gry, ale gra go nie wczytała"}
    # Wersja z deszczem jest cenniejsza niż nowsza publiczna, która go nie ma.
    if number(info["version"]) < number(wanted) and not info["rain"]:
        return {**report, "state": "outdated"}
    return {**report, "state": "ok"}


# ------------------------------------------------------------------ START-Stanowisko.bat: pierwsza instalacja bez centrali
def download(entry, folder, progress=lambda percent: None):
    """Pobiera plik z oficjalnego źródła i sprawdza sumę; gotowego pliku nie pobiera drugi raz."""
    import httpx
    path = Path(folder) / entry["file"]
    if path.is_file() and sha256(path) == entry["sha256"]:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    digest, size = hashlib.sha256(), 0
    try:
        with httpx.stream("GET", entry["url"], follow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            with temporary.open("wb") as f:
                for block in response.iter_bytes(1 << 18):
                    f.write(block)
                    digest.update(block)
                    size += len(block)
                    if size > entry["size"]:
                        raise InstallError(f"Pobrany plik {entry['file']} ma inny rozmiar niż oczekiwany – źródło mogło się zmienić")
                    progress(round(size * 100 / entry["size"]))
        if digest.hexdigest() != entry["sha256"]:
            raise InstallError(f"Suma kontrolna {entry['file']} się nie zgadza – plik został odrzucony")
        temporary.replace(path)
    except (httpx.HTTPError, OSError) as exc:
        raise InstallError(f"Nie udało się pobrać {entry['file']} – sprawdź połączenie z internetem ({exc.__class__.__name__})") from exc
    finally:
        temporary.unlink(missing_ok=True)
    return path


def setup(game_dir, groups=GROUPS):
    """Doinstalowuje to, czego brakuje, prosto z oficjalnych źródeł. Zwraca listę problemów (puste = komplet)."""
    from .launcher import game_running
    cache, problems = ROOT / "libs" / "pobrane", []

    def show(name):
        last = [-1]

        def step(percent):
            if percent >= last[0] + 10 or percent >= 100 > last[0]:
                last[0] = percent
                print(f"  {name}: {percent}%", flush=True)
        return step
    recover_game(game_dir)
    missing = [g for g in groups if library_report(g)["state"] != "ok"]
    if missing:
        try:
            files = libraries(groups)
            total = sum(f["size"] for f in files) // 10 ** 6
            print(f"  Biblioteki ({', '.join(DISTRIBUTION[g] for g in groups)}, ok. {total} MB)...", flush=True)
            for f in files:
                download(f, cache, show(f["name"]) if f["size"] > 20_000_000 else lambda p: None)
            install_libraries(files, cache)
            print("  Biblioteki gotowe", flush=True)
        except InstallError as exc:
            problems.append(str(exc))
    if csp_report(game_dir)["state"] in ("missing", "error", "outdated"):
        try:
            print("  Custom Shaders Patch " + CATALOG["csp"]["version"] + "...", flush=True)
            archive = download(CATALOG["csp"], cache, show("Custom Shaders Patch"))
            print("  Custom Shaders Patch zainstalowany: " + install_csp(archive, game_dir, game_running)["version"], flush=True)
        except InstallError as exc:
            problems.append(str(exc))
    if not problems:
        shutil.rmtree(cache, ignore_errors=True)
    return problems


def main():
    parser = argparse.ArgumentParser(description="Pakiety stanowiska RaceCoach z oficjalnych źródeł")
    parser.add_argument("--game-dir", required=True)
    parser.add_argument("--without-overlay", action="store_true")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    started = time.monotonic()
    problems = setup(args.game_dir, tuple(g for g in GROUPS if g != "overlay" or not args.without_overlay))
    for problem in problems:
        print("  ! " + problem)
    if not problems:
        print(f"  Pakiety stanowiska gotowe ({time.monotonic() - started:.0f} s)")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
