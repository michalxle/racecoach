import os
import time

import pytest
from fastapi.testclient import TestClient

from racecoach.app import create_app
from racecoach.security import password_hash


@pytest.fixture(autouse=True)
def no_real_game(monkeypatch):
    """Testy nie widzą gry działającej na tym komputerze: ani jej procesu, ani pamięci współdzielonej."""
    from racecoach_agent import csp_weather, events, launcher, live_car, runtime, shared_memory
    monkeypatch.setenv("RACECOACH_GAME_DIR", "brak-gry")      # centrala w testach nie szuka gry w Steam
    own = f"Test{os.getpid()}"
    monkeypatch.setattr(live_car.GameCompounds, "CHANNEL", live_car.GameCompounds.CHANNEL + own)
    monkeypatch.setattr(events, "CHANNEL", events.CHANNEL + own)
    monkeypatch.setattr(csp_weather, "CHANNEL", csp_weather.CHANNEL + own)
    monkeypatch.setattr(csp_weather, "PROBE_CHANNEL", csp_weather.PROBE_CHANNEL + own)

    def closed(self, name, structure):
        raise OSError("Test nie czyta prawdziwej gry")
    monkeypatch.setattr(shared_memory.NamedMapping, "__init__", closed)
    for module in (launcher, runtime):
        monkeypatch.setattr(module, "game_running", lambda: False)
    monkeypatch.setattr(runtime, "bring_to_front", lambda pid: True)


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path, bootstrap_admin=False)
    with app.state.db.transaction() as c:
        c.execute("INSERT INTO users VALUES (?,?,?,?,?,?)", ("teacher", "teacher@local", "Instruktor", "instructor", password_hash("test-password"), time.time()))
    with TestClient(app) as client:
        yield client


@pytest.fixture
def logged(client):
    assert client.post("/api/auth/login", json={"email": "teacher@local", "password": "test-password"}).status_code == 200
    return client
