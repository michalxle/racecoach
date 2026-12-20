"""Gotowość stanowiska do sesji indywidualnej i grupowej – zwykłymi słowami, z raportu pakietów w sygnale życia.

Każda pozycja: ``state`` (ok / missing / outdated / error / unknown), powód, co przez to nie działa, co to znaczy dla kursanta
i czy da się to naprawić przyciskiem (``install`` – nazwa pakietu dla packages_api).
"""
from __future__ import annotations

from .controls import controllers, problems

ONLINE_S = 12


def item(id_, name, state, *, reason="", affects="", trainee="", install="", version="", note="", scope="both", essential=False, optional=False):
    return {"id": id_, "name": name, "state": state, "reason": reason if state != "ok" else "", "affects": affects if state != "ok" else "", "trainee": trainee if state != "ok" else "",
            "install": install if state != "ok" else "", "version": version, "note": note, "scope": scope, "essential": essential, "optional": optional}


def library(report, id_, name, affects, trainee):
    state = report.get("state", "unknown")
    reason = {"missing": "Nie jest zainstalowane", "outdated": f"Zainstalowana wersja {report.get('version')} jest starsza niż {report.get('wanted')}",
              "error": "Jest zainstalowane, ale się nie wczytuje" + (f" ({report['reason']})" if report.get("reason") else "")}.get(state, "")
    return item(id_, name, state, reason=reason, affects=affects, trainee=trainee, install="libraries", version=report.get("version", ""))


def controls_item(state, profile):
    """Czy gra widzi kierownicę i pedały i czy zapisane sterowanie do nich pasuje. None = starszy program stanowiska."""
    attached = controllers(state)
    if attached is None:
        return None
    saved = bool((profile or {}).get("sections"))
    found = problems(profile, attached) if saved else []
    common = {"affects": "Auto nie będzie reagować na kierownicę albo pedały", "trainee": "Kierownica albo pedały mogą nie działać – powiedz instruktorowi."}
    if found:
        return item("controls", "Kierownica i pedały", "error", reason=". ".join(found), **common,
                    note="Podłącz urządzenie albo przypisz osie w zakładce Sterowanie i sprzęt")
    if not attached and not saved:
        return item("controls", "Kierownica i pedały", "missing", reason="Windows na stanowisku nie widzi żadnej kierownicy ani pedałów", optional=True, **common,
                    note="Podłącz sprzęt; lista odświeża się sama")
    return item("controls", "Kierownica i pedały", "ok", version=", ".join(d["name"] for d in attached),
                note="" if saved else "Sterowanie nie jest zapisane w panelu, więc gra użyje własnych ustawień")


