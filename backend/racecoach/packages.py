"""Magazyn pakietów na centrali: pobiera je raz z oficjalnych źródeł, sprawdza sumy i wydaje stanowiskom.

Ustalone wersje i sumy są w ``agent/racecoach_agent/packages.json``. Pliki leżą w ``<dane>/packages`` pod nazwą swojej sumy
sha256, więc stanowisko zawsze dostaje dokładnie to, co zostało sprawdzone – także wtedy, gdy centrala nie ma internetu.
Dwa rodzaje plików nie mają sumy w katalogu:

* sterownik bazy DD (``wheel-control``): wersję wybiera instruktor, a każdy plik jest porównywany z sumami, które podaje GitHub
  dla tego commita,
* własny plik instruktora (Custom Shaders Patch z deszczem, tor, auto): sprawdzana jest budowa paczki, a jej pochodzenie
  potwierdza instruktor.
"""
from __future__ import annotations

import configparser
import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
import zlib
from pathlib import Path, PurePosixPath

import httpx

from .agent_update import AGENT_DIR

log = logging.getLogger(__name__)
CATALOG = json.loads((AGENT_DIR / "racecoach_agent/packages.json").read_text(encoding="utf-8")) if AGENT_DIR.is_dir() else None
CSP_LIMIT = 1_500_000_000
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class PackageError(RuntimeError):
    """Komunikat dla instruktora."""


