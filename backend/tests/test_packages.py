"""Pakiety stanowisk: sprawdzanie, instalacja z cofaniem, magazyn centrali, gotowość, restart i serwer grupowy."""
import hashlib
import io
import json
import time
import zipfile
from pathlib import Path

import httpx
import pytest
from test_extras import CATALOG, scenario, stations
from test_live_car import close_agent, make_agent, pending_routes

from racecoach import packages as central
from racecoach.group_server import ReachTest
from racecoach.readiness import readiness, trainee_notes
from racecoach_agent import packages as agent_packages
from racecoach_agent import voice
from racecoach_agent.packages import FileTransaction, InstallError

MANIFEST = "[VERSION]\nSHADERS_PATCH={}\nSHADERS_PATCH_BUILD={}\n"
SERVER_OFF = {"configured": False, "installed": False, "kind": ""}
SERVER_ON = {"configured": True, "installed": True, "kind": "assettoserver"}
GOOD = {"python": "3.12", "steam": True, "game": True, "apps": {"state": "ok"}, "overlay": {"state": "ok", "version": "6"}, "ducking": {"state": "ok"},
        "csp": {"state": "ok", "version": "0.2.11", "wanted": "0.2.11", "weather": True, "rain": True, "loaded": True},
        "voice": {"state": "ok", "pack": "abc"}, "base": {"state": "ok", "driver": "2be5f1a"}, "checked": 1}


def csp_zip(version="0.2.11", build="3465", rain=False, extra=()):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("dwrite.dll", b"MZ" + version.encode())
        z.writestr("extension/config/data_manifest.ini", MANIFEST.format(version, build))
        z.writestr("extension/config/weather_fx.ini", "[BASIC]\n")
        z.writestr("extension/lua/nowy.lua", "x")
        if rain:
            z.writestr("extension/config/rain_fx.ini", "[BASIC]\n")
        for name in extra:
            z.writestr(name, "x")
    return buffer.getvalue()


@pytest.fixture
def game(tmp_path):
    folder = tmp_path / "gra"
    (folder / "extension/config").mkdir(parents=True)
    (folder / "acs.exe").write_bytes(b"MZ")
    return folder


# ---------------------------------------------------------------- stanowisko: Custom Shaders Patch
def test_csp_install_keeps_user_files_and_reports_version(tmp_path, game):
    assert agent_packages.csp_report(game)["state"] == "missing"
    (game / "dwrite.dll").write_bytes(b"MZstary")
    (game / "extension/config/data_manifest.ini").write_text(MANIFEST.format("0.1.79", "2144"))
    (game / "extension/weather/moj_sol").mkdir(parents=True)
    (game / "extension/weather/moj_sol/x.lua").write_text("moje")
    assert agent_packages.csp_report(game)["state"] == "outdated"
    archive = tmp_path / "csp.zip"
    archive.write_bytes(csp_zip())
    info = agent_packages.install_csp(archive, game)
    assert info["version"] == "0.2.11" and agent_packages.csp_report(game)["state"] == "ok"
    assert (game / "extension/weather/moj_sol/x.lua").read_text() == "moje" and not (game / "racecoach-instalacja").exists()
    (game / "extension/config/data_manifest.ini").write_text(MANIFEST.format("0.3.0", "4000"))
    assert agent_packages.csp_report(game)["state"] == "ok"           # nowsza działająca wersja zostaje
    (game / "dwrite.dll").write_bytes(b"")
    assert agent_packages.csp_report(game)["state"] == "error"
    (game / "dwrite.dll").write_bytes(b"MZ")
    assert agent_packages.csp_report(game, {"build": "4000", "loaded": False})["state"] == "error"    # gra jej nie wczytała


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_failed_csp_install_restores_everything(tmp_path, game, monkeypatch):
    (game / "dwrite.dll").write_bytes(b"MZstary")
    (game / "extension/config/data_manifest.ini").write_text(MANIFEST.format("0.1.79", "2144"))
    before, archive = snapshot(game), tmp_path / "csp.zip"
    for content, message in ((b"to nie zip", "Nie udało"), (csp_zip(extra=["content/cars/x.txt"]), "niedozwolony"), (csp_zip(extra=["../zly.txt"]), "niedozwolony")):
        archive.write_bytes(content)
        with pytest.raises(InstallError, match=message):
            agent_packages.install_csp(archive, game)
        assert snapshot(game) == before
    archive.write_bytes(csp_zip())
    with pytest.raises(InstallError, match="Zamknij Assetto"):
        agent_packages.install_csp(archive, game, game_running=lambda: True)
    original, calls = agent_packages.shutil.copyfileobj, []

    def full_disk(source, target, *rest):
        calls.append(1)
        if len(calls) == 3:
            raise OSError(28, "No space left on device")
        return original(source, target, *rest)
    monkeypatch.setattr(agent_packages.shutil, "copyfileobj", full_disk)
    with pytest.raises(InstallError, match="No space"):
        agent_packages.install_csp(archive, game)
    assert snapshot(game) == before


