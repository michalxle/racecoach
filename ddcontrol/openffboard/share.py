"""Jedno połączenie z bazą dla kilku programów na tym samym komputerze (DD Control i RaceCoach).

Windows otwiera port COM tylko jednemu programowi. Program, który zrobi to pierwszy, zostaje
gospodarzem: nasłuchuje na 127.0.0.1 i przekazuje bazie komendy pozostałych. Gdy gospodarz się
zamknie, port przejmuje następny program przy ponownym łączeniu (ok. 1 s).

Dla sterownika oba przypadki wyglądają jak port szeregowy (`in_waiting`, `read`, `write`, `close`).

Protokół: wiersze JSON. Pierwszy to przywitanie, potem
- do gospodarza: ``{"d": "komendy"}``, ``{"ride": {...}}`` albo ``{"ride": null}``,
- od gospodarza: ``{"d": "odpowiedzi"}``, ``{"status": {"names": [...], "ride": "RaceCoach" | null}}``.

Jazda (`set_ride`): zgłasza ją RaceCoach. Do jej końca pozostałe programy mogą tylko odczytywać bazę
i zmieniać komendy z listy ``set``, nie wyżej niż ``max``. Pilnuje tego gospodarz; zablokowana
komenda wraca z wartością BLOCKED i nie trafia do bazy.
"""
from __future__ import annotations

import json
import logging
import re
import socket
import sys
import threading
import time

from . import protocol as p

log = logging.getLogger(__name__)

PORT = 31397
HELLO = "ddcontrol-baza-1"   # strona WWW otwarta w przeglądarce nie wyśle takiego pierwszego wiersza
BLOCKED = "BLOCKED"
PENDING_S = 2.0              # firmware nie odpowiada na nieznane komendy – potem zapominamy, kto pytał
JOIN_S = 0.8                 # poprzedni gospodarz mógł się właśnie zamknąć
LIVE = ("axis.0.curpos", "axis.0.curtorque")   # odczyty na żywo: jedna odpowiedź bazy dla wszystkich
# Odczyty dozwolone w czasie jazdy oprócz pól opisanych w `readable`. Reszta „odczytów” to akcje (np. sys.0.reboot?).
IDENTITY = LIVE + ("sys.0.swver", "sys.0.hwtype", "sys.0.main", "sys.0.lsactive", "sys.0.temp", "xdrive.0.fwrev", "xdrive.0.iq")


def open_base(open_port, name: str, readable=(), port: int = PORT):
    """Otwiera bazę bezpośrednio, a gdy jest zajęta – przez program, który już ją trzyma."""
    end = time.monotonic() + JOIN_S
    while True:
        try:
            dev = open_port()
        except OSError as exc:
            busy = exc
        else:
            return None if dev is None else Host(dev, name, readable, port)
        try:
            return Guest(name, port)
        except OSError as exc:
            log.debug("Baza zajęta, a nikt jej nie udostępnia: %s", exc)
        if time.monotonic() >= end:
            raise busy
        time.sleep(0.1)


class _Buffer:
    """Odpowiedzi czekające na sterownik. Po awarii połączenia odczyt zgłasza OSError."""

    def __init__(self) -> None:
        self._data = bytearray()
        self._data_lock = threading.Lock()
        self.failed = ""
        self.names: list[str] = []       # pozostałe programy korzystające z bazy
        self.ride: str | None = None     # program, który zgłosił jazdę (None = brak albo zgłosił ją ten program)

    def _put(self, data: bytes) -> None:
        with self._data_lock:
            self._data += data

    @property
    def in_waiting(self) -> int:
        if self.failed:
            raise OSError(self.failed)
        return len(self._data)

    def read(self, size: int = 1) -> bytes:
        with self._data_lock:
            chunk = bytes(self._data[:size])
            del self._data[:size]
        return chunk

    def reset_input_buffer(self) -> None:
        with self._data_lock:
            self._data.clear()


class _Client:
    """Jeden program widziany przez gospodarza."""

    def __init__(self, name: str, send) -> None:
        self.name, self.send = name, send


