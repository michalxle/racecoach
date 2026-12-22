"""Zdjęcia aut z gry na komputerze centrali: wykrywanie folderu, uprawnienia i ekran stanowiska."""
import json

import pytest
from test_extras import stations

from racecoach import game_files
from racecoach_agent.overlay.server import OverlayServer, central_path

JPG = b"\xff\xd8\xff\xe0" + b"x" * 200


def add_car(game, car, *skins, info=None):
    folder = game / "content" / "cars" / car
    (folder / "skins").mkdir(parents=True)
    for skin, picture in skins:
        (folder / "skins" / skin).mkdir()
        if picture is not None:
            (folder / "skins" / skin / "preview.jpg").write_bytes(picture)
    if info is not None:
        (folder / "ui").mkdir()
        (folder / "ui" / "ui_car.json").write_bytes(info)


@pytest.fixture
def game(tmp_path):
    folder = tmp_path / "assettocorsa"
    add_car(folder, "abarth500", ("b_red", b"zle"), ("A_white", JPG),
            info="\ufeff{\"name\": \"Abarth 500\",\"brand\": \"Abarth\",\"class\": \"street\",\"description\": \"dwie\nlinie\"}".encode())
    add_car(folder, "mod.v1-2", ("00", None), ("01", JPG), info=b"{zepsuty")
    add_car(folder, "bez_zdjec", ("00", None))
    add_car(folder, "za_duze", ("00", b"x" * (game_files.MAX_PREVIEW + 1)))
    return folder


def test_folder_is_chosen_in_the_panel(logged, game, tmp_path):
    assert logged.get("/api/game").json()["found"] is False and logged.get("/api/cars/previews").json() == {}
    wrong = logged.put("/api/game", json={"dir": str(tmp_path)})
    assert wrong.status_code == 422 and "nie ma Assetto Corsa" in wrong.json()["detail"]
    set_ = logged.put("/api/game", json={"dir": f'"{game}"'}).json()                  # ścieżka wklejona z cudzysłowem
    assert (set_["found"], set_["source"], set_["cars"]) == (True, "settings", 2)
    assert logged.get("/api/cars/previews").json() == {
        "abarth500": {"name": "Abarth 500", "brand": "Abarth", "class": "street"},
        "mod.v1-2": {"name": "mod.v1-2", "brand": "", "class": ""}}
    assert logged.put("/api/game", json={"dir": ""}).json()["found"] is False          # znów szuka sam


def test_picture_of_the_default_skin(logged, game):
    logged.put("/api/game", json={"dir": str(game)})
    picture = logged.get("/api/cars/abarth500/preview")
    assert picture.content == JPG and picture.headers["content-type"] == "image/jpeg" and "max-age" in picture.headers["cache-control"]
    for car in ("bez_zdjec", "za_duze", "nie_ma", "..", "%2e%2e%2fabarth500", "a%5Cb"):
        assert logged.get(f"/api/cars/{car}/preview").status_code == 404, car


def test_new_car_appears_and_missing_folder_is_not_an_error(logged, game):
    logged.put("/api/game", json={"dir": str(game)})
    files = logged.app.state.game_files
    assert len(files.cars()) == 2
    add_car(game, "nowe", ("00", JPG))
    files.cache.update(checked=0.0, stamp=None)
    assert "nowe" in files.cars()
    game.rename(game.with_name("przeniesiona"))
    files.cache["checked"] = 0.0
    assert files.cars() == {} and logged.get("/api/game").json()["found"] is False


def test_only_signed_in_people_and_stations(logged, game):
    logged.put("/api/game", json={"dir": str(game)})
    (source, auth), = stations(logged)
    path = central_path("GET", "/api/cars/mod.v1-2/preview")
    assert path == "/api/agent/station/cars/mod.v1-2/preview"
    assert logged.get(path, headers=auth).content == JPG
    data = logged.get("/api/agent/station/data", headers=auth).json()
    assert data["carPreviews"]["abarth500"]["name"] == "Abarth 500" and str(game) not in json.dumps(data)
    logged.post("/api/auth/logout")
    for url in ("/api/cars/abarth500/preview", "/api/cars/previews", "/api/game", path):
        assert logged.get(url).status_code == 401, url
    assert logged.put("/api/game", json={"dir": ""}).status_code == 401
    assert central_path("GET", "/api/cars/../preview") is None and central_path("POST", "/api/cars/abarth500/preview") is None


def test_station_browser_remembers_pictures():
    import httpx
    server = OverlayServer(dict, dict, lambda: None, port=0, proxy=lambda *a: (200, JPG, "image/jpeg"))
    server.start()
    try:
        port = server.httpd.server_address[1]
        got = httpx.get(f"http://127.0.0.1:{port}/api/cars/abarth500/preview", headers={"Host": f"127.0.0.1:{port}"})
        assert got.status_code == 200 and got.content == JPG and got.headers["cache-control"] == "private, max-age=86400"
        assert not server.assets
    finally:
        server.httpd.shutdown()


def test_steam_library_on_another_disk(tmp_path, monkeypatch, game):
    steam, library = tmp_path / "Steam", tmp_path / "Dysk D"
    (steam / "steamapps").mkdir(parents=True)
    escaped = str(library).replace("\\", "\\\\")
    (steam / "steamapps" / "libraryfolders.vdf").write_text(f'"libraryfolders" {{ "1" {{ "path"\t\t"{escaped}" }} }}', encoding="utf-8")
    (library / "steamapps" / "common").mkdir(parents=True)
    game.rename(library / "steamapps" / "common" / "assettocorsa")
    monkeypatch.setattr(game_files, "steam_roots", lambda: [str(steam)])
    assert game_files.detect() == str(library / "steamapps" / "common" / "assettocorsa")