def test_install_interrupted_by_power_loss_is_undone_on_next_start(game):
    (game / "dwrite.dll").write_bytes(b"MZstary")
    before = snapshot(game)
    transaction = FileTransaction(game, game / "racecoach-instalacja")
    transaction.begin(["dwrite.dll", "extension/lua/nowy.lua"])
    (game / "dwrite.dll").write_bytes(b"polowa")
    (game / "extension/lua").mkdir()
    (game / "extension/lua/nowy.lua").write_text("x")
    assert agent_packages.recover_game(game) and snapshot(game) == before and not (game / "extension/lua").exists()
    assert not agent_packages.recover_game(game)


# ---------------------------------------------------------------- stanowisko: biblioteki i sterownik bazy
def wheel(name, body):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(f"{name}/__init__.py", body)
        z.writestr(f"{name}-1.0.dist-info/METADATA", f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n")
        z.writestr(f"{name}-1.0.dist-info/WHEEL", "Wheel-Version: 1.0\nGenerator: t\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        z.writestr(f"{name}-1.0.dist-info/RECORD", "")
    return buffer.getvalue()


def test_libraries_switch_only_after_they_load(tmp_path, monkeypatch):
    monkeypatch.setitem(agent_packages.IMPORTS, "voice", "rcprobna")
    libs, source = tmp_path / "libs", tmp_path / "pobrane"
    source.mkdir()

    def entry(body):
        data = wheel("rcprobna", body)
        (source / "rcprobna-1.0-py3-none-any.whl").write_bytes(data)
        return [{"file": "rcprobna-1.0-py3-none-any.whl", "sha256": hashlib.sha256(data).hexdigest(), "group": "voice"}]
    first = agent_packages.install_libraries(entry("x = 1\n"), source, libs)
    assert agent_packages.active_libs(libs).name == first
    with pytest.raises(InstallError, match="nie wczytuje"):
        agent_packages.install_libraries(entry("import nie_ma_takiej\n"), source, libs)
    assert agent_packages.active_libs(libs).name == first and not list(libs.glob("*.new"))
    again = agent_packages.install_libraries(entry("x = 1\n"), source, libs)      # naprawa tej samej wersji nie rusza używanej
    assert again != first and (libs / first).is_dir() and agent_packages.active_libs(libs).name == again
    agent_packages.clean_libraries(libs)
    assert [p.name for p in libs.iterdir() if p.is_dir()] == [again]


def test_ddcontrol_version_is_switched_only_when_the_driver_loads(tmp_path):
    def package(core):
        path = tmp_path / "dd.zip"
        path.write_bytes(central.deterministic_zip({"ddcontrol/core.py": core, "ddcontrol/__init__.py": b"", "ddcontrol/gamepads.py": b"", "ddcontrol/openffboard/__init__.py": b"",
                                                    "ddcontrol/openffboard/driver.py": core, "ddcontrol/ffbeast/__init__.py": b"", "ddcontrol/ffbeast/driver.py": b""}))
        return path
    folder = tmp_path / "ddcontrol"
    agent_packages.install_ddcontrol(package(b"x = 1\n"), "a" * 40, "wersja A", folder)
    with pytest.raises(InstallError, match="nie uruchamia się"):
        agent_packages.install_ddcontrol(package(b"import nie_ma\n"), "b" * 40, "wersja B", folder)
    path, version = agent_packages.ddcontrol_path(folder)
    assert path.name == "a" * 12 and version == "wersja A"


def test_catalog_has_pinned_sources_for_every_supported_python():
    catalog = agent_packages.CATALOG
    for python in ("3.11", "3.12", "3.13", "3.14"):
        names = {f["name"].lower() for f in agent_packages.libraries(python=python)}
        assert {"pyside6", "edge-tts", "pycaw", "hidapi", "pyserial", "aiohttp"} <= names
    assert all(f["url"].startswith("https://files.pythonhosted.org/") and len(f["sha256"]) == 64 and f["size"] > 0 for f in catalog["libraries"])
    assert catalog["csp"]["url"].startswith("https://acstuff.club/patch/") and catalog["assettoserver"]["url"].startswith("https://github.com/compujuckel/AssettoServer/releases/")


# ---------------------------------------------------------------- stanowisko: polecenie instalacji
def test_agent_installs_what_it_can_reports_failures_and_restarts(tmp_path, game, monkeypatch):
    agent, store = make_agent(tmp_path)
    agent.data_dir, agent.launcher.game_dir, agent.active, agent.coach, agent.game = tmp_path / "dane", game, None, None, "idle"
    files = {hashlib.sha256(d).hexdigest(): d for d in (csp_zip(), b"uszkodzone")}
    good, bad = list(files)

    def central_side(request):
        sha = request.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, content=files[sha][:-1] if sha == bad else files[sha])
    agent.client.close()
    agent.client = httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(central_side))
    monkeypatch.setattr(agent_packages, "library_report", lambda group: {"state": "ok", "version": "1"})
    seen = []
    monkeypatch.setattr(agent_packages, "install_libraries", lambda files_, folder: seen.append([f["file"] for f in files_]))
    entry = lambda sha, name: {"file": name, "sha256": sha, "size": len(files[sha])}
    items = [{"id": "csp", "name": "CSP", "files": [entry(good, "csp.zip")]}, {"id": "voice-pack", "name": "Frazy", "files": [entry(bad, "v.zip")]},
             {"id": "libraries", "name": "Biblioteki", "files": [{**entry(good, "a.whl"), "group": "voice"}]}, {"id": "nowosc", "name": "Nieznany"}]
    order = {"id": "i1", "kind": "install_packages", "expires": time.time() + 60, "payload": {"items": items}}
    monkeypatch.setattr("racecoach_agent.runtime.game_running", lambda: True)
    agent.execute(order)
    assert pending_routes(store)[-1][1]["status"] == "failed" and not (game / "dwrite.dll").exists() and not agent.restart      # gra działa: nic nie ruszamy
    monkeypatch.setattr("racecoach_agent.runtime.game_running", lambda: False)
    agent.execute({**order, "id": "i2"})
    body = pending_routes(store)[-1][1]
    assert body["status"] == "failed" and body["result"]["restarting"] and agent.restart and seen == [["a.whl"]]
    assert [(r["id"], r["ok"]) for r in body["result"]["results"]] == [("csp", True), ("voice-pack", False), ("libraries", True), ("nowosc", False)]
    assert "uszkodzony" in body["result"]["error"] and agent.packages["csp"]["state"] == "ok" and agent.install is None
    close_agent(agent, store)


