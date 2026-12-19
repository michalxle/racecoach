"""Agent: sygnał startu, kontakty z kanału CSP, komunikaty głosowe, aplikacja Lua i flaga znacznika wzorca."""
import os
import pytest
import json
import struct
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from racecoach_agent.coach.laps import LapEvent as AgentLap
from racecoach_agent.coach.session import LiveSession
from racecoach_agent.events import FORMAT, SIZE, SLOTS, EventsChannel
from racecoach_agent.overlay import files as overlay_files
from racecoach_agent.runtime import Agent
from racecoach_agent.storage import AgentStore
from racecoach_agent.voice import Speaker, lap_phrase, short_tip


def events_buffer(counter, rows):
    kind, x, z, speed, progress, lap, other = ([0] * SLOTS for _ in range(7))
    for index, row in rows.items():
        kind[index], x[index], z[index], speed[index], progress[index], lap[index], other[index] = row
    buffer = bytearray(SIZE)
    struct.pack_into(FORMAT, buffer, 0, 1, counter, *kind, *x, *z, *speed, *progress, *lap, *other)
    return buffer


def test_events_channel_reports_only_new_contacts():
    channel = EventsChannel(events_buffer(0, {}))
    assert channel.read() == []
    channel.buffer = events_buffer(2, {0: (1, 10, 20, 120, .25, 0, 3), 1: (2, 11, 21, 80, .3, 0, 0)})
    contacts = channel.read()
    assert [(c["kind"], c["lap_no"], c["x"]) for c in contacts] == [("contact_car", 1, 10.0), ("contact_wall", 1, 11.0)]
    assert channel.read() == []


def test_race_lap_counts_only_after_signal():
    session = LiveSession("attempt", race_laps=1, grid_start=True)
    session._on_lap(AgentLap(1, 90000, True, 0, ""), None, started=time.time())
    assert session.finished is False and session.take_events()[0]["race_lap"] is False
    session.arm_race(time.time() - 0.5)
    assert session.overlay_state()["race"]["waiting"] is False
    session._on_lap(AgentLap(2, 90000, True, 0, ""), None, started=time.time())
    assert session.finished is True and session.take_events()[0]["race_lap"] is True


def test_voice_phrase_is_short_friendly_instruction():
    # Teksty w dokładnie takim formacie, jaki tworzy trener (coach._explain).
    real = {
        "Zakręt 3, strata 0,25 s – hamujesz ok. 12 m za wcześnie. Przesuń punkt hamowania bliżej zakrętu.": "W trzecim zakręcie spróbuj zahamować odrobinę później, tam jest jeszcze czas.",
        "Zakręt 2, strata 0,4 s – za późne hamowanie – w apeksie o 7 km/h wolniej. Zacznij hamować wcześniej.": "W drugim zakręcie spróbuj zacząć hamować odrobinę wcześniej, wniesiesz więcej prędkości.",
        "Zakręt 5, strata 0,3 s – w apeksie o 5 km/h wolniej niż na najlepszym okrążeniu. Puść hamulec wcześniej.": "W piątym zakręcie spróbuj puścić hamulec trochę wcześniej, przejedziesz go szybciej.",
        "Zakręt 1, strata 0,2 s – pełny gaz ok. 15 m później. Otwieraj gaz wcześniej na wyjściu.": "Na wyjściu z pierwszego zakrętu spróbuj wcześniej wejść na gaz.",
        "Zakręt 4, strata 0,2 s – na wyjściu brak pełnego gazu. Wyprostuj kierownicę i dodaj gazu.": "Na wyjściu z czwartego zakrętu wyprostuj koła i spokojnie daj pełny gaz.",
        "Zakręt 6, strata 0,2 s – tracisz na całej długości zakrętu – sprawdź tor jazdy i płynność.": "Szósty zakręt spróbuj przejechać trochę płynniej.",
    }
    for text, phrase in real.items():
        assert short_tip({"corner": int(text.split()[1][:-1]), "text": text}) == phrase
    # Drugi wariant w kolejnym okrążeniu – trener nie powtarza w kółko tego samego zdania.
    first = next(iter(real))
    assert short_tip({"corner": 3, "text": first}, 1) != short_tip({"corner": 3, "text": first}, 0)
    assert short_tip({"corner": 21, "text": first}) == "W zakręcie numer 21 spróbuj zahamować odrobinę później, tam jest jeszcze czas."
    assert lap_phrase({"lap_no": 2, "lines": [{"corner": 1, "text": first}], "valid": True}) == \
        "W pierwszym zakręcie spróbuj zahamować odrobinę później, tam jest jeszcze czas."
    assert lap_phrase({"lap_no": 2, "summary": "Lepiej niż wzorzec ćwiczenia o 0,312 s! …", "delta_ms": -312,
                       "vs": "wzorzec ćwiczenia", "lines": [], "valid": True}) == "Świetne okrążenie, szybciej od wzorca o trzy dziesiąte sekundy!"
    assert lap_phrase({"lap_no": 2, "summary": "Lepiej niż rekord osobisty o 0,04 s!", "delta_ms": -40,
                       "vs": "rekord osobisty", "valid": True}) == "Brawo, nowy rekord osobisty! Szybciej o kilka setnych sekundy."
    assert lap_phrase({"insufficient": True}) is None
    spoken = []
    speaker = Speaker(runner=spoken.append)
    speaker.say("wyłączony")
    speaker.enabled = True
    speaker.say("Start za 5 sekund")
    deadline = time.time() + 2
    while not spoken and time.time() < deadline:
        time.sleep(.01)
    assert spoken == ["Start za 5 sekund"]


