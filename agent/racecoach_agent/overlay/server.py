"""Lokalny serwer agenta (tylko 127.0.0.1): nakładki, kiosk, ekran stanowiska, stan sesji i mapa toru.

Okno nad grą, kiosk na monitorze stanowiska i ewentualny OBS czytają stan prosto od agenta,
kilkadziesiąt razy na sekundę, bez pośrednictwa centrali.

Ekran stanowiska (/stanowisko) to strona panelu RaceCoach pobierana z centrali. Jej zapytania o dane
idą przez agenta, który dodaje token stanowiska – przeglądarka nie zna tokenu, a stanowisko widzi tylko
to, na co centrala pozwala stanowiskom (przejazdy z tego stanowiska, wzorce, wspólna analiza, sterowanie).
"""
from __future__ import annotations

import json
import logging
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

log = logging.getLogger("racecoach.overlay")
STATIC = Path(__file__).resolve().parent / "static"
FILES = {"/": "overlay.html", "/index.html": "overlay.html", "/overlay.html": "overlay.html", "/overlay.js": "overlay.js",
         "/overlay.css": "overlay.css", "/kiosk": "kiosk.html", "/kiosk.html": "kiosk.html",
         "/ustawienia": "setup.html", "/setup.html": "setup.html"}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}

# Zapytania ekranu stanowiska → odpowiadające im ścieżki centrali (wyłącznie te; reszta 404).
ATTEMPT = re.compile(r"^/api/attempts/([0-9a-f]{32}|seed-attempt-\d+)/(laps|analysis|incidents|coach|export|summary)$")
API_GET = {"/api/station/data": "/api/agent/station/data", "/api/review": "/api/agent/station/review",
           "/api/overlay-layout": "/api/agent/station/overlay"}
API_POST = {**{"/api/station/" + name: "/api/agent/station/" + name for name in ("login", "logout", "activity", "seat")},
            "/api/review": "/api/agent/station/review", "/api/overlay-layout": "/api/agent/station/overlay"}


def allowed(paths):
    return {method: re.compile("^/api(" + "|".join(items).replace("ID", "[A-Za-z0-9_-]{1,64}") + ")$") for method, items in paths.items()}


# Bez logowania: w centrali pod /api/agent/station, zawsze dla tego stanowiska.
SCREEN = allowed({
    "GET": ("/controls/stations", "/replay/stations", "/commands/ID", "/stations/ID/controls"),
    "POST": ("/stations/ID/controls/(import|devices|capture)", "/stations/ID/replay/(stop|camera)"),
    "PUT": ("/stations/ID/controls",)})
# Zwykłe adresy panelu: centrala odpowiada na nie osobie zalogowanej na stanowisku, a bez logowania odmawia (401).
ACCOUNT = allowed({
    "GET": ("/classes/open", "/plans", "/exercises", "/tracks", "/content", "/ride", "/references", "/runs/ID/replay", "/replay/commands/ID", "/trainees/ID/(controls|wheel-access)"),
    "POST": ("/classes/ID/signup", "/content/tracks", "/ride/(plan|stop|requests|now|quick|queue)", "/attempts/ID/replay", "/trainees/ID/wheel-access", "/stations/ID/controls/wheel(/apply)?"),
    "PUT": ("/trainees/ID/controls", "/references"),
    "DELETE": ("/ride/requests/ID", "/classes/ID/signup")})
MAX_BODY = 1_000_000   # profil sterowania z dużego controls.ini ma setki kB
ASSET = re.compile(r"^/assets/[A-Za-z0-9._-]+\.(js|css|svg|png|jpg|woff2?)$")
# Zdjęcie auta z gry na komputerze centrali (miniatury na ekranie stanowiska), także bez logowania.
CAR_PREVIEW = re.compile(r"^/api/cars/([A-Za-z0-9_.-]{1,100})/preview$")


def central_path(method, path):
    """Ścieżka centrali dla zapytania ekranu stanowiska albo None, gdy zapytanie nie jest dozwolone."""
    if method == "GET":
        match = ATTEMPT.match(path)
        if match:
            return f"/api/agent/station/attempts/{match.group(1)}/{match.group(2)}"
        if path in ("/stanowisko", "/stanowisko/"):
            return "/station.html"
        if ASSET.match(path):
            return path
        if path in API_GET:
            return API_GET[path]
        car = CAR_PREVIEW.match(path)
        if car and ".." not in car.group(1):
            return f"/api/agent/station/cars/{car.group(1)}/preview"
    if method == "POST" and path in API_POST:
        return API_POST[path]
    if method in SCREEN and SCREEN[method].match(path):
        return "/api/agent/station" + path[len("/api"):]
    if method in ACCOUNT and ACCOUNT[method].match(path):
        return path
    return None