def test_restart_and_connection_test_commands(tmp_path):
    agent, store = make_agent(tmp_path)
    send = lambda kind, **payload: agent.execute({"id": kind + str(time.time()), "kind": kind, "expires": time.time() + 60, "payload": payload})
    send("restart_agent")
    assert not agent.restart                              # trwa jazda
    with pytest.MonkeyPatch.context() as m:
        m.setattr(agent, "active", None)
        m.setattr(agent, "game", "idle")
        send("restart_agent")
        assert agent.restart
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed = s.getsockname()[1]
    tcp, udp = closed, closed
    reach = ReachTest([tcp], [udp])
    assert agent.check_server({"host": "127.0.0.1", "tcp": [tcp], "udp": [udp]})["blocked"] == []
    reach.close()
    assert agent.check_server({"host": "127.0.0.1", "tcp": [tcp], "udp": [udp]})["blocked"] == [f"TCP {tcp}", f"UDP {udp}"]
    close_agent(agent, store)


def test_recorded_phrases_work_without_internet_and_library(tmp_path, monkeypatch):
    archive = tmp_path / "v.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(voice.cache_name(voice.DEFAULT_VOICE, voice.PIT_SHORT_PHRASE), b"mp3")
    assert agent_packages.install_voice_pack(archive, tmp_path, "s" * 64) == 1 and agent_packages.voice_pack_state(tmp_path)["sha256"] == "s" * 64
    speaker = voice.Speaker(tmp_path, runner=lambda text: None)
    played = []
    monkeypatch.setattr(voice.os, "name", "nt")
    speaker._play_mp3 = lambda path: played.append(Path(path).name)
    speaker.no_polish_voice, speaker.neural_failed_at = True, time.monotonic()
    speaker._speak(voice.PIT_SHORT_PHRASE)
    long = voice.PIT_SHORT_PHRASE + " Założymy opony S."
    speaker.say(long, always=True, fallback=voice.PIT_SHORT_PHRASE)
    speaker._speak(long)
    assert played == [voice.cache_name(voice.DEFAULT_VOICE, voice.PIT_SHORT_PHRASE)] * 2
    assert len(voice.pack_phrases()) > 250 and voice.PIT_SERVICED_PHRASE in voice.pack_phrases()


