"""Ustawienia auta ze scenariusza: zapis ``cfg/assists.ini`` gry i sprawdzenie odczytem z gry.

Format pliku jak w Content Managerze (AcTools ``AssistsProperties``): sekcja ``[ASSISTS]``;
ABS i TRACTION_CONTROL: 0 = wyłączone, 1 = fabrycznie, 2 = włączone; DAMAGE w procentach,
FUEL_RATE i TYRE_WEAR jako mnożniki (1 = normalnie). Pozostałe klucze pliku (linia idealna,
automatyczna skrzynia itd.) zostają bez zmian. Plik jest kopiowany przed sesją i przywracany po niej.

Mieszanki opon nie da się ustawić w ``assists.ini``: w sesji grupowej wymusza ją serwer
(``LEGAL_TYRES``), a w jeździe indywidualnej agent tylko sprawdza, na jakiej mieszance auto wyjechało.
"""
from __future__ import annotations

import configparser
import re
import shutil
from pathlib import Path

ASSIST_STATE = {"off": "0", "factory": "1", "on": "2"}


def ini_number(value):
    """Liczba bez zbędnych zer (AC czyta zarówno 1, jak i 1.5)."""
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def assists_values(settings):
    return {"ABS": ASSIST_STATE[settings["abs"]], "TRACTION_CONTROL": ASSIST_STATE[settings["tc"]],
            "STABILITY_CONTROL": str(int(settings["stability"])),
            "AUTO_CLUTCH": "1" if settings["auto_clutch"] else "0",
            "DAMAGE": str(int(settings["damage"])),
            "FUEL_RATE": ini_number(settings["fuel_rate"] / 100),
            "TYRE_WEAR": ini_number(settings["tyre_wear"] / 100),
            "TYRE_BLANKETS": "1" if settings["tyre_blankets"] else "0"}


class AssistsFile:
    """``Documents/Assetto Corsa/cfg/assists.ini`` z kopią w katalogu danych agenta."""

    def __init__(self, documents, data_dir):
        self.path = Path(documents) / "cfg/assists.ini"
        self.data_dir = Path(data_dir)
        self.backup = self.data_dir / "assists.ini.backup"
        self.existed = self.data_dir / "assists.ini.missing"

    def pending_restore(self):
        return self.backup.exists() or self.existed.exists()

    def apply(self, settings, extra=None):
        """``extra``: klucze spoza ustawień auta (np. ukryta linia idealna przy odtwarzaniu przejazdu)."""
        if not settings and not extra:
            return None
        config = configparser.ConfigParser(interpolation=None)
        config.optionxform = str
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            config.read(self.path, encoding="utf-8-sig")
            shutil.copy2(self.path, self.backup)
        else:
            # Znacznik: pliku nie było, więc po sesji trzeba go usunąć, a nie przywracać.
            self.existed.write_text("", encoding="utf-8")
        if "ASSISTS" not in config:
            config["ASSISTS"] = {}
        values = {**(assists_values(settings) if settings else {}), **(extra or {})}
        config["ASSISTS"].update(values)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".racecoach.tmp")
        with temporary.open("w", encoding="utf-8") as f:
            config.write(f, space_around_delimiters=False)
        temporary.replace(self.path)
        return values

    def restore(self):
        if self.backup.exists():
            shutil.copy2(self.backup, self.path)
            self.backup.unlink()
        elif self.existed.exists() and self.path.exists():
            self.path.unlink()
        self.existed.unlink(missing_ok=True)


def _rate_matches(actual, percent):
    """Gra podaje tempo jako mnożnik (1 = normalnie) albo w procentach; dopuszczamy oba zapisy."""
    if actual is None or actual < 0:
        return None
    return abs(actual - percent / 100) <= 0.02 or abs(actual - percent) <= 0.5


def compound_matches(reported, short):
    """Nazwa mieszanki z pamięci gry (np. „Semislicks (SM)” albo „SM”) a skrót ze scenariusza."""
    reported = (reported or "").strip()
    if not reported:
        return None
    short = short.strip().lower()
    candidates = {reported.lower()} | {m.lower() for m in re.findall(r"\(([^)]+)\)", reported)}
    return short in candidates


def check(settings, applied):
    """Porównanie ustawień scenariusza z odczytem gry.

    Zwraca ``{"state": "verified" | "mismatch" | "unverified", "issues": [...], "unchecked": [...]}``.
    ``mismatch`` tylko przy pewnej rozbieżności; brak odczytu danego parametru trafia do ``unchecked``.
    """
    issues, unchecked = [], []

    def compare(name, result, message):
        if result is None:
            unchecked.append(name)
        elif not result:
            issues.append(message)

    rates = (("tyre_wear", "tyre_rate", "zużycie opon"), ("fuel_rate", "fuel_rate", "zużycie paliwa"),
             ("damage", "damage_rate", "uszkodzenia"))
    for key, field, label in rates:
        actual = applied.get(field)
        compare(label, _rate_matches(actual, settings[key]),
                f"{label}: w grze {actual:g}, w scenariuszu {settings[key]}%" if actual is not None else "")
    if applied.get("tyre_blankets") is not None:
        compare("koce grzewcze", bool(applied["tyre_blankets"]) == settings["tyre_blankets"],
                "koce grzewcze: " + ("włączone" if applied["tyre_blankets"] else "wyłączone") + " w grze")
    # Gra podaje tu, czy automatyczne sprzęgło jest dozwolone, nie czy działa: 1 także przy AUTO_CLUTCH=0.
    if applied.get("auto_clutch") is not None and settings["auto_clutch"]:
        compare("automatyczne sprzęgło", bool(applied["auto_clutch"]), "automatyczne sprzęgło: wyłączone w grze")
    if applied.get("stability") is not None:
        compare("kontrola stabilności", _rate_matches(applied["stability"], settings["stability"]),
                f"kontrola stabilności: w grze {applied['stability']:g}, w scenariuszu {settings['stability']}%")
    # Fabryczne ABS/TC zależy od auta – sprawdzamy tylko „wyłączone” (0 w grze) i „włączone” (> 0).
    for key, field, label in (("abs", "abs", "ABS"), ("tc", "tc", "kontrola trakcji")):
        actual = applied.get(field)
        if settings[key] == "factory":
            continue
        if actual is None or actual < 0:
            unchecked.append(label)
        elif (actual > 0) != (settings[key] == "on"):
            issues.append(f"{label}: " + ("włączone" if actual > 0 else "wyłączone") + " w grze")
    if settings.get("tyres"):
        reported = applied.get("tyre_compound")
        compare("mieszanka opon", compound_matches(reported, settings["tyres"]),
                f"mieszanka opon: w grze „{reported}”, w scenariuszu {settings['tyres']}")
    state = "mismatch" if issues else ("unverified" if unchecked else "verified")
    return {"state": state, "issues": issues, "unchecked": unchecked}
