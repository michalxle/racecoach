from pathlib import Path
import sys

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'agent'))
from racecoach_agent.runtime import Agent
from racecoach_agent.storage import AgentStore


def test_offline_upload_is_kept_and_retried_without_changing_chunk_id(tmp_path):
    class Launcher:
        def stop(self): pass
    class Hardware:
        def close(self): pass
    store = AgentStore(tmp_path / 'agent.sqlite3')
    agent = Agent('http://localhost', 'not-a-real-token', store, Launcher(), Hardware())
    agent.client.close()
    calls = []
    def handle(request):
        calls.append(request.content)
        return httpx.Response(503 if len(calls) == 1 else 200, json={'ok':True})
    agent.client = httpx.Client(base_url='http://localhost', transport=httpx.MockTransport(handle))
    store.queue('/api/agent/attempts/one/telemetry', {'chunk_id':'stable-id','samples':[1]})
    with pytest.raises(httpx.HTTPStatusError):
        agent.flush()
    assert store.pending() is not None
    agent.flush()
    assert store.pending() is None and calls[0] == calls[1]
    agent.close()
    store.close()


def test_flush_drops_backwards_samples_and_skips_rejected_chunk(tmp_path):
    class Launcher:
        def stop(self): pass
    class Hardware:
        def close(self): pass
    store = AgentStore(tmp_path / 'agent.sqlite3')
    agent = Agent('http://localhost', 'not-a-real-token', store, Launcher(), Hardware())
    agent.client.close()
    sent = []
    def handle(request):
        sent.append((request.url.path, __import__('json').loads(request.content)))
        return httpx.Response(422 if 'bad' in request.content.decode() else 200, json={'ok': True})
    agent.client = httpx.Client(base_url='http://localhost', transport=httpx.MockTransport(handle))
    samples = [{'seq': 1, 't': 164.1}, {'seq': 2, 't': 0.003}, {'seq': 3, 't': 164.14}]
    store.queue('/api/agent/attempts/one/telemetry', {'chunk_id': 'old', 'samples': samples})
    store.queue('/api/agent/attempts/one/telemetry', {'chunk_id': 'bad', 'samples': [{'seq': 4, 't': 165}]})
    store.queue('/api/agent/attempts/one/finish', {'status': 'completed'})
    agent.flush()
    assert [s['seq'] for s in sent[0][1]['samples']] == [1, 3]
    assert sent[-1][0].endswith('/finish') and store.pending() is None
    agent.close()
    store.close()


def test_conflicting_chunk_is_parked_and_does_not_block_the_queue(tmp_path):
    """B1: 409 dla porcji telemetrii (np. cofnięte okrążenie) nie może zatrzymać kolejnych wiadomości."""
    class Launcher:
        def stop(self): pass
    class Hardware:
        def close(self): pass
    store = AgentStore(tmp_path / 'agent.sqlite3')
    agent = Agent('http://localhost', 'not-a-real-token', store, Launcher(), Hardware())
    agent.client.close()
    sent = []
    def handle(request):
        sent.append(request.url.path)
        return httpx.Response(409 if request.url.path.endswith('/telemetry') else 200, json={'ok': True})
    agent.client = httpx.Client(base_url='http://localhost', transport=httpx.MockTransport(handle))
    store.queue('/api/agent/attempts/one/telemetry', {'chunk_id': 'conflict', 'samples': [{'seq': 1, 't': 1.0}]})
    store.queue('/api/agent/attempts/one/finish', {'status': 'completed'})
    agent.flush()
    assert sent == ['/api/agent/attempts/one/telemetry', '/api/agent/attempts/one/finish']
    assert store.pending() is None and store.parked_count() == 1
    agent.close()
    store.close()


def test_server_error_in_queue_does_not_stop_command_polling(tmp_path):
    """B1: błąd 500 przy wysyłce kolejki nie może zatrzymać odbioru poleceń w pętli agenta."""
    import threading
    import time as clock

    class Weather:
        def available(self): return False
    class Launcher:
        weather, weather_active, process = Weather(), False, None
        def __init__(self):
            self.game_dir = tmp_path / 'game'
            self.documents = tmp_path / 'docs'
        def catalog(self): return []
        def stop(self): pass
    class Hardware:
        def snapshot(self): return {'connected': False}
        def close(self): pass
    store = AgentStore(tmp_path / 'agent.sqlite3')
    agent = Agent('http://localhost', 'not-a-real-token', store, Launcher(), Hardware(), overlay_port=0, overlay_window=False)
    agent.client.close()
    polled = []
    def handle(request):
        path = request.url.path
        if path.endswith('/telemetry'):
            return httpx.Response(500, json={'detail': 'błąd centrali'})
        if path == '/api/agent/commands':
            polled.append(clock.time())
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={'server_time': clock.time()})
    agent.client = httpx.Client(base_url='http://localhost', transport=httpx.MockTransport(handle))
    store.queue('/api/agent/attempts/one/telemetry', {'chunk_id': 'x', 'samples': [{'seq': 1, 't': 1.0}]})
    thread = threading.Thread(target=agent.run, daemon=True)
    thread.start()
    clock.sleep(2.5)
    agent.shutdown.set()
    thread.join(timeout=10)
    assert polled, 'agent nie odpytał o polecenia po błędzie kolejki'
    assert store.pending()['route'].endswith('/telemetry')   # 500 = ponowienie później, bez utraty
    agent.close()
    store.close()
