"""Połączenie stanowiska z centralą: adres i token wpisane na stronie http://127.0.0.1:31399/stanowisko.

Token jest zapisywany w folderze danych agenta (``%LOCALAPPDATA%\\RaceCoachAgent\\connection.json``),
zaszyfrowany Windows DPAPI dla bieżącego użytkownika – kopia pliku na innym koncie lub komputerze nie
ujawnia tokenu. Agent nigdy nie wypisuje tokenu do logów, a plik nie leży w folderze repozytorium.
"""
from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx

DEFAULT_PORT = 8000
FILE = "connection.json"


def normalize_server(text):
    """„192.168.50.26” → „http://192.168.50.26:8000”; adres z http(s) i portem zostaje bez zmian."""
    text = (text or "").strip().rstrip("/")
    if not re.sub(r"^https?:/*", "", text, flags=re.I).strip("/"):
        raise ValueError("Podaj adres IP centrali, np. 192.168.50.26")
    if not re.match(r"^https?://", text, re.I):
        text = "http://" + text
    parsed = urlsplit(text)
    if not parsed.hostname or parsed.username or parsed.password or (parsed.path not in ("", "/")) or parsed.query:
        raise ValueError("Niepoprawny adres centrali – wpisz sam adres IP albo nazwę komputera, np. 192.168.50.26")
    port = parsed.port or DEFAULT_PORT
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    return f"{parsed.scheme.lower()}://{host}:{port}"


# ------------------------------------------------------------------ DPAPI (Windows)
def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32 = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32")
    buffer = ctypes.create_string_buffer(data, len(data))
    source, target = BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), BLOB()
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    function.argtypes = [ctypes.POINTER(BLOB), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                         wintypes.DWORD, ctypes.POINTER(BLOB)]
    function.restype = wintypes.BOOL
    # CRYPTPROTECT_UI_FORBIDDEN – bez okien dialogowych.
    if not function(ctypes.byref(source), "RaceCoach" if protect else None, None, None, None, 0x1, ctypes.byref(target)):
        raise OSError(ctypes.get_last_error(), "DPAPI odrzuciło dane")
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        kernel32.LocalFree(target.pbData)


def protect(token):
    if os.name == "nt":
        return "dpapi", base64.b64encode(_dpapi(token.encode("utf-8"), True)).decode("ascii")
    return "plain", base64.b64encode(token.encode("utf-8")).decode("ascii")


def unprotect(kind, value):
    raw = base64.b64decode(value)
    if kind == "dpapi":
        return _dpapi(raw, False).decode("utf-8")
    return raw.decode("utf-8")


class ConnectionStore:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / FILE

    def load(self):
        """(adres, token) albo None, gdy stanowisko nie jest jeszcze połączone."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data["server"], unprotect(data["protection"], data["token"])
        except (OSError, ValueError, KeyError):
            return None

    def save(self, server, token):
        kind, value = protect(token)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"server": server, "protection": kind, "token": value}, indent=1), encoding="utf-8")
        temporary.replace(self.path)

    def clear(self):
        self.path.unlink(missing_ok=True)

    def server(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8")).get("server", "")
        except (OSError, ValueError):
            return ""


def check_connection(server, token, transport=None):
    """Sprawdza adres i token przed zapisem; ValueError z opisem dla użytkownika."""
    if not token.isascii() or not token.isprintable() or " " in token:
        # Token z panelu ma tylko litery, cyfry i znaki -_; inne znaki to zwykle błąd kopiowania.
        raise ValueError("Token ma niedozwolone znaki – skopiuj go ponownie z panelu (Stanowiska → Zarządzaj)")
    try:
        with httpx.Client(base_url=server, timeout=4, transport=transport) as client:
            health = client.get("/api/health")
            if health.status_code != 200 or health.json().get("status") != "ok":
                raise ValueError(f"Pod adresem {server} nie odpowiada centrala RaceCoach")
            reply = client.get("/api/agent/commands", headers={"Authorization": "Bearer " + token})
    except httpx.HTTPError:
        raise ValueError(f"Brak połączenia z {server} – sprawdź adres IP, czy centrala działa i czy zapora "
                         "na komputerze centrali przepuszcza port") from None
    except ValueError as exc:
        if str(exc).startswith(("Pod adresem", "Brak połączenia")):
            raise
        raise ValueError(f"Pod adresem {server} nie odpowiada centrala RaceCoach") from None
    if reply.status_code == 401:
        raise ValueError("Centrala nie zna tego tokenu – skopiuj token stanowiska z panelu (Stanowiska → Zarządzaj)")
    if reply.status_code != 200:
        raise ValueError(f"Centrala odpowiedziała błędem {reply.status_code}")