def test_polish_numbers_in_voice_messages():
    from racecoach_agent.voice import countdown_phrase, seconds
    assert [seconds(ms) for ms in (40, 150, 312, 940, 1000, 1440, 2000, 5000, 22000)] == [
        "kilka setnych sekundy", "dwie dziesiąte sekundy", "trzy dziesiąte sekundy", "dziewięć dziesiątych sekundy",
        "sekundę", "1,4 sekundy", "2 sekundy", "5 sekund", "22 sekundy"]
    assert [countdown_phrase(n) for n in (1, 3, 5, 22)] == [
        "Start za 1 sekundę. Powodzenia!", "Start za 3 sekundy. Powodzenia!", "Start za 5 sekund. Powodzenia!",
        "Start za 22 sekundy. Powodzenia!"]


def test_outlap_and_invalid_lap_messages():
    from racecoach_agent.coach.laps import LapEvent
    from racecoach_agent.coach.session import LiveSession
    session = LiveSession("a")
    session._on_lap(LapEvent(1, 95000, False, 0, "boks", True), None)
    assert session.tips["outlap"] and session.tips["lines"] == []
    assert "wyjazdowe" in session.tips["summary"] and "poza tor" not in session.tips["summary"]
    assert lap_phrase(session.tips) is None                       # z boksu: bez komentarza
    invalid = {"lap_no": 3, "summary": "+0,2 s do: wzorzec ćwiczenia. Okrążenie nieważne (wyjazd poza tor).",
               "valid": False, "reason": "poza torem", "lines": [{"corner": 2, "text": "hamujesz 10 m za wcześnie"}]}
    assert "nie liczy" in lap_phrase(invalid) or "nieważne" in lap_phrase(invalid)
    first = {"lap_no": 1, "summary": "Pierwsze pełne okrążenie zapisane – od następnego pojawią się wskazówki.",
             "lines": [], "valid": True}
    assert lap_phrase(first).startswith("Pierwsze okrążenie zapisane")


def test_stale_and_replaced_voice_messages_are_skipped():
    import threading
    spoken, gate = [], threading.Event()
    def runner(text):
        gate.wait(2)
        spoken.append(text)
    speaker = Speaker(runner=runner)
    speaker.enabled = True
    speaker.say("trwa")                                  # zajmuje głos
    time.sleep(.05)
    speaker.say("stara wskazówka", ttl=10, key="tip")
    speaker.say("nowa wskazówka", ttl=10, key="tip")     # zastępuje starą
    speaker.say("przeterminowana", ttl=.01)
    time.sleep(.05)
    gate.set()
    deadline = time.time() + 2
    while len(spoken) < 2 and time.time() < deadline:
        time.sleep(.01)
    time.sleep(.1)
    assert spoken == ["trwa", "nowa wskazówka"]