def station_items(state, version="", voice_pack=None, controls=None, patch=None):
    """Lista funkcji stanowiska. ``version``: "", "current" albo "different" (agent_update.version_state); ``patch``: wersja
    Custom Shaders Patch, którą centrala wgrywa na stanowiska (PackageStore.csp_default)."""
    report = state.get("packages") or {}
    rows = [item("program", "Program stanowiska", {"current": "ok", "different": "outdated"}.get(version, "unknown"),
                 reason="Inna wersja niż w centrali" if version == "different" else "", affects="Nowe funkcje panelu mogą nie działać",
                 install="agent" if "agent.update" in state.get("capabilities", []) else "",
                 note="" if version != "different" or "agent.update" in state.get("capabilities", []) else
                 "Ta wersja nie umie się zaktualizować sama. Skopiuj na ten komputer nowy folder RaceCoach i uruchom START-Stanowisko.bat")]
    if not report:
        return rows
    rows.append(item("game", "Assetto Corsa", "ok" if report.get("game") else "missing", reason="Nie ma acs.exe w folderze gry podanym przy starcie",
                     affects="Nie da się jeździć", trainee="Nie ma gry.", essential=True,
                     note="" if report.get("game") else "Zainstaluj grę ze Steam i uruchom START-Stanowisko.bat -GameDir ze ścieżką do gry"))
    rows.append(item("steam", "Steam", "ok" if report.get("steam") else "error", reason="Steam nie jest włączony", affects="Gra się nie uruchomi",
                     trainee="Trzeba włączyć Steam na tym komputerze.", essential=True, note="" if report.get("steam") else "Włącz Steam na tym komputerze i zaloguj się"))
    wheel = controls_item(state, controls)
    if wheel:
        rows.append(wheel)
    csp = report.get("csp") or {}
    state_ = csp.get("state", "unknown")
    version_text = csp.get("version", "")
    chosen = (patch or {}).get("version") or csp.get("wanted")
    if state_ == "outdated" and version_text == chosen:
        state_ = "ok"
    newer = state_ == "ok" and version_text and version_text != chosen
    rows.append(item("csp", "Custom Shaders Patch", state_, version=version_text,
                     reason={"missing": "Nie jest zainstalowany", "outdated": f"Wersja {version_text} jest starsza niż {chosen}"}.get(state_, csp.get("reason", "")),
                     affects="Nie działają: zmiana ustawień auta w boksie, duch, strzałki do boksu, odtwarzanie w grze, pogoda i jazda bez kolizji",
                     trainee="Nie będzie ducha, strzałek do boksu ani odtwarzania przejazdu w grze.", install="csp",
                     note=f"Inna wersja niż ustalona {chosen}. Działa, więc zostaje; możesz ją zamienić w ustawieniach pakietów" if newer else
                     "Sprawdzi się przy pierwszej jeździe" if state_ == "ok" and csp.get("loaded") is None else ""))
    weather = state_ in ("ok", "outdated") and csp.get("weather")
    rows.append(item("weather", "Zmiana pogody", "ok" if weather else "missing", reason="Wymaga Custom Shaders Patch", affects="Nie zmienisz chmur ani pory dnia w trakcie jazdy",
                     trainee="Pogoda nie zmieni się w trakcie jazdy.", install="csp"))
    ready = bool((patch or {}).get("rain"))     # instruktor dodał do centrali wersję z deszczem
    rows.append(item("rain", "Deszcz", "ok" if weather and csp.get("rain") else "missing", optional=True, install="rain" if ready else "",
                     reason="Zainstalowany Custom Shaders Patch nie ma modułu deszczu (RainFX)" if weather else "Wymaga Custom Shaders Patch z modułem RainFX",
                     affects="Przy deszczu zmienia się tylko niebo i światło: nie ma kropel, a tor zostaje suchy" if weather else "Nie da się włączyć deszczu",
                     trainee="Deszcz zmieni tylko niebo: nie będzie kropel ani mokrego toru." if weather else "Nie będzie deszczu.",
                     note="" if csp.get("rain") else f"W centrali czeka wersja {patch['version']} z deszczem" if ready else
                     "Wybrano WeatherFX. Pełny deszcz ma RainFX: dodaj plik .zip wersji z Patreona autora i wybierz go w „Pogoda w grze”"))
    apps = (report.get("apps") or {}).get("state", "unknown")
    rows.append(item("apps", "Aplikacje RaceCoach w grze", apps, reason={"missing": "Nie ma ich w folderze gry", "outdated": "W folderze gry jest starsza wersja"}.get(apps, ""),
                     affects="Nie działają: duch, strzałki do boksu i odtwarzanie w grze", trainee="Nie będzie ducha ani strzałek do boksu.", install="apps"))
    rows.append(library(report.get("overlay") or {}, "overlay", "Okno nakładek",
                        "Nad grą nie widać czasów, mapy i wiadomości; działają tylko prostsze okienka w grze", "Nad grą zobaczysz tylko proste okienka, bez mapy i odliczania w boksie."))
    voice = report.get("voice") or {}
    rows.append(library(voice, "voice", "Głos trenera", "Trener nie mówi wskazówek ani wezwań do boksu", "Trener nie będzie mówił – komunikaty zobaczysz na ekranie."))
    if voice.get("state") == "ok":
        pack = voice.get("pack")
        same = bool(pack) and (voice_pack is None or pack == voice_pack)
        rows.append(item("voice-pack", "Głos bez internetu", "ok" if same else "outdated" if pack else "missing", optional=True, install="voice-pack",
                         reason="Nagrane frazy są ze starszej wersji" if pack else "Typowe frazy nie są jeszcze nagrane na tym stanowisku",
                         affects="Gdy zabraknie internetu, trener zamilknie"))
    rows.append(library(report.get("ducking") or {}, "ducking", "Ściszanie gry", "Silnik może zagłuszać głos trenera", "Silnik może zagłuszać głos trenera."))
    base = report.get("base") or {}
    driver = bool(base.get("driver") or base.get("local"))
    broken = base.get("problem") and "nie wystartował" in base["problem"]
    if base.get("state") == "ok" and (not driver or broken):
        rows.append(item("base", "Baza kierownicy DD", "error" if broken else "missing", optional=True, install="ddcontrol",
                         reason=base["problem"] if broken else "Nie ma sterownika bazy (wheel-control)", affects="Siły i kąta kierownicy nie ustawisz z panelu",
                         trainee="Siły kierownicy nie ustawisz z panelu."))
    else:
        row = library(base, "base", "Baza kierownicy DD", "Siły i kąta kierownicy nie ustawisz z panelu", "Siły kierownicy nie ustawisz z panelu.")
        rows.append({**row, "optional": True, "version": base.get("driver") or ("folder wheel-control stanowiska" if base.get("local") else row["version"])})
    return rows