class Host(_Buffer):
    via = ""

    def __init__(self, dev, name: str, readable=(), port: int = PORT) -> None:
        super().__init__()
        self._dev, self._port = dev, port
        self._readable = {*IDENTITY, *readable}
        self._me = _Client(name, lambda message: self._put(message["d"].encode()) if "d" in message else None)
        self._clients = [self._me]
        self._sockets: set[socket.socket] = set()
        self._waiting: dict[str, list[tuple[float, _Client | None]]] = {}
        self._policy: tuple[_Client, dict] | None = None
        self._lock = threading.RLock()
        self._closed = threading.Event()
        self._server: socket.socket | None = None
        self._threads = [threading.Thread(target=f, name=n, daemon=True)
                         for f, n in ((self._pump, "baza-odczyt"), (self._serve, "baza-wspolna"))]
        for thread in self._threads:
            thread.start()

    # --- strona sterownika -------------------------------------------------------------

    def write(self, data: bytes) -> int:
        if self.failed:
            raise OSError(self.failed)
        self._commands(self._me, data.decode())
        return len(data)

    def set_ride(self, policy: dict | None) -> None:
        self._set_ride(self._me, policy)

    def close(self) -> None:
        self._closed.set()
        with self._lock:
            sockets = [*self._sockets, *([self._server] if self._server else [])]
        for s in sockets:
            _close(s)
        for thread in self._threads:
            if thread is not threading.current_thread():
                thread.join(timeout=1)
        self._dev.close()

    # --- komendy -----------------------------------------------------------------------

    def _commands(self, client: _Client, text: str) -> None:
        commands = [c.strip() for c in re.split(r"[;\r\n]", text) if c.strip()]
        out, blocked = [], []
        with self._lock:
            now = time.monotonic()
            for command in commands:
                allowed, key = self._allow(client, command), re.split(r"[?=!]", command, maxsplit=1)[0]
                if allowed is None:
                    blocked.append(f"[{command}|{BLOCKED}]\n")
                    if "=" in command:   # program pokazuje już swoją wartość – niech wróci do prawdziwej
                        self._expect(f"{key}?", client, now)
                        out.append(f"{key}?")
                    continue
                queue = self._waiting.get(allowed, [])
                asked = key in LIVE and "=" not in allowed and any(now - t < 0.1 for t, _ in queue)
                self._expect(allowed, client, now)
                if not asked:
                    out.append(allowed)
                if "=" in allowed and len(self._clients) > 1:   # pozostałe programy zobaczą zmianę
                    self._expect(f"{key}?", None, now)
                    out.append(f"{key}?")
            try:
                for chunk in p.batches(out):
                    self._dev.write(chunk)
            except OSError as exc:
                self._fail(exc)
                if client is self._me:
                    raise
        if blocked:
            client.send({"d": "".join(blocked)})

    def _allow(self, client: _Client, command: str) -> str | None:
        """Komenda do wysłania (moc obcięta do limitu jazdy) albo None, gdy jazda ją blokuje."""
        if self._policy is None or self._policy[0] is client:
            return command
        key, op, value = re.match(r"([^?=!]*)([?=!]?)(.*)", command, re.S).groups()
        if op == "!":
            return command
        if op != "=":
            return command if key in self._readable else None
        policy = self._policy[1]
        if key not in policy.get("set", ()):
            return None
        try:
            number, limit = int(value), policy.get("max", {}).get(key)
        except ValueError:
            return None
        return command if limit is None or number <= limit else f"{key}={int(limit)}"

    def _expect(self, command: str, client: _Client | None, now: float) -> None:
        queue = self._waiting.setdefault(command, [])
        queue[:] = [w for w in queue if now - w[0] < PENDING_S]
        queue.append((now, client))

    def _route(self, reply: p.Reply) -> list[_Client]:
        """Odpowiedź dostaje ten, kto pytał; niezamówiona albo po zmianie ustawienia – wszyscy."""
        key = reply.key
        with self._lock:
            queue = self._waiting.get(reply.command, [])
            queue[:] = [w for w in queue if time.monotonic() - w[0] < PENDING_S]
            if not queue:
                return list(self._clients)
            if key in LIVE:
                found = [c for _, c in queue]
                queue.clear()
            else:
                found = [queue.pop(0)[1]]
            return list(self._clients) if None in found else list(dict.fromkeys(found))

    def _pump(self) -> None:
        parser = p.ReplyParser()
        while not self._closed.is_set():
            try:
                waiting = self._dev.in_waiting
                data = self._dev.read(waiting) if waiting else b""
            except (OSError, TypeError) as exc:   # TypeError: pyserial po zamknięciu portu w trakcie odczytu
                self._fail(exc)
                return
            if not data:
                time.sleep(0.001)
                continue
            out: dict[_Client, str] = {}
            for reply in parser.feed(data):
                for client in self._route(reply):
                    out[client] = out.get(client, "") + f"[{reply.command}|{reply.value}]\n"
            for client, text in out.items():
                client.send({"d": text})

    def _fail(self, exc) -> None:
        """Baza odłączona albo zrestartowana: wszyscy łączą się od nowa."""
        if self._closed.is_set():
            return
        self.failed = str(exc) or "port zamknięty"
        with self._lock:
            sockets = list(self._sockets)
        for s in sockets:
            _close(s)

    # --- pozostałe programy ------------------------------------------------------------

    def _set_ride(self, client: _Client, policy: dict | None) -> None:
        with self._lock:
            if policy is not None:
                self._policy = (client, policy)
            elif self._policy and self._policy[0] is client:
                self._policy = None
            else:
                return
        self._status()

    def _status(self) -> None:
        with self._lock:
            clients, rider = list(self._clients), self._policy[0] if self._policy else None
            self.names = [c.name for c in clients if c is not self._me]
            self.ride = rider.name if rider not in (None, self._me) else None
        for c in clients:
            if c is not self._me:
                c.send({"status": {"names": [o.name for o in clients if o is not c],
                                   "ride": rider.name if rider not in (None, c) else None}})

    def _serve(self) -> None:
        while not self._closed.is_set():
            try:
                server = _listen(self._port)
            except OSError as exc:   # port jeszcze zajęty po poprzednim gospodarzu; baza działa i bez udostępniania
                log.info("Baza nie jest udostępniana innym programom: %s", exc)
                self._closed.wait(1)
                continue
            with self._lock:
                self._server = server
            if self._closed.is_set():
                _close(server)
            while not self._closed.is_set():
                try:
                    connection, _ = server.accept()
                except OSError:
                    break
                threading.Thread(target=self._client, args=(connection,), name="baza-program", daemon=True).start()
            _close(server)

    def _client(self, connection: socket.socket) -> None:
        sending = threading.Lock()

        def send(message: dict) -> None:
            try:
                with sending:
                    connection.sendall(json.dumps(message).encode() + b"\n")
            except OSError:   # program zamknięty albo zawieszony; nie może wstrzymać pozostałych
                _close(connection)

        client = None
        try:
            connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            connection.settimeout(2)
            lines = _lines(connection, lambda: client is not None)
            hello = next(lines, None)
            if not isinstance(hello, dict) or hello.get("hello") != HELLO:
                return
            connection.settimeout(0.5)
            client = _Client(str(hello.get("name") or "inny program")[:40], send)
            with self._lock:
                if self._closed.is_set() or self.failed:
                    return
                self._clients.append(client)
                self._sockets.add(connection)
            send({"hello": HELLO})
            self._status()
            for message in lines:
                if isinstance(message.get("d"), str):
                    self._commands(client, message["d"])
                if "ride" in message:
                    self._set_ride(client, message["ride"] if isinstance(message["ride"], dict) else None)
        except (OSError, ValueError) as exc:
            log.debug("Program rozłączony od bazy: %s", exc)
        finally:
            _close(connection)
            if client is not None:
                with self._lock:
                    self._sockets.discard(connection)
                    if client in self._clients:
                        self._clients.remove(client)
                    if self._policy and self._policy[0] is client:
                        self._policy = None   # program prowadzący jazdę zniknął – nikt inny by jej nie zakończył
                self._status()


