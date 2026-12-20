# RaceCoach – wyścig: miejsce, różnica do auta z przodu i z tyłu, okrążenia do mety, kary i obowiązkowy postój.
# Miejsce i różnice przychodzą z centrali ok. raz na sekundę; po przerwie w połączeniu znikają.

import os
import sys

import ac

sys.path.insert(0, os.path.join("apps", "python", "RaceCoach"))
import rc_common as st  # noqa: E402

APP = "RaceCoachWyscig"
W, H = 250, 150
window = 0
title_label = place_label = laps_label = ahead_label = behind_label = note_label = 0
overlay = st.JsonFile("overlay.json")
layout = st.Layout("w-race")
timer = 0.0
shown = True


def acMain(ac_version):
    global window, title_label, place_label, laps_label, ahead_label, behind_label, note_label
    window = ac.newApp(APP)
    st.style_window(window, W, H)
    title_label = st.label(window, "", 14, 10, 11, st.GREY)
    place_label = st.label(window, "", 14, 24, 30, st.WHITE)
    laps_label = st.label(window, "", 110, 36, 14, st.GREY)
    ahead_label = st.label(window, "", 14, 70, 14)
    behind_label = st.label(window, "", 14, 92, 14)
    note_label = st.label(window, "", 14, 120, 12, (1.0, 0.76, 0.3, 1.0))
    return APP


def row(word, car):
    if not car:
        return ""
    gap = car.get("gap_s")
    name = st.plain(car.get("name") or "")[:16]
    return "{} {}  {}".format(word, name, "-" if gap is None else "{:.1f} s".format(gap))


def _acUpdate(deltaT):
    global timer, shown
    timer += deltaT
    if timer < 0.5:
        return
    timer = 0.0
    if not overlay.poll():
        return
    d = overlay.data or {}
    layout.apply(window, d)
    race = d.get("race")
    if bool(race) != shown:
        shown = bool(race)
        ac.setBackgroundOpacity(window, 0.86 if shown else 0)
    race = race or {}
    table = race.get("table") or {}
    stage = race.get("stage")
    ac.setText(title_label, {"qualify": "KWALIFIKACJE", "race": "WYSCIG", "practice": "ROZGRZEWKA"}.get(stage, ""))
    place = table.get("position")
    ac.setText(place_label, "{}/{}".format(place, table.get("drivers")) if place else "-" if race else "")
    laps = ""
    if stage == "race":
        left = max(0, (race.get("laps") or 0) - (race.get("count") or 0))
        laps = "META" if race.get("done") else "ostatnie okr." if left == 1 else "jeszcze {} okr.".format(left)
    elif stage == "qualify" and race.get("left_s") is not None:
        laps = "{}:{:02d}".format(race["left_s"] // 60, race["left_s"] % 60)
    ac.setText(laps_label, laps)
    ac.setText(ahead_label, row("Przed:", table.get("ahead")))
    ac.setText(behind_label, row("Za:", table.get("behind")))
    notes = []
    if table.get("penalty_s"):
        notes.append("Kary +{} s".format(table["penalty_s"]))
    if race.get("stop") is False and stage == "race":
        notes.append("Wymagany postoj w boksie")
    ac.setText(note_label, "   ".join(notes))


def acUpdate(deltaT):
    try:
        layout.track(window, deltaT)
        _acUpdate(deltaT)
    except Exception:
        st.log_error(APP, "acUpdate")