def group_items(server, check):
    """Wspólne dla sesji grupowych: serwer gry na centrali i połączenie tego stanowiska z nim."""
    rows = []
    if not server["configured"]:
        rows.append(item("server", "Serwer gry", "missing", scope="group", essential=True, install="server",
                         reason="Zainstalowany, ale wyłączony" if server["installed"] else "AssettoServer nie jest zainstalowany na centrali",
                         affects="Nie ma wspólnej jazdy na jednym torze", trainee="Wspólna jazda nie jest jeszcze włączona."))
        return rows
    full = server["kind"] == "assettoserver"
    rows.append(item("server", "Serwer gry", "ok" if full else "outdated", scope="group", install="server", version="AssettoServer" if full else "acServer",
                     reason="Działa podstawowy serwer gry (acServer)", affects="Bez AssettoServer nie ma pogody w sesji grupowej ani jazdy bez kolizji"))
    if check is None:
        rows.append(item("connection", "Połączenie z serwerem", "unknown", scope="group", note="Sprawdzi się samo, gdy stanowisko będzie wolne"))
    elif check.get("error"):
        rows.append(item("connection", "Połączenie z serwerem", "error", scope="group", reason=check["error"], affects="Nie wiadomo, czy stanowisko wejdzie na serwer"))
    else:
        blocked = check.get("blocked") or []
        rows.append(item("connection", "Połączenie z serwerem", "error" if blocked else "ok", scope="group", essential=True,
                         reason=f"Stanowisko nie dosięga centrali {check.get('host')} (porty: {', '.join(blocked)})", affects="Stanowisko nie wejdzie na wspólny tor",
                         trainee="To stanowisko nie wejdzie na wspólny tor.",
                         note="Uruchom centralę przez START-Admin.bat i potwierdź okno zapory. Oba komputery muszą być w tej samej sieci (profil prywatny)" if blocked else ""))
    return rows


def verdict(rows, online):
    """("ready" | "limited" | "not_ready" | "unknown", tekst)."""
    if not online:
        return {"state": "not_ready", "text": "Stanowisko jest offline"}
    problems = [r for r in rows if r["state"] in ("missing", "error", "outdated")]
    essential = [r for r in problems if r["essential"]]
    if essential:
        return {"state": "not_ready", "text": "Niegotowe: " + ", ".join(r["name"] for r in essential)}
    if len(rows) < 3:
        return {"state": "unknown", "text": "Sprawdzam pakiety…"}
    limited = [r for r in problems if not r["optional"]]
    if limited:
        return {"state": "limited", "text": "Da się jeździć, ale nie wszystko działa: " + ", ".join(r["name"] for r in limited)}
    missing = [r["name"] for r in problems]
    return {"state": "ready", "text": "Gotowe" + (f" (bez: {', '.join(missing)})" if missing else "")}


def readiness(state, online, version, server, check=None, voice_pack=None, controls=None, csp=None):
    own = station_items(state, version, voice_pack, controls, csp)
    shared = group_items(server, check)
    return {"individual": verdict(own, online), "group": verdict(own + shared, online), "items": own + shared,
            "missing": sorted({r["install"] for r in own if r["install"] and r["state"] != "ok"} | follow_ups(state, voice_pack)),
            "checked": (state.get("packages") or {}).get("checked"), "supported": "packages" in state.get("capabilities", [])}


def follow_ups(state, voice_pack=None):
    """Pakiety zależne od bibliotek, których brak nie wisi jeszcze na liście: instalujemy je od razu, bez drugiego kliknięcia."""
    report = state.get("packages") or {}
    base, voice, found = report.get("base") or {}, report.get("voice") or {}, set()
    if base.get("state") in ("missing", "error") and not (base.get("driver") or base.get("local")):
        found.add("ddcontrol")
    if voice.get("state") in ("missing", "error") and (not voice.get("pack") or (voice_pack and voice["pack"] != voice_pack)):
        found.add("voice-pack")
    return found


def trainee_notes(state, controls=None):
    """Co na tym stanowisku nie zadziała – krótko, bez nazw programów."""
    return list(dict.fromkeys(r["trainee"] for r in station_items(state, controls=controls) if r["trainee"]))