def python_libraries(groups, python):
    return [f for f in CATALOG["libraries"] if f["group"] in groups and (f["python"] == "any" or python in f["python"])]


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def deterministic_zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def inspect_csp(path):
    """Wersja i możliwości paczki CSP; PackageError, gdy to nie jest pełna paczka."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = set()
            for item in archive.infolist():
                parts = PurePosixPath(item.filename).parts
                if item.is_dir():
                    continue
                if "\\" in item.filename or ":" in item.filename or item.filename.startswith("/") or ".." in parts or parts[0] not in ("dwrite.dll", "extension"):
                    raise PackageError("To nie jest paczka Custom Shaders Patch: zawiera pliki spoza dwrite.dll i folderu extension. "
                                       "Wskaż plik .zip pobrany ze strony autora, bez przepakowywania")
                names.add("/".join(parts))
            if not {"dwrite.dll", "extension/config/data_manifest.ini"} <= names:
                raise PackageError("W pliku brakuje dwrite.dll albo extension/config/data_manifest.ini – to nie jest pełna paczka Custom Shaders Patch")
            with archive.open("dwrite.dll") as f:
                if f.read(2) != b"MZ":
                    raise PackageError("Plik dwrite.dll w paczce jest uszkodzony")
            manifest = configparser.ConfigParser(interpolation=None, strict=False)
            manifest.read_string(archive.read("extension/config/data_manifest.ini").decode("utf-8-sig", "replace"))
    except zipfile.BadZipFile:
        raise PackageError("To nie jest plik .zip albo jest uszkodzony. Pobierz go ponownie ze strony autora") from None
    except configparser.Error:
        raise PackageError("Nie można odczytać wersji Custom Shaders Patch z tej paczki") from None
    version = manifest.get("VERSION", "SHADERS_PATCH", fallback="").strip()
    if not version:
        raise PackageError("Nie można odczytać wersji Custom Shaders Patch z tej paczki")
    return {"version": version[:40], "build": manifest.get("VERSION", "SHADERS_PATCH_BUILD", fallback="").strip()[:20],
            "rain": "extension/config/rain_fx.ini" in names}


# Co z paczki z torem albo autem trafia do gry: sam tor lub auto i wspólne pliki, których używają (kierowca, czcionki, oświetlenie CSP).
MOD_PLACES = {("content", "cars"): 3, ("content", "tracks"): 3, ("content", "driver"): 2, ("content", "fonts"): 2, ("content", "texture"): 2,
              ("content", "objects3D"): 2, ("extension", "config", "cars"): 3, ("extension", "config", "tracks"): 3}
PROGRAMS = {".exe", ".dll", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".js", ".msi", ".scr", ".lnk", ".py"}
MOD_LIMIT, MOD_UNPACKED = 3_000_000_000, 8_000_000_000


def ui_name(data, fallback):
    """Nazwa z ui_car.json albo ui_track.json; te pliki bywają niepoprawnym JSON-em."""
    match = re.search(r'"name"\s*:\s*"([^"]{1,100})"', data.decode("utf-8-sig", "replace"))
    return match.group(1).strip() if match and match.group(1).strip() else fallback


def inspect_mod(archive, name=""):
    """Co jest w paczce: ([{"kind", "id", "name"}], {plik w grze: pozycja archiwum}). PackageError, gdy to nie tor ani auto."""
    entries = []
    for item in archive.infolist():
        if item.is_dir():
            continue
        parts = PurePosixPath(item.filename).parts
        if "\\" in item.filename or ":" in item.filename or item.filename.startswith("/") or ".." in parts:
            raise PackageError("Paczka zawiera plik o niedozwolonej nazwie: " + item.filename[:80])
        if item.flag_bits & 1:
            raise PackageError("Paczka jest zabezpieczona hasłem – rozpakuj ją i spakuj do .zip bez hasła")
        entries.append((item, parts))
    if sum(item.file_size for item, _ in entries) > MOD_UNPACKED:
        raise PackageError("Paczka jest za duża po rozpakowaniu (ponad 8 GB)")
    files = {}
    for item, parts in entries:
        low = [p.lower() for p in parts]
        for i in range(len(parts) - 1):
            place = next((k for k in MOD_PLACES if tuple(low[i:i + len(k)]) == tuple(p.lower() for p in k)), None)
            if place:
                if len(parts) - i > MOD_PLACES[place]:
                    files["/".join((*place, *parts[i + len(place):]))] = item
                break
    if not any(f.startswith(("content/cars/", "content/tracks/")) for f in files):
        # Sam folder toru albo auta, bez „content/…”: poznajemy go po pliku z opisem.
        for item, parts in entries:
            low = [p.lower() for p in parts]
            kind = {"ui_car.json": "cars", "ui_track.json": "tracks"}.get(low[-1])
            if not kind or "ui" not in low[:-1]:
                continue
            root = parts[:low.index("ui")]
            if not root:
                raise PackageError("Spakuj cały folder toru albo auta, a nie samą jego zawartość – nazwa folderu jest potrzebna grze")
            for other, path in entries:
                if path[:len(root)] == root and len(path) > len(root):
                    files["/".join(("content", kind, root[-1], *path[len(root):]))] = other
    items, kept = [], {}
    for folder in sorted({tuple(f.split("/")[:3]) for f in files if f.startswith(("content/cars/", "content/tracks/"))}):
        prefix, kind = "/".join(folder) + "/", folder[1][:-1]
        own = {f[len(prefix):].lower(): f for f in files if f.startswith(prefix)}
        data = any(f in ("data.acd",) or f.startswith("data/") or f.endswith("/data.acd") or (kind == "track" and "/data/" in f) for f in own)
        if not data or not any(f.endswith(".kn5") for f in own):
            continue        # same skiny albo dodatki do auta, którego w paczce nie ma
        if not re.fullmatch(r"[\w.&()+\- ]{1,80}", folder[2]) or folder[2].endswith((".", " ")):
            raise PackageError("Folder ma nazwę, której gra nie przyjmie: " + folder[2][:80])
        ui = own.get(f"ui/ui_{kind}.json") or next((own[f] for f in sorted(own) if f.endswith(f"ui_{kind}.json")), None)
        items.append({"kind": kind, "id": folder[2], "name": ui_name(archive.read(files[ui]), folder[2]) if ui else folder[2]})
        kept.update({f: files[f] for f in own.values()})
    if not items:
        raise PackageError("W pliku nie ma kompletnego toru ani auta Assetto Corsy (modelu .kn5 i danych). Wskaż plik .zip z torem albo autem")
    kept.update({f: i for f, i in files.items() if not f.startswith(("content/cars/", "content/tracks/"))})
    program = next((f for f in kept if PurePosixPath(f).suffix.lower() in PROGRAMS), None)
    if program:
        raise PackageError("Paczka zawiera program (" + PurePosixPath(program).name[:60] + "), a tory i auta go nie potrzebują. Nie została dodana")
    return items, kept


class PackageStore:
    def __init__(self, data_dir, client=None):
        self.folder = Path(data_dir) / "packages"
        self.client = client or (lambda: httpx.Client(follow_redirects=True, timeout=60))
        self.lock = threading.RLock()
        self.busy = {}        # sha256 → blokada: ten sam plik pobiera tylko jeden wątek naraz
        self.versions = None  # ostatnia lista wersji wheel-control (czas, lista, błąd)

    # ------------------------------------------------------------------ spis plików
    def index(self):
        try:
            return json.loads((self.folder / "index.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def record(self, sha, info):
        with self.lock:
            index = self.index()
            if info is None:
                index.pop(sha, None)
            else:
                index[sha] = {**info, "added": time.time()}
            self.folder.mkdir(parents=True, exist_ok=True)
            temporary = self.folder / "index.tmp"
            temporary.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self.folder / "index.json")

    def path(self, sha):
        """Plik do wydania stanowisku albo None. Nazwa pliku jest jego sumą, więc nie da się poprosić o nic innego."""
        if not re.fullmatch(r"[0-9a-f]{64}", sha or ""):
            return None
        path = self.folder / sha
        return path if path.is_file() else None

    def find(self, kind, **fields):
        for sha, info in self.index().items():
            if info.get("kind") == kind and all(info.get(k) == v for k, v in fields.items()) and self.path(sha):
                return {**info, "sha256": sha}
        return None

    def keep(self, data, kind, file, **info):
        """Zapisuje gotową zawartość i zwraca jej opis (jak pozycja katalogu)."""
        sha = hashlib.sha256(data).hexdigest()
        self.folder.mkdir(parents=True, exist_ok=True)
        temporary = self.folder / (sha + ".part")
        temporary.write_bytes(data)
        temporary.replace(self.folder / sha)
        self.record(sha, {"kind": kind, "file": file, "size": len(data), **info})
        return {"file": file, "size": len(data), "sha256": sha, "kind": kind, **info}

    # ------------------------------------------------------------------ pobieranie
    def ensure(self, entry, kind, progress=lambda percent: None):
        """Plik z katalogu: gotowy w magazynie albo pobrany z oficjalnego adresu i sprawdzony."""
        sha = entry["sha256"]
        with self.lock:
            own = self.busy.setdefault(sha, threading.Lock())
        with own:
            if self.path(sha):
                return entry
            self.folder.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(self.folder).free < entry["size"] + 300_000_000:
                raise PackageError("Za mało miejsca na dysku centrali na pobranie pakietów")
            temporary, digest, size = self.folder / (sha + ".part"), hashlib.sha256(), 0
            try:
                with self.client() as client, client.stream("GET", entry["url"]) as response:
                    if response.status_code != 200:
                        raise PackageError(f"Źródło nie wydało pliku {entry['file']} (HTTP {response.status_code}). Spróbuj później")
                    with temporary.open("wb") as f:
                        for block in response.iter_bytes(1 << 18):
                            size += len(block)
                            if size > entry["size"]:
                                raise PackageError(f"Plik {entry['file']} ma inny rozmiar niż ustalony – źródło mogło się zmienić. Nie został użyty")
                            f.write(block)
                            digest.update(block)
                            progress(min(99, round(size * 100 / entry["size"])))
                if digest.hexdigest() != sha:
                    raise PackageError(f"Suma kontrolna pliku {entry['file']} się nie zgadza. Nie został użyty")
                temporary.replace(self.folder / sha)
            except (httpx.HTTPError, OSError) as exc:
                raise PackageError(f"Centrala nie pobrała pliku {entry['file']} – sprawdź jej połączenie z internetem ({type(exc).__name__})") from exc
            finally:
                temporary.unlink(missing_ok=True)
            self.record(sha, {"kind": kind, "file": entry["file"], "size": entry["size"], "version": entry.get("version", "")})
            return entry

    # ------------------------------------------------------------------ Custom Shaders Patch
    def csp_list(self):
        """Ustalona wersja i pliki wskazane przez instruktora."""
        pinned = CATALOG["csp"]
        rows = [{"sha256": pinned["sha256"], "version": pinned["version"], "rain": False, "custom": False, "ready": bool(self.path(pinned["sha256"]))}]
        for sha, info in self.index().items():
            if info.get("kind") == "csp-custom" and self.path(sha):
                rows.append({"sha256": sha, "version": info["version"], "rain": info["rain"], "custom": True, "ready": True, "name": info["name"]})
        return rows

    def csp_default(self, weather=None):
        """Wersja, którą wgrywa „Przygotuj stanowisko”: najnowsza dodana z deszczem, a bez niej ustalona publiczna.
        Stanowisko z wybranym WeatherFX (``weather``) zostaje przy publicznej."""
        with_rain = [(info["added"], sha, info) for sha, info in self.index().items()
                     if info.get("kind") == "csp-custom" and info.get("rain") and self.path(sha)]
        if not with_rain or weather == "weatherfx":
            return {"sha256": CATALOG["csp"]["sha256"], "version": CATALOG["csp"]["version"], "rain": False}
        _, sha, info = max(with_rain, key=lambda row: row[0])
        return {"sha256": sha, "version": info["version"], "rain": True}

    def csp_entry(self, sha, progress=lambda percent: None):
        pinned = CATALOG["csp"]
        if sha is None:
            sha = self.csp_default()["sha256"]
        if sha == pinned["sha256"]:
            return self.ensure(pinned, "csp", progress)
        info = self.index().get(sha)
        if not info or info.get("kind") != "csp-custom" or not self.path(sha):
            raise PackageError("Nie ma już wskazanego pliku Custom Shaders Patch – dodaj go ponownie")
        return {"file": info["file"], "size": info["size"], "sha256": sha, "version": info["version"]}

    def add_csp(self, temporary, name):
        info = inspect_csp(temporary)
        sha, size = file_sha256(temporary), Path(temporary).stat().st_size
        if sha == CATALOG["csp"]["sha256"]:
            Path(temporary).replace(self.folder / sha)
            self.record(sha, {"kind": "csp", "file": CATALOG["csp"]["file"], "size": size, "version": info["version"]})
            return {**info, "sha256": sha, "custom": False}
        Path(temporary).replace(self.folder / sha)
        self.record(sha, {"kind": "csp-custom", "file": f"csp-{sha[:12]}.zip", "size": size, "name": name[:120], **info})
        return {**info, "sha256": sha, "custom": True}

    def remove_csp(self, sha):
        if (self.index().get(sha) or {}).get("kind") != "csp-custom":
            raise PackageError("Usunąć można tylko własny plik")
        (self.folder / sha).unlink(missing_ok=True)
        self.record(sha, None)

    # ------------------------------------------------------------------ tory i auta
    def mods(self):
        return [{"sha256": sha, "name": info["name"], "size": info["size"], "items": info["items"], "file": info["file"]}
                for sha, info in sorted(self.index().items(), key=lambda row: row[1].get("added", 0)) if info.get("kind") == "mod" and self.path(sha)]

    def add_mod(self, temporary, name):
        """Przepakowuje do układu folderu gry, więc stanowiska dostają tylko tor lub auto, bez instrukcji i zrzutów."""
        packed = self.folder / (Path(temporary).name + ".mod")
        try:
            with zipfile.ZipFile(temporary) as archive:
                items, files = inspect_mod(archive, name)
                size = sum(item.file_size for item in files.values())
                if shutil.disk_usage(self.folder).free < size + 300_000_000:
                    raise PackageError("Za mało miejsca na dysku centrali na ten plik")
                with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as target:
                    for path, item in sorted(files.items()):
                        entry = zipfile.ZipInfo(path, (2020, 1, 1, 0, 0, 0))
                        entry.compress_type = zipfile.ZIP_DEFLATED
                        with archive.open(item) as source, target.open(entry, "w", force_zip64=True) as out:
                            shutil.copyfileobj(source, out, 1 << 20)
            sha = file_sha256(packed)
            packed.replace(self.folder / sha)
        except (zipfile.BadZipFile, NotImplementedError, EOFError, zlib.error):
            raise PackageError("To nie jest plik .zip albo jest uszkodzony. Mod w .rar albo .7z rozpakuj i spakuj do .zip") from None
        finally:
            packed.unlink(missing_ok=True)
        keys = {(i["kind"], i["id"].lower()) for i in items}
        for old in self.mods():     # nowa wersja tego samego toru albo auta zastępuje poprzednią
            if old["sha256"] != sha and {(i["kind"], i["id"].lower()) for i in old["items"]} <= keys:
                self.remove_mod(old["sha256"])
        title = ", ".join(i["name"] for i in items[:3]) + (f" i {len(items) - 3} więcej" if len(items) > 3 else "")
        info = {"kind": "mod", "file": f"mod-{sha[:12]}.zip", "size": (self.folder / sha).stat().st_size, "name": title, "items": items}
        self.record(sha, info)
        return {**info, "sha256": sha}

    def remove_mod(self, sha):
        if (self.index().get(sha) or {}).get("kind") != "mod":
            raise PackageError("Nie ma takiego pliku")
        (self.folder / sha).unlink(missing_ok=True)
        self.record(sha, None)

    # ------------------------------------------------------------------ sterownik bazy DD
    def ddcontrol_versions(self):
        """Gałęzie i ostatnie zmiany wheel-control do wyboru. Bez internetu: wersje już pobrane."""
        if self.versions and time.time() - self.versions[0] < 600:
            return self.versions[1], self.versions[2]
        repository, rows, seen, error = CATALOG["ddcontrol"]["repository"], [], set(), ""
        try:
            with self.client() as client:
                base = f"https://api.github.com/repos/{repository}"
                main = client.get(base).raise_for_status().json()["default_branch"]
                branches = client.get(base + "/branches?per_page=50").raise_for_status().json()
                commits = client.get(base + "/commits?per_page=20").raise_for_status().json()
            by_sha = {c["sha"]: c for c in commits}

            def add(sha, title, newest=False):
                commit = by_sha.get(sha)
                if sha not in seen:
                    seen.add(sha)
                    rows.append({"commit": sha, "label": title, "date": commit["commit"]["committer"]["date"] if commit else "", "newest": newest})
            for branch in sorted(branches, key=lambda b: b["name"] != main):
                newest = branch["name"] == main
                add(branch["commit"]["sha"], f"{'najnowsza' if newest else 'gałąź'} · {branch['name']}", newest)
            for c in commits:
                add(c["sha"], c["commit"]["message"].splitlines()[0][:90])
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            log.info("Lista wersji wheel-control niedostępna: %s", exc)
            error = "Centrala nie ma połączenia z GitHubem – do wyboru są tylko wersje pobrane wcześniej"
            for info in self.index().values():
                if info.get("kind") == "ddcontrol" and info["commit"] not in seen:
                    seen.add(info["commit"])
                    rows.append({"commit": info["commit"], "label": info["version"], "date": "", "newest": False})
        self.versions = (time.time() - (540 if error else 0), rows, error)     # po błędzie spróbujemy znów za minutę
        return rows, error

    def ddcontrol_entry(self, commit=None):
        versions, error = self.ddcontrol_versions()
        if commit is None:
            chosen = next((v for v in versions if v["newest"]), versions[0] if versions else None)
            if not chosen:
                raise PackageError(error or "Nie ma żadnej wersji wheel-control do wyboru")
            commit = chosen["commit"]
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise PackageError("Niepoprawna wersja sterownika bazy")
        ready = self.find("ddcontrol", commit=commit)
        if ready:
            return ready
        chosen = next((v for v in versions if v["commit"] == commit), None)
        if not chosen:
            raise PackageError("Tej wersji wheel-control nie ma na liście")
        repository, files = CATALOG["ddcontrol"]["repository"], {}
        try:
            with self.client() as client:
                tree = client.get(f"https://api.github.com/repos/{repository}/git/trees/{commit}?recursive=1").raise_for_status().json()
                archive = client.get(f"https://codeload.github.com/{repository}/zip/{commit}").raise_for_status().content
            wanted = {t["path"]: t["sha"] for t in tree["tree"] if t["type"] == "blob" and t["path"].startswith("ddcontrol/")}
            with zipfile.ZipFile(io.BytesIO(archive)) as source:
                for item in source.infolist():
                    name = item.filename.split("/", 1)[1] if "/" in item.filename else ""
                    if name in wanted:
                        files[name] = source.read(item)
        except (httpx.HTTPError, KeyError, TypeError, ValueError, zipfile.BadZipFile) as exc:
            raise PackageError(f"Centrala nie pobrała wheel-control z GitHuba – sprawdź internet ({type(exc).__name__})") from exc
        # Suma każdego pliku musi zgadzać się z tą, którą GitHub podaje dla tego commita.
        for name, sha in wanted.items():
            data = files.get(name)
            if data is None or hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != sha:
                raise PackageError("Pobrany wheel-control nie zgadza się z wybraną wersją. Nie został użyty")
        if "ddcontrol/core.py" not in files:
            raise PackageError("Ta wersja wheel-control nie zawiera sterownika bazy – wybierz inną")
        label = f"{commit[:7]} · {chosen['label']}"[:120]
        return self.keep(deterministic_zip(files), "ddcontrol", f"wheel-control-{commit[:12]}.zip", commit=commit, version=label)

    # ------------------------------------------------------------------ nagrane frazy głosu
    def voice_key(self):
        """Zmiana treści fraz albo głosu w kodzie agenta oznacza nową paczkę."""
        data = (AGENT_DIR / "racecoach_agent/voice.py").read_bytes().replace(b"\r\n", b"\n")
        return hashlib.sha256(data).hexdigest()[:16]

    def voice_pack(self):
        return self.find("voice-pack", key=self.voice_key())

    def ensure_voice_pack(self, progress=lambda percent: None):
        """Nagrywa typowe frazy raz (wymaga internetu na centrali); potem wystarcza kopia."""
        with self.lock:
            own = self.busy.setdefault("voice", threading.Lock())
        with own:
            ready = self.voice_pack()
            if ready:
                return ready
            python = f"{sys.version_info.major}.{sys.version_info.minor}"
            tools, recorded = self.folder / f"voice-tools-{python}", self.folder / ("voice-" + self.voice_key())
            if not (tools / "edge_tts").is_dir():
                files = python_libraries(("voice",), python)
                if not files:
                    raise PackageError(f"Brak biblioteki głosu dla Pythona {python} na centrali")
                for f in files:
                    self.ensure(f, "library")
                shutil.rmtree(tools, ignore_errors=True)
                staged = self.folder / "voice-tools.new"
                shutil.rmtree(staged, ignore_errors=True)
                wheels = self.folder / "voice-wheels"
                wheels.mkdir(exist_ok=True)
                for f in files:
                    shutil.copyfile(self.folder / f["sha256"], wheels / f["file"])
                result = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-index", "--no-deps", "-q", "--target", str(staged),
                                         *[str(wheels / f["file"]) for f in files]], capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW)
                shutil.rmtree(wheels, ignore_errors=True)
                if result.returncode:
                    raise PackageError("Nie udało się przygotować nagrywania głosu na centrali")
                staged.replace(tools)
            env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(tools), str(AGENT_DIR))), "PYTHONIOENCODING": "utf-8"}
            process = subprocess.Popen([sys.executable, "-m", "racecoach_agent.voicepack", str(recorded)], cwd=AGENT_DIR, env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, creationflags=NO_WINDOW)
            for line in process.stdout:
                if line.strip().isdigit():
                    progress(min(99, int(line)))
            if process.wait():
                raise PackageError("Centrala nie nagrała fraz trenera – sprawdź jej połączenie z internetem. Nagrane dotąd frazy zostaną użyte przy następnej próbie")
            files = {p.name: p.read_bytes() for p in recorded.glob("*.mp3")}
            for sha, info in self.index().items():
                if info.get("kind") == "voice-pack":       # poprzednie nagrania (zmienione teksty) nie są już potrzebne
                    (self.folder / sha).unlink(missing_ok=True)
                    self.record(sha, None)
            entry = self.keep(deterministic_zip(files), "voice-pack", "voice-pack.zip", key=self.voice_key(), count=len(files))
            shutil.rmtree(recorded, ignore_errors=True)
            return entry
