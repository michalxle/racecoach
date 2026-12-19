"""Gra u kursanta w trybie „pełny ekran w oknie bez ramki”.

Pełny ekran wyłączny (``video.ini`` FULLSCREEN=1) przykrywa okno nakładek RaceCoach, a zwykłe okno ma ramkę
i pasek tytułu. Agent na czas sesji ustawia w ``Documents/Assetto Corsa/cfg/video.ini`` tryb okna
w rozdzielczości ekranu (kopia i przywrócenie jak przy pozostałych plikach), a gdy okno gry się pojawi,
zdejmuje z niego ramkę i rozciąga je na cały monitor (styl WS_POPUP przez Win32) – tak działają narzędzia
„borderless windowed”. Klucze ``[VIDEO] FULLSCREEN/WIDTH/HEIGHT`` jak w Content Managerze.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .csp_weather import set_ini_values


def screen_resolution():
    """Rzeczywista rozdzielczość głównego ekranu (bez skalowania Windows) albo None."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class DEVMODE(ctypes.Structure):
        _fields_ = [("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD),
                    ("dmDriverVersion", wintypes.WORD), ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD),
                    ("dmFields", wintypes.DWORD), ("dmPositionX", wintypes.LONG), ("dmPositionY", wintypes.LONG),
                    ("dmDisplayOrientation", wintypes.DWORD), ("dmDisplayFixedOutput", wintypes.DWORD),
                    ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short), ("dmYResolution", ctypes.c_short),
                    ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short), ("dmFormName", wintypes.WCHAR * 32),
                    ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD), ("dmPelsWidth", wintypes.DWORD),
                    ("dmPelsHeight", wintypes.DWORD), ("dmDisplayFlags", wintypes.DWORD),
                    ("dmDisplayFrequency", wintypes.DWORD), ("dmICMMethod", wintypes.DWORD),
                    ("dmICMIntent", wintypes.DWORD), ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD),
                    ("dmReserved1", wintypes.DWORD), ("dmReserved2", wintypes.DWORD),
                    ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD)]

    mode = DEVMODE()
    mode.dmSize = ctypes.sizeof(DEVMODE)
    if not ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(mode)):   # ENUM_CURRENT_SETTINGS
        return None
    return int(mode.dmPelsWidth), int(mode.dmPelsHeight)


class VideoFile:
    """``cfg/video.ini`` na czas sesji: okno w rozdzielczości ekranu (bez pełnego ekranu wyłącznego)."""

    def __init__(self, documents, data_dir):
        self.path = Path(documents) / "cfg/video.ini"
        self.data_dir = Path(data_dir)
        self.backup = self.data_dir / "video.ini.backup"

    def pending_restore(self):
        return self.backup.exists()

    def apply(self, resolution=None):
        """Zwraca ustawione wartości albo None (brak video.ini – gra jeszcze nie była uruchamiana)."""
        if not self.path.exists():
            return None
        resolution = resolution or screen_resolution()
        values = {"FULLSCREEN": "0"}
        if resolution:
            values.update(WIDTH=str(resolution[0]), HEIGHT=str(resolution[1]))
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.backup.exists():
            shutil.copy2(self.path, self.backup)
        text = self.path.read_text(encoding="utf-8-sig", errors="replace")
        temporary = self.path.with_suffix(".racecoach.tmp")
        temporary.write_text(set_ini_values(text, "VIDEO", values), encoding="utf-8")
        temporary.replace(self.path)
        return values

    def restore(self):
        if self.backup.exists():
            shutil.copy2(self.backup, self.path)
            self.backup.unlink()


def make_borderless(pid):
    """Zdejmuje ramkę z głównego okna procesu gry i rozciąga je na monitor. True, gdy okno już jest bez ramki."""
    if os.name != "nt" or not pid:
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):  # GW_OWNER
            found.append(hwnd)
        return True

    user32.EnumWindows(callback, 0)
    if not found:
        return False
    hwnd = found[0]
    GWL_STYLE, WS_POPUP, WS_VISIBLE = -16, 0x80000000, 0x10000000
    FRAME = 0x00C00000 | 0x00040000 | 0x00020000 | 0x00010000 | 0x00080000   # tytuł, ramka, min/max, menu
    user32.GetWindowLongW.restype = ctypes.c_long
    style = user32.GetWindowLongW(hwnd, GWL_STYLE) & 0xFFFFFFFF

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    user32.MonitorFromWindow.restype = wintypes.HANDLE
    monitor = user32.MonitorFromWindow(hwnd, 2)   # MONITOR_DEFAULTTONEAREST
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return False
    r = info.rcMonitor
    # Okno bez ramki zostawiamy w spokoju: ponowne ustawianie (SWP_FRAMECHANGED) co sekundę zmuszało
    # Windows do przerysowania okna gry i nakładek.
    if not (style & FRAME):
        return True
    new_style = (style & ~FRAME) | WS_POPUP | WS_VISIBLE
    if new_style >= 2 ** 31:            # SetWindowLongW przyjmuje LONG ze znakiem
        new_style -= 2 ** 32
    user32.SetWindowLongW(hwnd, GWL_STYLE, ctypes.c_long(new_style))
    SWP_FRAMECHANGED, SWP_NOZORDER, SWP_NOOWNERZORDER = 0x0020, 0x0004, 0x0200
    user32.SetWindowPos(hwnd, None, r.left, r.top, r.right - r.left, r.bottom - r.top,
                        SWP_FRAMECHANGED | SWP_NOZORDER | SWP_NOOWNERZORDER)
    return True


def bring_to_front(pid):
    """Okno gry na wierzch. Gra uruchomiona przez agenta w tle zostaje czasem pod innymi oknami, a przy
    odtwarzaniu przejazdu nikt nie musi siedzieć przy stanowisku, żeby ją kliknąć. True, gdy jest aktywna."""
    if os.name != "nt" or not pid:
        return False
    import ctypes
    from ctypes import wintypes

    user32, found = ctypes.windll.user32, []
    user32.GetForegroundWindow.restype = wintypes.HWND

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):
            found.append(hwnd)
        return True

    user32.EnumWindows(callback, 0)
    if not found:
        return False
    front = user32.GetForegroundWindow()
    if front == found[0]:
        return True
    # Windows pozwala zmienić aktywne okno tylko wątkowi związanemu z obecnie aktywnym.
    own, other = ctypes.windll.kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(front, None)
    user32.AttachThreadInput(own, other, True)
    try:
        user32.BringWindowToTop(wintypes.HWND(found[0]))
        return bool(user32.SetForegroundWindow(wintypes.HWND(found[0])))
    finally:
        user32.AttachThreadInput(own, other, False)
