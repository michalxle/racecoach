"""Aktualizacja agenta z centrali (polecenie ``update_agent`` z panelu instruktora).

Paczka jest sprawdzana (suma z polecenia, ścieżki plików), rozpakowana obok i próbnie wczytana osobnym procesem.
Dopiero działająca wersja zastępuje pliki, a poprzednia zostaje w folderze danych agenta (``poprzednia-wersja``).
Nowe zależności instaluje START-Stanowisko.bat przy ponownym uruchomieniu (kod wyjścia RESTART).
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]      # folder agent/ (racecoach_agent + pyproject.toml)
RESTART = 75
MAX_BYTES = 50_000_000
TEXT = {".py", ".js", ".css", ".html", ".lua", ".ini", ".toml", ".json"}


def agent_files(folder):
    folder = Path(folder)
    found = [p for p in (folder / "racecoach_agent").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    return sorted([(p.relative_to(folder).as_posix(), p) for p in found + [folder / "pyproject.toml"] if p.is_file()])


def build_id(folder=ROOT):
    """Skrót wersji – algorytm wspólny z centralą (backend/racecoach/agent_update.py)."""
    digest = hashlib.sha256()
    for name, path in agent_files(folder):
        data = path.read_bytes()
        if path.suffix in TEXT:
            data = data.replace(b"\r\n", b"\n")
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()[:16]


def can_update(folder=ROOT):
    """Podmiana działa przy uruchomieniu z folderu RaceCoach (START-Stanowisko.bat), nie z pakietu w site-packages."""
    return (Path(folder) / "pyproject.toml").is_file() and os.access(folder, os.W_OK)


def unpack(content, sha256, target):
    if len(content) > MAX_BYTES or hashlib.sha256(content).hexdigest() != sha256:
        raise RuntimeError("Paczka aktualizacji jest uszkodzona – spróbuj ponownie")
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if sum(i.file_size for i in archive.infolist()) > MAX_BYTES:
            raise RuntimeError("Paczka aktualizacji jest za duża")
        for item in archive.infolist():
            parts = PurePosixPath(item.filename).parts
            allowed = item.filename == "pyproject.toml" or (len(parts) > 1 and parts[0] == "racecoach_agent")
            if not allowed or ".." in parts or "\\" in item.filename or ":" in item.filename:
                raise RuntimeError("Paczka aktualizacji zawiera niedozwolony plik")
            path = Path(target).joinpath(*parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read(item))


def try_import(folder):
    """Czy nowa wersja w ogóle się wczytuje na tym komputerze (np. brak biblioteki, uszkodzony plik)."""
    result = subprocess.run([sys.executable, "-c", "import racecoach_agent.runtime, racecoach_agent.__main__"], cwd=folder,
                            env={**os.environ, "PYTHONPATH": str(folder), "PYTHONDONTWRITEBYTECODE": "1"},
                            capture_output=True, text=True, errors="replace", timeout=60,
                            creationflags=0x08000000 if os.name == "nt" else 0)
    if result.returncode:
        last = (result.stderr.strip().splitlines() or ["brak szczegółów"])[-1]
        raise RuntimeError("Nowa wersja nie uruchamia się na tym stanowisku: " + last[:300])


def swap(source, data_dir, folder=ROOT):
    """Zastępuje pliki agenta; przy błędzie w połowie wraca poprzednia wersja."""
    folder, backup = Path(folder), Path(data_dir) / "poprzednia-wersja"
    shutil.rmtree(backup, ignore_errors=True)
    old = agent_files(folder)
    for name, path in old:
        (backup / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup / name)
    new = agent_files(source)
    try:
        for name, path in new:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, folder / name)
        for name in {n for n, _ in old} - {n for n, _ in new}:
            (folder / name).unlink(missing_ok=True)
    except OSError as exc:
        for name, _ in old:
            shutil.copy2(backup / name, folder / name)
        raise RuntimeError(f"Nie udało się podmienić plików agenta ({exc.strerror}); została poprzednia wersja") from exc


def apply(content, sha256, build, data_dir, folder=ROOT):
    staged = Path(data_dir) / "aktualizacja"
    shutil.rmtree(staged, ignore_errors=True)
    try:
        unpack(content, sha256, staged)
        if build_id(staged) != build:
            raise RuntimeError("Paczka nie zawiera zapowiedzianej wersji")
        try_import(staged)
        swap(staged, data_dir, folder)
    finally:
        shutil.rmtree(staged, ignore_errors=True)
