"""Nakładki na pulpicie: przezroczyste okno nad grą z tą samą stroną co /overlay/N.

Tak działają nakładki SimHub czy RaceLab: osobne okno bez ramki, zawsze na wierzchu,
przezroczyste i „przepuszczające” mysz i klawiaturę do gry. Wyświetla stronę nakładek
z agenta RaceCoach w trybie gry (bez paska, bez tła), więc wygląd i położenie okienek
są dokładnie takie, jak ustawione w panelu.

Okno dopasowuje się do okna gry „Assetto Corsa” (obszar roboczy, bez paska tytułu);
gdy go nie ma – zajmuje główny ekran. Gra musi działać w oknie albo w trybie bez ramki
(pełny ekran wyłączny przykrywa każde okno).

Uruchamiane przez agenta jako osobny proces: python -m racecoach_agent.overlay.window <adres>.
"""

from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)

GAME_TITLE = "Assetto Corsa"
CURTAIN_TITLE = "RaceCoach – przerwa w boksie"   # tytuł strony nakładek, gdy pokazuje zasłonę (overlay.js)
EMPTY_TITLE = "RaceCoach – nakładki w grze"        # wszystko rysuje gra – okno jest niepotrzebne


def _game_client_rect() -> tuple[int, int, int, int] | None:
    """Obszar roboczy okna gry w pikselach ekranu (x, y, w, h) albo None."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, GAME_TITLE)
    if not hwnd or user32.IsIconic(hwnd) or not user32.IsWindowVisible(hwnd):
        return None
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w < 200 or h < 150:
        return None
    return pt.x, pt.y, w, h


def _keep_on_top(hwnd: int) -> None:
    """HWND_TOPMOST bez aktywacji, przesuwania i zmiany rozmiaru – bez mrugnięcia okna i bez kradzieży fokusu."""
    if sys.platform != "win32":
        return
    import ctypes

    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x0001, 0x0002, 0x0010, 0x0200
    ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)


def _make_click_through(hwnd: int) -> None:
    """WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW – mysz trafia do gry."""
    if sys.platform != "win32":
        return
    import ctypes

    user32 = ctypes.windll.user32
    GWL_EXSTYLE = -20
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    style |= 0x00000020 | 0x00080000 | 0x08000000 | 0x00000080
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)


def run_overlay_window(url: str, follow_game: bool = True) -> int:
    import os
    if os.environ.get("RACECOACH_OVERLAY_SAFE") == "1":
        # Tryb zgodności: rysowanie bez GPU (wolniejsze, ale bez migania na problematycznych sterownikach).
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "") +
                                                    " --disable-gpu --disable-gpu-compositing").strip()
    # Przezroczyste okno rysowane przez Direct3D 11 (domyślne w Qt) co kilka–kilkanaście sekund pokazywało nad grą
    # pustą klatkę – nakładki znikały na ok. 40 ms. Przez OpenGL nie znikają (pomiar: 8 zniknięć w 70 s wobec 0).
    os.environ.setdefault("QSG_RHI_BACKEND", "opengl")
    # Schowane okno musi dalej na czas sprawdzać stan (zasłona w boksie, powrót nakładek), a Chromium zwalnia zegary ukrytych stron.
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "") +
                                                " --disable-background-timer-throttling --disable-renderer-backgrounding").strip()
    from PySide6.QtCore import QRect, Qt, QTimer, QUrl
    from PySide6.QtGui import QColor
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    view = QWebEngineView()
    view.setWindowTitle("RaceCoach – nakładki")
    view.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                        | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                        | Qt.WindowType.WindowDoesNotAcceptFocus)
    view.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    view.setStyleSheet("background: transparent")
    view.page().setBackgroundColor(QColor(0, 0, 0, 0))
    view.setUrl(QUrl(url))

    screen = app.primaryScreen()
    # Stan między sprawdzeniami (co sekundę). Okno zmienia się tylko, gdy zmieni się okno gry: porównanie
    # z view.geometry() przy skalowaniu Windows 125–150% nigdy nie było równe (zaokrąglenia Qt), więc okno
    # co sekundę zmieniało rozmiar i przerysowywało stronę – nakładki migały.
    last = {"rect": None, "missing": 0}

    def show(where) -> None:
        view.show()
        _make_click_through(int(view.winId()))
        _keep_on_top(int(view.winId()))     # raz – okno „zawsze na wierzchu” nie wymaga ponawiania
        log.info("Nakładki widoczne nad oknem gry %s", where)

    def place() -> None:
        if view.title() == EMPTY_TITLE:
            if view.isVisible():
                view.hide()
                log.info("Okno schowane: nakładki rysuje gra")
            return
        rect = _game_client_rect() if follow_game else None
        if rect is None and follow_game and sys.platform == "win32":
            # Chowamy dopiero po 3 s bez okna gry (zmiana trybu, ładowanie), nie przy jednym nieudanym odczycie.
            if view.title() == CURTAIN_TITLE:
                if not view.isVisible():
                    if last["rect"] is None:
                        view.setGeometry(screen.geometry())
                    show(last["rect"])      # gra zniknęła, zanim okno zdążyło wrócić
                return      # przeładowanie w boksie: zasłona zostaje na ekranie, choć okna gry chwilowo nie ma
            last["missing"] += 1
            if last["missing"] >= 3 and view.isVisible():
                view.hide()
                last["rect"] = None
                log.info("Nakładki schowane: brak okna gry")
            return
        last["missing"] = 0
        key = rect if rect is not None else "screen"
        if key != last["rect"]:
            if rect is None:
                g = screen.geometry()
            else:
                ratio = screen.devicePixelRatio() or 1.0   # skalowanie Windows (np. 125%)
                x, y, w, h = rect
                g = QRect(round(x / ratio), round(y / ratio), round(w / ratio), round(h / ratio))
            view.setGeometry(g)
            last["rect"] = key
            if view.isVisible():
                _keep_on_top(int(view.winId()))     # nowe okno gry po przeładowaniu nie może przykryć zasłony
        if not view.isVisible():
            show(key)

    timer = QTimer()
    timer.timeout.connect(place)
    timer.start(1000)
    view.titleChanged.connect(lambda _: place())     # zasłona i powrót nakładek bez czekania na zegar
    place()
    log.info("Nakładki na pulpicie: %s", url)
    return app.exec()


def available():
    """Czy na stanowisku jest PySide6 z QtWebEngine (pip install "./agent[overlay]"). Samo sprawdzenie plików: załadowanie
    PySide6 w procesie agenta potrafi go zamknąć, gdy inny wątek (np. lektor) ładuje w tej chwili swój pakiet."""
    import importlib.util
    from pathlib import Path
    spec = importlib.util.find_spec("PySide6")
    return any(next(Path(folder).glob("QtWebEngineWidgets*"), None) for folder in (spec.submodule_search_locations or ())) if spec else False


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Okno nakładek RaceCoach nad grą")
    parser.add_argument("url")
    parser.add_argument("--na-pulpicie", action="store_true", help="cały ekran zamiast okna gry (test bez gry)")
    args = parser.parse_args()
    import os
    from pathlib import Path
    folder = Path(os.getenv("LOCALAPPDATA", Path.home())) / "RaceCoachAgent"
    folder.mkdir(parents=True, exist_ok=True)
    # Dziennik okna nakładek (pokazanie/schowanie, zmiana okna gry) – do diagnozy migania.
    logging.basicConfig(filename=folder / "overlay-window.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    sys.exit(run_overlay_window(args.url, follow_game=not args.na_pulpicie))