# ---------------------------------------------------------------- gotowość
def test_readiness_in_plain_words():
    state = {"capabilities": ["packages", "agent.update"], "packages": GOOD}
    full = readiness(state, True, "current", SERVER_ON, {"host": "x", "blocked": []}, "abc")
    assert full["individual"]["state"] == full["group"]["state"] == "ready" and full["missing"] == [] and trainee_notes(state) == []
    assert readiness(state, True, "current", SERVER_OFF)["group"]["state"] == "not_ready"
    assert readiness(state, False, "current", SERVER_ON)["individual"] == {"state": "not_ready", "text": "Stanowisko jest offline"}
    blocked = readiness(state, True, "current", SERVER_ON, {"host": "x", "blocked": ["UDP 9600"]})
    assert blocked["individual"]["state"] == "ready" and "UDP 9600" in next(i for i in blocked["items"] if i["id"] == "connection")["reason"]
    poor = {**GOOD, "csp": {"state": "missing", "wanted": "0.2.11"}, "voice": {"state": "missing"}, "base": {"state": "ok"}}
    result = readiness({**state, "packages": poor}, True, "different", SERVER_ON)
    assert result["individual"]["state"] == "limited" and result["missing"] == ["agent", "csp", "ddcontrol", "libraries", "voice-pack"]
    for row in result["items"]:
        assert row["state"] == "ok" or row["state"] == "unknown" or (row["reason"] and row["affects"])
    bare = readiness({**state, "packages": {**GOOD, "base": {"state": "missing"}}}, True, "current", SERVER_ON, voice_pack="abc")
    assert bare["missing"] == ["ddcontrol", "libraries"]              # sterownik bazy razem z bibliotekami, jednym kliknięciem
    notes = trainee_notes({**state, "packages": poor})
    assert any("ducha" in n for n in notes) and not any("Shaders" in n or "RainFX" in n or "PySide" in n for n in notes)
    assert readiness({**state, "packages": {**GOOD, "steam": False}}, True, "current", SERVER_ON)["individual"]["state"] == "not_ready"
    publicly = readiness({**state, "packages": {**GOOD, "csp": {**GOOD["csp"], "rain": False}}}, True, "current", SERVER_ON)
    assert publicly["individual"] == {"state": "ready", "text": "Gotowe (bez: Deszcz)"} and "csp" not in publicly["missing"]


# ---------------------------------------------------------------- centrala: magazyn i zlecenia
def beat(client, auth, **extra):
    body = {"version": "1", "game": "idle", "catalog": CATALOG, "capabilities": ["packages", "agent.update"], "packages": GOOD, **extra}
    assert client.post("/api/agent/heartbeat", headers=auth, json=body).status_code == 200


def settle(client, station_id, seconds=10):
    """Praca centrali idzie w tle; czekamy na jej koniec."""
    end = time.time() + seconds
    while time.time() < end and (client.app.state.installer.jobs.get(station_id) or {}).get("state") == "preparing":
        time.sleep(.02)


def commands(client, auth):
    return client.get("/api/agent/commands", headers=auth).json()


def fake_source(client, files):
    """Zamiast internetu: adres → treść."""
    def handler(request):
        for part, content in files.items():
            if part in str(request.url):
                return httpx.Response(200, **({"json": content} if not isinstance(content, bytes) else {"content": content}))
        return httpx.Response(404)
    store = client.app.state.package_store
    store.client = lambda: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return store