class Guest(_Buffer):
    """Baza otwarta przez inny program."""

    def __init__(self, name: str, port: int = PORT) -> None:
        super().__init__()
        self._socket = socket.create_connection(("127.0.0.1", port), timeout=1)
        self._socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._sending = threading.Lock()
        try:
            self._send({"hello": HELLO, "name": name})
            self._lines = _lines(self._socket, lambda: True)
            end = time.monotonic() + 1
            while not (message := next(self._lines, {})).get("hello") == HELLO:
                if not message or time.monotonic() > end:
                    raise OSError("port zajęty przez inny program")
            message = next(self._lines, {})
            self._status(message)
            if not message:
                raise OSError("rozłączono")
        except (OSError, ValueError, AttributeError) as exc:
            _close(self._socket)
            raise OSError(str(exc)) from exc
        self._thread = threading.Thread(target=self._receive, name="baza-odbior", daemon=True)
        self._thread.start()

    @property
    def via(self) -> str:
        return self.names[0] if self.names else "inny program"

    def write(self, data: bytes) -> int:
        self._send({"d": data.decode()})
        return len(data)

    def set_ride(self, policy: dict | None) -> None:
        self._send({"ride": policy})

    def close(self) -> None:
        _close(self._socket)

    def _send(self, message: dict) -> None:
        if self.failed:
            raise OSError(self.failed)
        with self._sending:
            self._socket.sendall(json.dumps(message).encode() + b"\n")

    def _status(self, message: dict) -> None:
        if isinstance(message.get("status"), dict):
            self.names = [str(n) for n in message["status"].get("names", [])]
            self.ride = message["status"].get("ride")

    def _receive(self) -> None:
        try:
            for message in self._lines:
                if isinstance(message.get("d"), str):
                    self._put(message["d"].encode())
                self._status(message)
        except (OSError, ValueError, AttributeError):
            pass
        self.failed = "program trzymający bazę rozłączył się"


def _listen(port: int) -> socket.socket:
    server = socket.socket()
    try:
        if sys.platform != "win32":   # na Windows ta opcja pozwala zająć port używany przez kogoś innego
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", port))
        server.listen()
    except OSError:
        server.close()
        raise
    return server


def _lines(connection: socket.socket, patient):
    """Kolejne wiersze JSON. Cisza jest błędem tylko przed przywitaniem (`patient()` == False)."""
    buffer = b""
    while True:
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError("zły wiersz")
            yield message
        if len(buffer) > 65536:
            raise ValueError("za długi wiersz")
        try:
            data = connection.recv(65536)
        except socket.timeout:
            if not patient():
                raise
            continue
        if not data:
            return
        buffer += data


def _close(s: socket.socket) -> None:
    try:
        s.shutdown(socket.SHUT_RDWR)   # budzi wątek czekający w recv
    except OSError:
        pass
    s.close()
