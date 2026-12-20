"""Kryteria zaliczenia z liczb: co jest spełnione w jednej jeździe i ile brakuje.

Ten sam plik ma centrala (backend/racecoach/targets.py) i stanowisko (agent/racecoach_agent/coach/targets.py): kursant widzi
postęp w trakcie jazdy, a instruktor ten sam wynik po niej. Zaliczone są dopiero wszystkie kryteria razem.
"""


def _seconds(ms, digits):
    return f"{ms / 1000:.{digits}f}".replace(".", ",")


def lap_time(ms):
    return f"{ms // 60000}:{ms % 60000 // 1000:02d}.{ms % 1000:03d}"


def _short(ms):
    """Sekundy bez zbędnych zer: 0,5 albo 1,25."""
    return _seconds(ms, 2).rstrip("0").rstrip(",") + " s"


def _form(n, one, few, many):
    return one if n == 1 else few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else many


def describe(target):
    kind = target["kind"]
    if kind == "consistent":
        return f"{target['laps']} {_form(target['laps'], 'okrążenie', 'okrążenia', 'okrążeń')} w granicach {_short(target['ms'])}"
    if kind == "time":
        return f"Okrążenie poniżej {lap_time(target['ms'])}"
    if kind == "clean":
        n = target["laps"]
        return f"{n} {_form(n, 'zaliczone okrążenie', 'zaliczone okrążenia', 'zaliczonych okrążeń')} z rzędu"
    if kind == "gap":
        return f"Strata do wzorca najwyżej {_short(target['ms'])}"
    n, offtrack = target["max"], kind == "offtracks"
    if not n:
        return "Bez wyjazdów poza tor" if offtrack else "Bez kontaktów"
    return f"Najwyżej {n} " + (_form(n, "wyjazd", "wyjazdy", "wyjazdów") + " poza tor" if offtrack
                               else _form(n, "kontakt", "kontakty", "kontaktów"))


def described(targets):
    return [{**target, "text": describe(target)} for target in targets]


def check(targets, laps, offtracks=0, contacts=0, reference_ms=None):
    """[{"text", "value", "done"}] dla okrążeń w kolejności jazdy: {"time_ms", "valid", "skip"} (skip = wyjazd z boksu, pit stop)."""
    laps = [lap for lap in laps if not lap.get("skip")]
    times = sorted(lap["time_ms"] for lap in laps if lap["valid"])
    streak = longest = 0
    for lap in laps:
        streak = streak + 1 if lap["valid"] else 0
        longest = max(longest, streak)
    out = []
    for target in targets or []:
        kind, value, done = target["kind"], "", False
        if kind == "consistent":
            most = max((sum(1 for t in times if start <= t <= start + target["ms"]) for start in times), default=0)
            value, done = f"{min(most, target['laps'])} z {target['laps']}", most >= target["laps"]
        elif kind == "clean":
            value, done = f"{min(longest, target['laps'])} z {target['laps']}", longest >= target["laps"]
        elif kind == "time":
            value, done = lap_time(times[0]) if times else "–", bool(times) and times[0] < target["ms"]
        elif kind == "gap":
            if reference_ms is None:
                value = "brak wzorca"
            elif times:
                gap = times[0] - reference_ms
                value, done = ("+" if gap > 0 else "−" if gap < 0 else "") + _seconds(abs(gap), 3) + " s", gap <= target["ms"]
            else:
                value = "–"
        else:
            # Limit można ocenić dopiero, gdy jest co oceniać: choć jedno pełne okrążenie.
            count = offtracks if kind == "offtracks" else contacts
            value, done = str(count), bool(laps) and count <= target["max"]
        out.append({"text": describe(target), "value": value, "done": done})
    return out