class OverlayServer:
    def __init__(self, state, reference, map_file, port=31399, proxy=None, connection=None, backdrop=None):
        """state(), reference() → dict; map_file() → ścieżka map.png bieżącego toru albo None;
        proxy(method, path, query, body) → (status, bytes, content_type) – zapytanie do centrali z tokenem;
        connection = (stan(), połącz(adres, token), odłącz()) – formularz połączenia z centralą (/ustawienia)."""
        self.state, self.reference, self.map_file, self.port = state, reference, map_file, port
        self.proxy = proxy
        self.backdrop = backdrop or (lambda: None)   # zdjęcie toru (tło zasłony)
        self.connection = connection
        self.assets = {}
        self.httpd = None

    def start(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, code, body, kind, cache=False):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Cache-Control", "private, max-age=86400" if cache == "day" else "max-age=86400, immutable" if cache else "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)

            def forward(self, method, path, body=None):
                target = central_path(method, path)
                if target is None or outer.proxy is None:
                    return self.send(404, b"Nie znaleziono", "text/plain; charset=utf-8")
                query = self.path.split("?", 1)[1] if "?" in self.path else ""
                asset = target.startswith("/assets/")
                if asset and target in outer.assets:
                    return self.send(200, *outer.assets[target], cache=True)
                status, content, kind = outer.proxy(method, target, query, body)
                if asset and status == 200:
                    outer.assets[target] = (content, kind)  # pliki z nazwą zawierającą skrót treści
                if status == 200 and target.startswith("/api/agent/station/cars/"):
                    # Zdjęcie auta: przeglądarka stanowiska pamięta je dzień, agent go nie przechowuje.
                    return self.send(status, content, kind, cache="day")
                return self.send(status, content, kind, cache=asset and status == 200)

            def trusted(self):
                # Inna strona otwarta w przeglądarce stanowiska nie może zmieniać danych przez agenta:
                # wymagany nagłówek, którego przeglądarka nie wyśle bez zgody (CORS), i zgodne źródło.
                if self.headers.get("X-RaceCoach") != "1":
                    return False
                origin = self.headers.get("Origin")
                return origin in (None, f"http://127.0.0.1:{outer.port}", f"http://localhost:{outer.port}")

            def configured(self):
                return outer.connection is None or outer.connection[0]()["configured"]

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                try:
                    if path in ("/stanowisko", "/stanowisko/") and not self.configured():
                        # Pierwsze uruchomienie: zamiast ekranu z centrali formularz adresu i tokenu.
                        return self.send(200, (STATIC / "setup.html").read_bytes(), TYPES[".html"])
                    if path == "/api/local/connection" and outer.connection is not None:
                        return self.send(200, json.dumps(outer.connection[0](), ensure_ascii=False).encode(), "application/json")
                    if path in FILES:
                        file = STATIC / FILES[path]
                        return self.send(200, file.read_bytes(), TYPES[file.suffix])
                    if path == "/state":
                        return self.send(200, json.dumps(outer.state(), ensure_ascii=False).encode(), "application/json")
                    if path == "/reference":
                        return self.send(200, json.dumps(outer.reference()).encode(), "application/json")
                    if path in ("/map.png", "/tlo.png"):
                        file = outer.map_file() if path == "/map.png" else outer.backdrop()
                        if file:
                            return self.send(200, Path(file).read_bytes(), "image/png")
                        return self.send(404, b"Nie znaleziono", "text/plain; charset=utf-8")
                    return self.forward("GET", path)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                except Exception:
                    log.exception("Błąd serwera nakładek")
                    self.send(500, b"Blad", "text/plain")

            def do_PUT(self):
                self.change("PUT")

            def do_DELETE(self):
                self.change("DELETE")

            def do_POST(self):
                self.change("POST")

            def change(self, method):
                path = self.path.split("?", 1)[0]
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    if length > MAX_BODY:
                        return self.send(413, b"Za duze", "text/plain")
                    # Treść czytamy także przed odmową: z nieodczytaną Windows zrywa połączenie, zanim dotrze odpowiedź.
                    body = self.rfile.read(length) if length else b"{}"
                    if not self.trusted():
                        return self.send(403, b"Niedozwolone", "text/plain; charset=utf-8")
                    if method == "POST" and path == "/api/local/connection" and outer.connection is not None:
                        return self.save_connection(lambda: outer.connection[1](*(str(json.loads(body).get(k, "")) for k in ("server", "token"))))
                    if method == "DELETE" and path == "/api/local/connection" and outer.connection is not None:
                        return self.save_connection(outer.connection[2])
                    return self.forward(method, path, body)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                except Exception:
                    log.exception("Błąd serwera nakładek")
                    self.send(500, b"Blad", "text/plain")

            def save_connection(self, change):
                try:
                    state = change()
                except ValueError as exc:
                    detail = json.dumps({"detail": str(exc)}, ensure_ascii=False).encode()
                    return self.send(422, detail, "application/json")
                return self.send(200, json.dumps(state, ensure_ascii=False).encode(), "application/json")

        try:
            self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        except OSError as exc:
            log.warning("Nakładki: port %s zajęty (%s) – strona nakładek niedostępna", self.port, exc)
            return False
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="overlay-http").start()
        log.info("Ekran stanowiska: http://127.0.0.1:%s/stanowisko  · nakładki: http://127.0.0.1:%s/  · kiosk: /kiosk",
                 self.port, self.port)
        return True

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