def test_instructor_message_is_introduced():
    from racecoach_agent.voice import message_phrase
    assert message_phrase("  Zjedź   do boksu ") == "Instruktor mówi: Zjedź do boksu"


def test_without_polish_windows_voice_messages_are_skipped(monkeypatch):
    import racecoach_agent.voice as voice
    calls = []
    monkeypatch.setattr(voice, "os", __import__("types").SimpleNamespace(name="nt"))
    monkeypatch.setattr(voice.Speaker, "_speak_sapi", staticmethod(lambda text: calls.append(text) or 3))
    speaker = voice.Speaker(None, "system", runner=lambda text: None)
    speaker._speak("Pierwsza")
    speaker._speak("Druga")
    assert calls == ["Pierwsza"] and speaker.no_polish_voice


@pytest.mark.skipif(os.name != "nt", reason="syntezator Windows")
def test_windows_polish_voice_speaks_to_wave_file(tmp_path):
    import racecoach_agent.voice as voice
    target = tmp_path / "fraza.wav"
    code = voice.Speaker._speak_sapi("W trzecim zakręcie możesz hamować trochę później.", output=target)
    if code == 3:
        pytest.skip("brak polskiego głosu Windows na tym komputerze")
    assert code == 0 and target.stat().st_size > 20000


def test_neural_voice_uses_cache_and_falls_back_to_windows(tmp_path, monkeypatch):
    import racecoach_agent.voice as voice
    played, sapi = [], []
    monkeypatch.setattr(voice, "os", __import__("types").SimpleNamespace(name="nt"))
    monkeypatch.setattr(voice.Speaker, "_play_mp3", staticmethod(played.append))
    monkeypatch.setattr(voice.Speaker, "_speak_sapi", staticmethod(sapi.append))
    speaker = voice.Speaker(tmp_path, "zofia", runner=lambda text: None)
    cached = tmp_path / "voice-cache" / voice.cache_name("zofia", "Zakręt 3: hamuj później.")
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"mp3")
    speaker._speak("Zakręt 3: hamuj później.")
    assert played == [cached] and sapi == []
    # Brak pakietu edge-tts albo sieci: fraza czytana syntezatorem Windows, głos neuronowy wstrzymany.
    monkeypatch.setitem(sys.modules, "edge_tts", None)
    speaker._speak("Nowa fraza")
    assert sapi == ["Nowa fraza"] and speaker._neural_paused()


def test_lua_ghost_app_is_installed(tmp_path):
    overlay_files.install_apps(tmp_path)
    folder = tmp_path / "apps/lua/RaceCoachGhost"
    assert (folder / "manifest.ini").exists() and "carmodel.create" in (folder / "RaceCoachGhost.lua").read_text(encoding="utf-8")


def test_agent_arms_race_with_server_clock_and_queues_incidents(tmp_path):
    class Launcher:
        def stop(self): pass
    class Hardware:
        def close(self): pass
    store = AgentStore(tmp_path / "agent.sqlite3")
    agent = Agent("http://localhost", "not-a-real-token", store, Launcher(), Hardware())
    agent.coach = LiveSession("attempt", race_laps=2, grid_start=True)
    agent.active = {"attempt_id": "attempt", "config": {}, "scenario": {"ghost": False}}
    agent.clock_offset = 100.0  # zegar centrali o 100 s do przodu
    go_at = time.time() + 100 + 5
    agent.execute({"id": "c1", "kind": "race_start", "expires": time.time() + 30, "payload": {"attempt_id": "attempt", "go_at": go_at, "countdown": 5}})
    assert abs(agent.coach.race_go - (go_at - 100)) < .01
    assert 4 <= agent.overlay_state()["race"]["go_in"] <= 5 and agent.overlay_state()["ghost"] is False
    agent.latest = {"t": 12.345}
    agent.queue_incidents(agent.coach, [{"kind": "offtrack", "lap_no": 1, "progress": .2, "x": 1, "z": 2, "speed": 90, "other": ""}])
    row = store.pending()
    while row and not row["route"].endswith("/incidents"):
        store.delivered(row["id"])
        row = store.pending()
    assert json.loads(row["body"])["incidents"][0]["t"] == 12.35
    agent.client.close()
    agent.client = httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    agent.close()
    store.close()
