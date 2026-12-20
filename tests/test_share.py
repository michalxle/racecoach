"""Wspólna baza: dwa programy na jednym połączeniu, blokady w czasie jazdy i przejęcie portu."""
import json
import socket
import time

import pytest

from ddcontrol.openffboard import share
from ddcontrol.openffboard.driver import OpenFFBoardLink
from ddcontrol.openffboard.simulator import SimulatedOpenFFBoard


def wait(cond, timeout=6.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class Port:
    """Port COM: drugi program go nie otworzy, dopóki pierwszy nie zamknie."""

    def __init__(self):
        self.sim, self.owner, self.unplugged = SimulatedOpenFFBoard(), None, False
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.number = s.getsockname()[1]

    def open(self):
        if self.unplugged:
            return None
        if self.owner is not None:
            raise PermissionError("Odmowa dostępu")
        self.sim.closed = False
        self.owner = Opened(self)
        return self.owner


class Opened:
    def __init__(self, port):
        self.port = port

    @property
    def in_waiting(self):
        return self.port.sim.in_waiting

    def read(self, n):
        return self.port.sim.read(n)

    def write(self, data):
        return self.port.sim.write(data)

    def close(self):
        if self.port.owner is self:
            self.port.owner = None


class Program:
    def __init__(self, port, name):
        self.port, self.settings, self.errors, self.shared = port, {}, [], {}
        self.link = OpenFFBoardLink(port_factory=lambda: share.open_base(port.open, name, self.link._fields, port.number))
        self.link.start()

    def drain(self):
        while not self.link.events.empty():
            e = self.link.events.get()
            if e.kind == "settings":
                self.settings = e.data
            elif e.kind == "error":
                self.errors.append(e.data)
            elif e.kind == "shared":
                self.shared = e.data
        return self

    def sees(self, key, value):
        return wait(lambda: self.drain().settings.get(key) == value)

    def ready(self):
        return wait(lambda: self.link.connected and self.link.latest_state is not None and self.drain().settings)


RIDE = {"set": ["axis.0.power", "fx.0.spring"], "max": {"axis.0.power": 8000}}


@pytest.fixture
def two():
    port = Port()
    first = Program(port, "RaceCoach")
    assert first.ready()
    second = Program(port, "DD Control")
    assert second.ready()
    yield port, first, second
    second.link.stop()
    first.link.stop()


def test_both_programs_work_and_see_each_other(two):
    port, first, second = two
    assert isinstance(port.owner, Opened) and wait(lambda: first.drain().shared.get("names") == ["DD Control"])
    assert second.drain().shared == {"names": ["RaceCoach"], "ride": None}
    for i, (a, b) in enumerate([(first, second), (second, first)] * 3):
        a.link.set_setting("axis.0.degrees", 500 + i)
        assert b.sees("axis.0.degrees", 500 + i)
    assert first.errors == second.errors == []


def test_replies_go_only_to_the_program_that_asked(two):
    _, first, second = two
    second.link.console("sys.0.hwtype?")
    assert wait(lambda: any(e.kind == "console" for e in list(second.link.events.queue)))
    console = next(e.data for e in list(second.link.events.queue) if e.kind == "console")
    assert [line for line in console[1] if "hwtype" in line] and len(console[1]) <= 3   # bez odczytów pierwszego programu
    second.link.console("sys.0.nieznana?")
    assert wait(lambda: sum(e.kind == "console" for e in list(second.link.events.queue)) == 2)


@pytest.mark.parametrize("rider_first", [True, False])
def test_ride_lets_others_tune_forces_only(two, rider_first):
    port, first, second = two
    rider, other = (first, second) if rider_first else (second, first)
    name = "RaceCoach" if rider_first else "DD Control"
    rider.link.set_ride(RIDE)
    assert wait(lambda: other.drain().shared.get("ride") == name) and rider.drain().shared.get("ride") is None
    other.link.set_setting("fx.0.spring", 10)
    assert rider.sees("fx.0.spring", 10)
    other.link.set_setting("axis.0.power", 30000)          # obcięte do limitu, także na ekranie tego programu
    assert rider.sees("axis.0.power", 8000) and other.sees("axis.0.power", 8000)
    port.sim.received.clear()
    other.link.set_setting("xdrive.0.ilimit", 20000)       # ustawienia silnika
    for action in ("save", "calibrate", "test", "reboot", "dfu", "zero", "defaults", "estopreset"):
        other.link.run_action(action)
    other.link.console("sys.0.reboot?;xdrive.0.cal?;main.0.estop=0;sys.0.save;axis.0.power=0x7fff;axis.0.power?")
    assert wait(lambda: len(other.drain().errors) >= 9)
    assert wait(lambda: "axis.0.power?" in port.sim.received)
    time.sleep(0.2)
    sent = {c for c in port.sim.received if "=" in c or c.split("?")[0] not in {*other.link._fields, *share.IDENTITY}}
    assert sent == set()
    assert other.sees("xdrive.0.ilimit", 10000) and other.link.connected
    rider.link.set_setting("axis.0.power", 20000)          # prowadzący jazdę nie jest ograniczany
    assert other.sees("axis.0.power", 20000)
    rider.link.set_ride(None)
    assert wait(lambda: other.drain().shared.get("ride") is None)
    other.link.set_setting("xdrive.0.ilimit", 9000)
    assert rider.sees("xdrive.0.ilimit", 9000)


def test_ride_ends_when_its_program_disappears(two):
    _, first, second = two
    second.link.set_ride(RIDE)
    assert wait(lambda: first.drain().shared.get("ride") == "DD Control")
    second.link.stop()
    assert wait(lambda: first.drain().shared == {"names": [], "ride": None})


def test_second_program_takes_over_and_keeps_its_ride(two):
    port, first, second = two
    second.link.set_ride(RIDE)
    assert wait(lambda: first.drain().shared.get("ride") == "DD Control")
    first.link.stop()
    assert wait(lambda: not second.link.connected) and second.ready()
    assert second.drain().errors == [] and port.owner is not None
    third = Program(port, "Trzeci")
    assert third.ready() and wait(lambda: third.drain().shared.get("ride") == "DD Control")
    third.link.stop()


def test_unplugged_base_returns_to_both(two):
    port, first, second = two
    port.unplugged = True
    port.sim.closed = True
    assert wait(lambda: not first.link.connected and not second.link.connected)
    port.unplugged = False
    assert first.ready() and second.ready()


def test_foreign_connections_are_rejected(two):
    port, first, second = two
    before = dict(port.sim.values)
    for text in (b"POST / HTTP/1.1\r\nHost: x\r\n\r\n" + json.dumps({"d": "axis.0.power=1"}).encode() + b"\n",
                 b'{"d": "axis.0.power=1"}\n', b"[1]\n", b'{"hello": "inny"}\n{"d": "axis.0.power=1"}\n'):
        with socket.create_connection(("127.0.0.1", port.number), timeout=3) as s:
            s.sendall(text)
            try:
                assert s.recv(100) == b""
            except ConnectionError:
                pass
    assert port.sim.values == before and first.link.connected and second.link.connected


def test_base_held_by_a_program_without_sharing():
    port = Port()
    port.open()
    with pytest.raises(PermissionError):
        share.open_base(port.open, "DD Control", (), port.number)


def test_taken_network_port_does_not_stop_the_base():
    port = Port()
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", port.number))
        busy.listen()
        only = Program(port, "DD Control")
        assert only.ready()
    second = Program(port, "RaceCoach")   # port sieciowy wolny – udostępnianie wraca samo
    assert second.ready()
    second.link.stop()
    only.link.stop()