def test_store_accepts_only_files_with_the_pinned_checksum(tmp_path):
    content, served = b"paczka", []
    store = central.PackageStore(tmp_path, lambda: httpx.Client(transport=httpx.MockTransport(lambda r: served.append(1) or httpx.Response(200, content=served and content))))
    entry = {"file": "x.zip", "url": "https://zrodlo.test/x", "sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}
    store.ensure(entry, "test")
    store.ensure(entry, "test")
    assert len(served) == 1 and store.path(entry["sha256"]).read_bytes() == content          # drugi raz z magazynu, bez internetu
    for wrong, message in (({"sha256": "0" * 64}, "Suma kontrolna"), ({"sha256": "1" * 64, "size": 3}, "inny rozmiar")):
        with pytest.raises(central.PackageError, match=message):
            store.ensure({**entry, **wrong}, "test")
    assert not list((tmp_path / "packages").glob("*.part")) and store.path("../index.json") is None and store.path("0" * 64) is None


def test_prepare_station_installs_exactly_what_is_missing(logged, monkeypatch):
    (source, auth), = stations(logged)
    data = csp_zip()
    monkeypatch.setitem(central.CATALOG, "csp", {**central.CATALOG["csp"], "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
    fake_source(logged, {"acstuff.club": data})
    prepare = lambda **k: logged.post("/api/packages/install", json={"station_ids": [source["id"]], **k})
    beat(logged, auth, packages=None)
    assert prepare().status_code == 409                                                       # jeszcze sprawdza pakiety
    store = logged.app.state.package_store
    pack = store.keep(b"frazy", "voice-pack", "voice-pack.zip", key=store.voice_key(), count=1)
    ready = {**GOOD, "voice": {"state": "ok", "pack": pack["sha256"]}}
    build = logged.app.state.agent_build
    beat(logged, auth, build=build, packages=ready)
    assert "niczego nie brakuje" in prepare().json()["detail"]
    beat(logged, auth, build=build, packages={**ready, "csp": {"state": "missing", "wanted": "0.2.11"}, "apps": {"state": "outdated"}})
    shown = lambda: next(s for s in logged.get("/api/stations").json() if s["id"] == source["id"])
    assert shown()["readiness"]["missing"] == ["apps", "csp"]
    beat(logged, auth, build=build, game="live", packages={**ready, "apps": {"state": "missing"}})
    assert prepare().status_code == 409                                                       # trwa jazda
    beat(logged, auth, build=build, packages={**ready, "csp": {"state": "missing", "wanted": "0.2.11"}, "apps": {"state": "outdated"}})
    assert prepare().status_code == 202
    settle(logged, source["id"])
    order = next(c for c in commands(logged, auth) if c["kind"] == "install_packages")
    assert [i["id"] for i in order["payload"]["items"]] == ["csp", "apps"] and prepare().status_code == 409
    sent = order["payload"]["items"][0]["files"][0]
    assert logged.get("/api/agent/packages/" + sent["sha256"], headers=auth).content == data
    assert logged.get("/api/agent/packages/" + sent["sha256"]).status_code == 401 and logged.get("/api/agent/packages/" + "0" * 64, headers=auth).status_code == 404
    busy = logged.post("/api/runs", json={"exercise_id": scenario(logged), "mode": "individual", "participants": [{"trainee_id": "anna", "station_id": source["id"]}]})
    assert busy.status_code == 409 and "instalacja" in busy.json()["detail"]
    answer = lambda status, result: logged.post(f"/api/agent/commands/{order['id']}/result", headers=auth, json={"status": status, "result": result})
    answer("running", {})
    beat(logged, auth, build=build, install={"name": "Custom Shaders Patch", "step": "Instalacja", "percent": 40})
    assert shown()["install"]["state"] == "running" and shown()["install"]["percent"] == 40
    answer("failed", {"error": "Aplikacje: brak praw", "results": [{"id": "csp", "name": "CSP", "ok": True, "error": ""}], "restarting": False})
    beat(logged, auth, build=build, packages=ready)
    assert shown()["install"]["state"] == "failed" and "brak praw" in shown()["install"]["error"] and shown()["readiness"]["individual"]["state"] == "ready"


def test_one_unavailable_package_does_not_stop_the_rest_and_updates_go_first(logged):
    created = stations(logged, 2)
    fake_source(logged, {})                                                                   # centrala bez internetu
    for _, auth in created:
        beat(logged, auth, build="stara", packages={**GOOD, "csp": {"state": "missing"}, "apps": {"state": "missing"}})
    sent = logged.post("/api/packages/install", json={"station_ids": [s["id"] for s, _ in created], "items": ["agent", "csp", "apps"]})
    assert sent.status_code == 202 and sent.json()["stations"] == 2
    for source, auth in created:
        settle(logged, source["id"])
        assert [c["kind"] for c in commands(logged, auth)] == ["update_agent", "install_packages"]
        assert [i["id"] for i in commands(logged, auth)[1]["payload"]["items"]] == ["apps"]
        assert "internetem" in logged.app.state.installer.jobs[source["id"]]["error"] or "HTTP 404" in logged.app.state.installer.jobs[source["id"]]["error"]


def test_recording_phrases_does_not_hold_up_the_drive(logged, monkeypatch):
    import threading
    (source, auth), = stations(logged)
    store, go = logged.app.state.package_store, threading.Event()

    def record(progress):
        go.wait(10)
        return store.keep(b"frazy", "voice-pack", "voice-pack.zip", key=store.voice_key(), count=1)
    monkeypatch.setattr(store, "ensure_voice_pack", record)
    beat(logged, auth, build=logged.app.state.agent_build, packages={**GOOD, "apps": {"state": "missing"}, "voice": {"state": "ok", "pack": ""}})
    assert logged.post("/api/packages/install", json={"station_ids": [source["id"]]}).status_code == 202
    end = time.time() + 5
    while not commands(logged, auth) and time.time() < end:
        time.sleep(.02)
    assert [i["id"] for i in commands(logged, auth)[0]["payload"]["items"]] == ["apps"]       # bez czekania na nagrania
    go.set()
    settle(logged, source["id"])
    assert [[i["id"] for i in c["payload"]["items"]] for c in commands(logged, auth)] == [["apps"], ["voice-pack"]]


def test_restart_needs_an_idle_station(logged):
    (source, auth), = stations(logged)
    url = f"/api/stations/{source['id']}/restart"
    beat(logged, auth, game="live")
    assert logged.post(url).status_code == 409
    beat(logged, auth)
    assert logged.post(url).status_code == 202 and logged.post(url).status_code == 409
    assert commands(logged, auth)[0]["kind"] == "restart_agent"


def test_own_csp_file_is_checked_and_can_be_chosen(logged):
    (source, auth), = stations(logged)
    upload = lambda data, name="csp-preview.zip": logged.post("/api/packages/csp", params={"name": name}, content=data, headers={"Content-Type": "application/octet-stream"})
    for wrong in (b"nie zip", csp_zip(extra=["readme.txt"])):
        assert upload(wrong).status_code == 422
    added = upload(csp_zip("0.3.0-preview211", "3999", rain=True)).json()
    assert added["rain"] and added["version"] == "0.3.0-preview211"
    listed = logged.get("/api/packages").json()["csp"]
    assert [(c["custom"], c["rain"]) for c in listed] == [(False, False), (True, True)]
    beat(logged, auth)
    assert logged.post("/api/packages/install", json={"station_ids": [source["id"]], "items": ["csp"], "csp": added["sha256"]}).status_code == 202
    settle(logged, source["id"])
    assert commands(logged, auth)[0]["payload"]["items"][0]["files"][0]["sha256"] == added["sha256"]
    assert logged.delete("/api/packages/csp/" + added["sha256"]).status_code == 200 and logged.delete("/api/packages/csp/" + "0" * 64).status_code == 409
    assert not list(logged.app.state.package_store.folder.glob("*.part"))
    logged.post("/api/auth/logout")
    assert upload(csp_zip()).status_code == 401 and logged.get("/api/packages").status_code == 401


def test_ddcontrol_versions_come_from_github_and_every_file_is_verified(tmp_path):
    files = {"ddcontrol/core.py": b"x = 1\n", "ddcontrol/__init__.py": b"", "README.md": b"opis"}
    git = lambda data: hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    sha, other = "a" * 40, "b" * 40
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        for name, data in files.items():
            z.writestr(f"wheel-control-{sha}/{name}", data)
    tree = {"tree": [{"path": n, "type": "blob", "sha": git(d)} for n, d in files.items()]}
    commit = lambda s, text: {"sha": s, "commit": {"message": text + "\n\nopis", "committer": {"date": "2026-12-17T18:49:56Z"}}}
    answers = {"/branches": [{"name": "proba", "commit": {"sha": other}}, {"name": "main", "commit": {"sha": sha}}], "/commits": [commit(sha, "Najnowsza zmiana"), commit(other, "Inna")],
               "/git/trees/": tree, "codeload.github.com": archive.getvalue()}

    def handler(request):
        for part, content in answers.items():
            if part in str(request.url):
                return httpx.Response(200, **({"content": content} if isinstance(content, bytes) else {"json": content}))
        return httpx.Response(200, json={"default_branch": "main"})
    store = central.PackageStore(tmp_path, lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    versions, error = store.ddcontrol_versions()
    assert error == "" and versions[0] == {"commit": sha, "label": "najnowsza · main", "date": "2026-12-17T18:49:56Z", "newest": True} and len(versions) == 2
    entry = store.ddcontrol_entry()
    assert entry["commit"] == sha and zipfile.ZipFile(store.path(entry["sha256"])).namelist() == ["ddcontrol/__init__.py", "ddcontrol/core.py"]
    tree["tree"][0]["sha"] = "0" * 40
    with pytest.raises(central.PackageError, match="nie zgadza się"):
        store.ddcontrol_entry(other)
    with pytest.raises(central.PackageError, match="nie ma na liście"):
        store.ddcontrol_entry("c" * 40)

    def offline(request):
        raise httpx.ConnectError("brak sieci")
    store.client, store.versions = (lambda: httpx.Client(transport=httpx.MockTransport(offline))), None
    versions, error = store.ddcontrol_versions()
    assert [v["commit"] for v in versions] == [sha] and "GitHubem" in error and store.ddcontrol_entry(sha)["sha256"] == entry["sha256"]


# ---------------------------------------------------------------- serwer grupowy
def test_group_server_is_enabled_from_the_panel(logged, monkeypatch):
    for name in ("DIR", "EXECUTABLE", "HOST", "KIND"):
        monkeypatch.delenv("RACECOACH_SERVER_" + name, raising=False)
    group, manager = logged.app.state.group_server, logged.app.state.server_manager
    assert logged.put("/api/server", json={"enabled": True}).status_code == 409 and not manager.configured
    group.exe.parent.mkdir(parents=True)
    group.exe.write_bytes(b"MZ")
    shown = logged.put("/api/server", json={"enabled": True, "host": "192.168.1.5"}).json()
    assert shown["configured"] and shown["kind"] == "assettoserver" and shown["host"] == "192.168.1.5" and manager.live_weather
    assert logged.put("/api/server", json={"enabled": False}).json()["configured"] is False
    monkeypatch.setenv("RACECOACH_SERVER_DIR", "C:/inny")
    monkeypatch.setenv("RACECOACH_SERVER_EXECUTABLE", "C:/inny/acServer.exe")
    monkeypatch.setenv("RACECOACH_SERVER_HOST", "10.0.0.1")
    assert logged.get("/api/packages").json()["server"]["kind"] == "kunos"
    assert logged.put("/api/server", json={"enabled": True, "host": "x y"}).status_code == 422


def test_failed_server_install_keeps_the_previous_one(logged, monkeypatch):
    group, data = logged.app.state.group_server, io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("AssettoServer.exe", "nowy")
    archive = logged.app.state.package_store.folder
    archive.mkdir(parents=True, exist_ok=True)
    (archive / "as.zip").write_bytes(data.getvalue())
    group.exe.parent.mkdir(parents=True)
    group.exe.write_text("dziala")

    def broken(folder):
        raise central.PackageError("AssettoServer nie uruchamia się")
    monkeypatch.setattr(group, "trial", broken)
    with pytest.raises(central.PackageError):
        group.unpack(archive / "as.zip")
    assert group.exe.read_text() == "dziala" and not (group.folder / "nowy").exists()
    monkeypatch.setattr(group, "trial", lambda folder: (folder / "cfg").mkdir())
    group.unpack(archive / "as.zip")
    assert group.exe.read_text() == "nowy" and (group.exe.parent / "cfg/server_cfg.ini").is_file()


def test_connection_to_the_group_server_is_checked_before_a_session(logged, monkeypatch):
    (source, auth), = stations(logged)
    import racecoach.group_server as module
    monkeypatch.setattr(module, "PORT", module.free_port())
    monkeypatch.setattr(module, "HTTP_PORT", module.free_port())
    state = logged.app.state
    state.group_server.exe.parent.mkdir(parents=True)
    state.group_server.exe.write_bytes(b"MZ")
    logged.put("/api/server", json={"enabled": True, "host": "127.0.0.1"})
    beat(logged, auth)
    state.check_connections()
    order = next(c for c in commands(logged, auth) if c["kind"] == "check_server")
    result = {"host": "127.0.0.1", "blocked": ["UDP 1"]}
    assert logged.post(f"/api/agent/commands/{order['id']}/result", headers=auth, json={"status": "succeeded", "result": result}).status_code == 200
    state.check_connections()
    row = next(s for s in logged.get("/api/stations").json() if s["id"] == source["id"])["readiness"]
    assert row["group"]["state"] == "not_ready" and "UDP 1" in next(i for i in row["items"] if i["id"] == "connection")["reason"]
    assert json.dumps(row)       # całość trafia do panelu


# ---------------------------------------------------------------- deszcz, tory i auta
def test_rain_version_is_never_replaced_by_the_public_one(tmp_path, game):
    archive = tmp_path / "csp.zip"
    archive.write_bytes(csp_zip("0.2.4-preview1", "3100", rain=True))
    agent_packages.install_csp(archive, game)
    assert agent_packages.csp_report(game)["state"] == "ok"               # starszy numer, ale ma deszcz: START-Stanowisko.bat go nie rusza
    archive.write_bytes(csp_zip())                                        # instruktor sam wybiera wersję publiczną
    before = snapshot(game)
    agent_packages.install_csp(archive, game)
    assert not agent_packages.csp_report(game)["rain"]                    # bez śladu modułu, którego już nie ma
    archive.write_bytes(csp_zip("0.2.4-preview1", "3100", rain=True))
    agent_packages.install_csp(archive, game)
    assert snapshot(game) == before


def test_rain_is_installed_on_every_station_from_one_file(logged):
    dry = {**GOOD, "csp": {**GOOD["csp"], "rain": False}}
    places = stations(logged, 2)
    for _, auth in places:
        beat(logged, auth, packages=dry)
    rain = lambda: [next(i for i in s["readiness"]["items"] if i["id"] == "rain") for s in logged.get("/api/stations").json() if not s["simulated"]]
    assert all(i["state"] == "missing" and not i["install"] and "Patreona" in i["note"] for i in rain())
    ids = [s["id"] for s, _ in places]
    assert all("rain" not in s["readiness"]["missing"] for s in logged.get("/api/stations").json() if not s["simulated"])
    added = logged.post("/api/packages/csp", params={"name": "p.zip"}, content=csp_zip("0.2.4-preview1", "3100", rain=True)).json()
    assert all(i["install"] == "rain" for i in rain())
    sent = logged.post("/api/packages/install", json={"station_ids": ids})
    assert sent.status_code == 202, sent.text
    for source, auth in places:
        settle(logged, source["id"])
        (order,) = [c for c in commands(logged, auth) if c["kind"] == "install_packages"]
        assert [(i["id"], i["files"][0]["sha256"]) for i in order["payload"]["items"]] == [("csp", added["sha256"])]
    logged.delete("/api/packages/csp/" + added["sha256"])
    assert logged.app.state.package_store.csp_default()["rain"] is False


TRACK = {"content/tracks/moj_tor/moj_tor.kn5": "m", "content/tracks/moj_tor/data/surfaces.ini": "d",
         "content/tracks/moj_tor/ui/ui_track.json": '{"name": "Mój Tor",\n "zly": \x01}', "content/fonts/moja.txt": "f", "README.txt": "czytaj"}
CAR = {"moje_auto/moje_auto.kn5": "m", "moje_auto/data.acd": "d", "moje_auto/ui/ui_car.json": '{"name": "Moje Auto"}'}


def mod_zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buffer.getvalue()


def test_tracks_and_cars_are_recognised_in_usual_archives(tmp_path):
    store = central.PackageStore(tmp_path)
    store.folder.mkdir()

    def add(files):
        path = store.folder / "upload.part"
        path.write_bytes(files if isinstance(files, bytes) else mod_zip(files))
        return store.add_mod(path, "x.zip")
    track = add({"Paczka v2/" + k: v for k, v in TRACK.items()})
    assert track["items"] == [{"kind": "track", "id": "moj_tor", "name": "Mój Tor"}]
    with zipfile.ZipFile(store.path(track["sha256"])) as z:
        assert sorted(z.namelist()) == sorted(n for n in TRACK if n.startswith("content/"))
    car = add(CAR)
    assert car["items"] == [{"kind": "car", "id": "moje_auto", "name": "Moje Auto"}] and len(store.mods()) == 2
    newer = add({**CAR, "moje_auto/data.acd": "nowsze"})
    assert [m["sha256"] for m in store.mods()] == [track["sha256"], newer["sha256"]] and store.path(car["sha256"]) is None
    for wrong, message in ((b"Rar!", "rozpakuj"), ({"czytaj.txt": "x"}, "kompletnego"), ({k[10:]: v for k, v in CAR.items()}, "cały folder"),
                           ({"content/cars/ks_bmw/skins/a/x.dds": "x"}, "kompletnego"), ({**CAR, "moje_auto/setup.exe": "x"}, "program"),
                           ({**CAR, "../x.txt": "x"}, "niedozwolonej")):
        with pytest.raises(central.PackageError, match=message):
            add(wrong)
    assert len(store.mods()) == 2 and not list(store.folder.glob("*.mod"))


def test_mod_is_added_updated_and_never_overwrites_foreign_content(tmp_path, game, monkeypatch):
    data = tmp_path / "dane"
    data.mkdir()
    items, archive = [{"kind": "track", "id": "moj_tor", "name": "Mój Tor"}], tmp_path / "m.zip"
    files = {k: v for k, v in TRACK.items() if k.startswith("content/")}
    (game / "content/fonts").mkdir(parents=True)
    (game / "content/fonts/moja.txt").write_text("z gry")
    archive.write_bytes(mod_zip({**files, "content/tracks/moj_tor/stary.ini": "x"}))
    assert agent_packages.install_mod(archive, game, data, items, "a" * 64) == ["track:moj_tor"]
    assert (game / "content/fonts/moja.txt").read_text() == "z gry" and agent_packages.mods_state(data) == {"track:moj_tor": "a" * 64}
    archive.write_bytes(mod_zip(files))
    agent_packages.install_mod(archive, game, data, items, "b" * 64)
    assert not (game / "content/tracks/moj_tor/stary.ini").exists() and agent_packages.mods_state(data)["track:moj_tor"] == "b" * 64
    before = snapshot(game)
    archive.write_bytes(mod_zip({**files, "extension/config/general.ini": "x"}))
    with pytest.raises(InstallError, match="niedozwolony"):
        agent_packages.install_mod(archive, game, data, items, "c" * 64)
    assert snapshot(game) == before and agent_packages.mods_state(data)["track:moj_tor"] == "b" * 64
    foreign = game / "content/cars/moje_auto/data.acd"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("wgrane ręcznie")
    archive.write_bytes(mod_zip({"content/cars/" + k: v for k, v in CAR.items()}))
    with pytest.raises(InstallError, match="nie pochodzi z RaceCoach"):
        agent_packages.install_mod(archive, game, data, [{"kind": "car", "id": "moje_auto", "name": "x"}], "d" * 64)
    assert foreign.read_text() == "wgrane ręcznie"


def test_panel_installs_a_track_where_it_is_missing(logged):
    (first, one), (second, two) = stations(logged, 2)
    added = logged.post("/api/packages/mods", params={"name": "tor.zip"}, content=mod_zip(TRACK))
    assert added.status_code == 201, added.text
    sha, able = added.json()["sha256"], ["packages", "packages.mods", "agent.update"]
    beat(logged, one, capabilities=able)
    beat(logged, two, capabilities=able, catalog=[*CATALOG, "track:moj_tor:"])
    states = {s["id"]: [m["state"] for m in s["mods"]] for s in logged.get("/api/stations").json()}
    assert states[first["id"]] == ["missing"] and states[second["id"]] == ["ok"]
    sent = logged.post("/api/packages/install", json={"station_ids": [first["id"], second["id"]], "mods": [sha]})
    assert sent.status_code == 202 and sent.json()["items"] == {first["id"]: ["Mój Tor"]}
    settle(logged, first["id"])
    (order,) = commands(logged, one)
    assert order["payload"]["items"][0]["id"] == "mod" and order["payload"]["items"][0]["files"][0]["sha256"] == sha and commands(logged, two) == []
    assert logged.get("/api/agent/packages/" + sha, headers=one).status_code == 200
    beat(logged, two, capabilities=able, catalog=[*CATALOG, "track:moj_tor:"], packages={**GOOD, "mods": {"track:moj_tor": "0" * 64}})
    assert next(s for s in logged.get("/api/stations").json() if s["id"] == second["id"])["mods"][0]["state"] == "outdated"
    beat(logged, two)
    refused = logged.post("/api/packages/install", json={"station_ids": [second["id"]], "mods": [sha]})
    assert refused.status_code == 409 and "zaktualizuj program" in refused.json()["detail"]
    assert logged.post("/api/packages/mods", params={"name": "x.rar"}, content=b"Rar!").status_code == 422
    assert logged.delete("/api/packages/mods/" + sha).status_code == 200 and logged.get("/api/packages").json()["mods"] == []
    logged.post("/api/auth/logout")
    assert logged.post("/api/packages/mods", content=mod_zip(TRACK)).status_code == 401
