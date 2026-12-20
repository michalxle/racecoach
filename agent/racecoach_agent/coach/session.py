"""Sesja trenera na stanowisku: z kolejnych odczytów gry liczy okrążenia, deltę i wskazówki.

Wynikiem są: stan dla nakładek (odświeżany przy każdym odczycie) oraz zdarzenia okrążeń
wysyłane do centrali (czas, ważność, wyjazdy, wskazówki, przebieg ważnego okrążenia).
Wzorzec do delty: wzorzec ćwiczenia → rekord kursanta → najlepsze okrążenie sesji.
Wzorzec instruktora (ćwiczenia) jest stały przez całą sesję – szybsze okrążenie kursanta go nie
zastępuje (audyt A10). Rekord osobisty i najlepsze w sesji są celami adaptacyjnymi: szybsze ważne
okrążenie staje się nowym celem z etykietą „najlepsze w sesji”, a zmiana trafia do wskazówek okrążenia.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import replace

from .coach import SOURCE_LABEL, Coach
from .drill import DrillTracker
from .laps import LapEvent, LapTracker
from .race import QUALIFY, RACE, STAGES, CutWatch, StopWatch
from .snapshot import AC_LIVE, AC_PAUSE, AcSnapshot
from .targets import check
from .trace import LapRecorder, Trace, build_trace

log = logging.getLogger("racecoach.coach")


class LiveSession:
    def __init__(self, attempt_id, *, reference=None, info=None, race_laps=None, pb_ms=None, grid_start=False, lap_rules=None,
                 pit_time_s=0, targets=None, drill=None, track_length=0, required_stop=False, server=False):
        self.attempt_id = attempt_id
        self.info = dict(info or {})
        self.race_laps = race_laps
        # Wyścig na sygnał: liczą się tylko okrążenia rozpoczęte po sygnale (czas ścienny race_go).
        self.grid_start = bool(grid_start and race_laps)
        self.race_go = None
        # Etapy w sesji serwera gry (rozgrzewka, kwalifikacje, wyścig); w jeździe bez serwera gra ma tylko trening.
        self.server = bool(server)
        self.required_stop = bool(required_stop and race_laps)
        self.cuts, self.stops = CutWatch(), StopWatch()
        self.race_events, self.notices = [], []
        self.game_penalty = None    # kara nałożona przez samą grę (events.penalty)
        self.session_type, self.time_left_ms = None, None
        self._race_seen = None
        self._minute_said = self._last_lap_said = False
        self.lap_started_at = time.time()
        self._last_completed = None
        self._segment = None
        self.incidents = []
        self.tracker = LapTracker(lap_rules)
        # Pit stop w wyścigu: gra się przeładowuje i liczy okrążenie od nowa, więc jego początek pamiętamy tutaj.
        self.pit_time_ms = int(round((pit_time_s or 0) * 1000)) if race_laps else 0
        self._carry = None
        self._crossing_ms = 0
        self.recorder = LapRecorder()
        ref, source = None, "session"
        if reference and reference.get("trace"):
            try:
                ref, source = Trace.from_dict(reference["trace"]), reference.get("source", "pb")
            except (KeyError, TypeError, ValueError) as exc:
                log.warning("Nieczytelny przebieg wzorcowy: %s", exc)
        self.coach = Coach(ref, source)
        self.reference_id = 1 if ref else 0
        # Wzorzec z początku jazdy: kryterium „strata do wzorca” i podsumowanie nie mogą gonić własnego najlepszego okrążenia.
        self.start_reference = (ref, source) if ref else None
        self.targets = list(targets or [])
        self.target_laps, self.traces, self.contacts = [], [], 0
        self.drill = DrillTracker(drill, ref, track_length) if drill else None
        self._spline = None
        self.lock = threading.Lock()
        self.events = []
        self.session_best = None
        self.session_void = None     # najszybsze niezaliczone okrążenie: {"time_ms", "reason"}
        self.pb_ms = pb_ms
        self.last_ms, self.last_valid, self.last_reason = None, True, ""
        self.tips = None
        self.message = None
        self.offtracks = 0
        self.live = {}
        self.state = "launching"
        self.finished = False
        self.race_count = 0  # okrążenia wyścigu: bez wyjazdu z boksu na starcie, z pit stopami
        # Odcinki jazdy (stinty): nowy po pit stopie albo zmianie opon/ABS/TC w trakcie sesji. Okrążenie,
        # w którym coś się zmieniło, jest „mieszane” – analiza nie porównuje go jak zwykłego.
        self.stint = 1
        self.lap_mixed = False
        self.car = {}
        self._car_key = None

    # ------------------------------------------------------------------ odczyty gry
    def process(self, snap: AcSnapshot):
        if snap.status == AC_PAUSE:
            self.state = "paused"
            return
        if snap.status != AC_LIVE:
            return
        self.recorder.add(snap)
        now = time.time()
        if self._last_completed is not None and (snap.completed_laps < self._last_completed or snap.segment != self._segment):
            # Nowa sesja w grze (np. start wyścigu na serwerze), także bez ukończonego okrążenia rozgrzewki:
            # okrążenie zaczyna się teraz.
            self.lap_started_at = now
            if self.grid_start and self.race_go is None and snap.session_type == RACE:
                # Serwer sam przeszedł do wyścigu (np. skończył się czas kwalifikacji): to jest start.
                with self.lock:
                    self.race_go = now
        self._watch_stage(snap, now)
        self._last_completed = snap.completed_laps
        self._segment = snap.segment
        if self.drill:
            self._drill(snap)
        laps, offtracks = self.tracker.update(snap)
        laps = self._merge_pit(snap, laps)
        self.offtracks += offtracks
        if offtracks:
            # Wyjazd poza tor z miejscem na mapie – do omówienia po sesji.
            with self.lock:
                self.incidents.append({"kind": "offtrack", "lap_no": self.tracker.lap_no + 1, "progress": round(min(1, max(0, snap.spline)), 4),
                                       "x": round(snap.x, 2), "z": round(snap.z, 2), "speed": round(snap.speed_kmh, 1), "other": ""})
        for lap in laps:
            self._on_lap(lap, snap, started=self.lap_started_at)
            self.lap_started_at = now
        fast = not (snap.in_pit or snap.in_pit_lane or self.tracker.lap_from_pit)
        delta = self.coach.delta(snap.spline, snap.current_ms) if fast else None
        self._watch_race(snap, delta)
        with self.lock:
            self.state = "in_pit" if snap.in_pit or snap.in_pit_lane else "on_track"
            self.live = {"laps": snap.completed_laps, "lap_no": self.tracker.lap_no, "current_ms": snap.current_ms,
                         "delta_ms": delta, "spline": round(snap.spline, 5), "speed_kmh": round(snap.speed_kmh, 1),
                         "gear": snap.gear_display, "gas": round(snap.gas, 2), "brake": round(snap.brake, 2),
                         "x": round(snap.x, 2), "z": round(snap.z, 2),
                         "vx": None if snap.vx is None else round(snap.vx, 2),
                         "vz": None if snap.vz is None else round(snap.vz, 2),
                         "tyres_out": snap.tyres_out, "t": int(time.monotonic() * 1000)}

    # ------------------------------------------------------------------ etapy i przewinienia
    def _watch_stage(self, snap, now):
        before, self.session_type, self.time_left_ms = self.session_type, snap.session_type, snap.time_left_ms
        if not (self.server and self.grid_start):
            return
        if snap.session_type == RACE and self.race_go is None:
            # Gra wczytała się dopiero w trakcie wyścigu. Chwila zwłoki odsiewa pamięć po poprzedniej grze.
            self._race_seen = self._race_seen or now
            if now - self._race_seen >= 2:
                with self.lock:
                    self.race_go = self.lap_started_at = self._race_seen
        elif snap.session_type != RACE:
            self._race_seen = None
        if before not in (None, snap.session_type) and snap.session_type in (QUALIFY, RACE):
            self.notices.append(STAGES[snap.session_type])
        if snap.session_type == QUALIFY and not self._minute_said and snap.time_left_ms and 0 < snap.time_left_ms <= 60000 and snap.current_ms > 0:
            self._minute_said = True
            self.notices.append("qualify_minute")

    @property
    def racing(self):
        """Czy bieżące okrążenie jest okrążeniem wyścigu."""
        if not self.race_laps or self.finished:
            return False
        if self.grid_start:
            return self._race_lap(self.lap_started_at)
        return not self.tracker.outlap or self._carry is not None or bool(self._crossing_ms)

    @property
    def stage(self):
        """practice, qualify, race albo None, gdy jazda nie jest wyścigiem."""
        if not self.race_laps:
            return None
        if not self.grid_start or (self.race_go is not None and self.race_go <= time.time()):
            return "race"
        return "qualify" if self.server and self.session_type == QUALIFY else "practice"

    def _watch_race(self, snap, delta):
        racing = self.racing
        self.stops.update(snap, racing)
        cut = self.cuts.update(snap, delta, self.tracker.lap_no, racing)
        if cut:
            self.add_race_event("cut", **cut)
        if racing and self.race_laps > 1 and self.race_count == self.race_laps - 1 and not self._last_lap_said:
            self._last_lap_said = True
            self.notices.append("last_lap")

    def add_race_event(self, kind, **data):
        with self.lock:
            self.race_events.append({"kind": kind, "lap": self.race_count + 1, **data})

    def take_race_events(self):
        with self.lock:
            out, self.race_events = self.race_events, []
        return out

    def take_notices(self):
        out, self.notices = self.notices, []
        return out

    def _drill(self, snap):
        """Ćwiczenie zakrętu: próba od wjazdu do wyjazdu z odcinka, ocena od razu we wskazówkach."""
        before, self._spline = self._spline, snap.spline
        if before is not None and .004 < before - snap.spline < .9:
            self.tracker.note("drill")                # auto wróciło przed zakręt
        rep = self.drill.update(snap, time.monotonic() * 1000)
        if rep is None:
            return
        grade = f"ocena {rep['score']} z 5. " if rep["score"] else ""
        with self.lock:
            self.tips = {"lap_no": rep["n"], "drill": rep, "summary": f"Próba {rep['n']}: {grade}{rep['text']}", "lines": [], "valid": True,
                         "delta_ms": rep["delta_ms"], "vs": self.coach.label if self.drill.fixed else "najlepsza próba"}

    def target_state(self):
        """Kryteria zaliczenia sesji z planu: co już jest spełnione."""
        ref = self.start_reference
        return check(self.targets, self.target_laps, self.offtracks, self.contacts, ref[0].time_ms if ref else None)

    def ride_summary(self):
        """Podsumowanie po jeździe: zakręty z największą stratą i cel na następną jazdę (działa bez połączenia z centralą)."""
        if self.drill:
            reps = self.drill.reps
            weak = [r["text"] for r in reps[-5:] if r["score"] and r["score"] < 5]
            goal = f"{self.drill.name}: {weak[-1] if weak else 'powtórz to samo na pełnym okrążeniu.'}" if reps else None
            return {"laps": len(self.traces), "vs": "", "corners": [], "goal": goal, "drill": self.drill.summary()}
        if self.start_reference:
            coach, laps = Coach(*self.start_reference), [t for _, t in self.traces]
        else:
            best = min((t for valid, t in self.traces if valid), key=lambda t: t.time_ms, default=None)
            coach, laps = Coach(best, "session"), [t for _, t in self.traces if t is not best]
        corners = coach.ride_summary(laps)
        if corners:
            goal = corners[0]["goal"]
        elif not self.traces:
            goal = "Przejedź trzy pełne okrążenia bez wyjazdu poza tor."
        else:
            goal = "Powtórz to tempo: trzy okrążenia w granicach 0,5 s."
        return {"laps": len(self.traces), "vs": coach.label if coach.ref else "", "corners": corners, "goal": goal}

    # ------------------------------------------------------------------ pit stop w wyścigu
    def pit_service_begin(self):
        """Tuż przed przeładowaniem gry w boksie: czas przejechany na tym okrążeniu nie może przepaść."""
        if not self.race_laps:
            return
        if self.racing:
            self.stops.mark()
        with self.lock:
            self._carry = {"ms": (self._carry or {}).get("ms", 0) + int(self.live.get("current_ms") or 0), "ready": False,
                           "stops": (self._carry or {}).get("stops", 0) + 1, "spline": None}

    def pit_service_end(self):
        with self.lock:
            if self._carry is not None:
                self._carry["ready"] = True

    def _merge_pit(self, snap, laps):
        """Okrążenie z pit stopem = część sprzed postoju + stały czas postoju + część po postoju."""
        carry = self._carry
        if carry is not None and carry["ready"]:
            extra = carry["ms"] + carry["stops"] * self.pit_time_ms
            previous, carry["spline"] = carry["spline"], snap.spline
            if laps:
                self._carry = None
                return [replace(laps[0], time_ms=laps[0].time_ms + extra, outlap=False), *laps[1:]]
            if previous is not None and previous > .8 and snap.spline < .2:
                # Boks przed linią startu: gra nie liczy tego przejazdu przez linię jako okrążenia, a w wyścigu się liczy.
                self._carry, self._crossing_ms = None, max(1, snap.current_ms)
                self.tracker.lap_no += 1
                return [LapEvent(self.tracker.lap_no, max(1, extra + snap.current_ms), False, 0, "boks", False, {"pit": True})]
        elif laps and self._crossing_ms:
            crossing, self._crossing_ms = self._crossing_ms, 0
            return [replace(laps[0], time_ms=max(1, laps[0].time_ms - crossing), outlap=False), *laps[1:]]
        return laps

    def note_contacts(self, incidents):
        """Kontakty i tarki wpływają na zaliczenie okrążenia według zasad instruktora."""
        for incident in incidents:
            kind = {"contact_wall": "wall", "contact_car": "car", "kerb": "kerb"}.get(incident.get("kind"))
            if kind:
                self.tracker.note(kind)
                self.contacts += kind != "kerb"

    def arm_race(self, go_at):
        """Sygnał startu (czas ścienny agenta): okrążenia rozpoczęte od tej chwili są okrążeniami wyścigu."""
        with self.lock:
            if self.race_go is not None and self.session_type == RACE:
                return      # gra już przeszła do wyścigu; późniejsza chwila z centrali unieważniłaby pierwsze okrążenie
            self.race_go = go_at

    def update_car(self, car):
        """Odczyt mieszanki i poziomów ABS/TC; zmiana w trakcie jazdy zaczyna nowy odcinek."""
        key = (car.get("compound") or "", car.get("abs"), car.get("tc"))
        with self.lock:
            known = key[0] and None not in key[1:]
            if known and self._car_key is not None and key != self._car_key:
                self._new_stint()
            if known:
                self._car_key = key
            self.car = dict(car)

    def mark_change(self):
        """Zmiana bez śladu w odczycie mieszanki/asyst (np. postój w boksie: paliwo, naprawa)."""
        with self.lock:
            self._new_stint()

    def _new_stint(self):
        # Kilka zmian w jednym okrążeniu (postój i nowe opony) to jeden nowy odcinek.
        if not self.lap_mixed:
            self.stint += 1
        self.lap_mixed = True

    def take_incidents(self):
        with self.lock:
            out, self.incidents = self.incidents, []
        return out

    def _on_lap(self, lap, snap, started=None):
        trace = build_trace(self.recorder.take_finished(), lap.time_ms)
        analysis = self.coach.analyse(trace, lap.valid) if trace is not None else None
        skip = lap.outlap or lap.reason in ("boks", "ćwiczenie zakrętu")
        if trace is not None and not skip:
            self.traces.append((lap.valid, trace))
        with self.lock:
            self.target_laps.append({"time_ms": lap.time_ms, "valid": lap.valid, "skip": skip})
        if lap.outlap:
            # Wyjazd z boksu: wolne z założenia – bez porównania z wzorcem i bez „wyjazdu poza tor”.
            analysis = {"summary": "Okrążenie wyjazdowe z boksu – bez porównania z wzorcem.", "lines": [],
                        "delta_ms": None, "vs": self.coach.label if self.coach.ref else ""}
        elif trace is None and lap.valid:
            # Za mało danych: bez pozornie dokładnych zaleceń i bez zmiany wzorca (audyt A11).
            analysis = {"summary": "Za mało danych z tego okrążenia, żeby porównać je z wzorcem.", "lines": [],
                        "delta_ms": None, "vs": self.coach.label if self.coach.ref else "", "insufficient": True}
        if lap.valid and (self.session_best is None or lap.time_ms < self.session_best):
            self.session_best = lap.time_ms
        if not lap.valid and lap.reason != "boks" and (self.session_void is None or lap.time_ms < self.session_void["time_ms"]):
            self.session_void = {"time_ms": lap.time_ms, "reason": lap.reason}
        if lap.valid and (self.pb_ms is None or lap.time_ms < self.pb_ms):
            self.pb_ms = lap.time_ms
        if (trace is not None and lap.valid and self.coach.source not in ("exercise", "shared")
                and self.coach.better_than_reference(lap.time_ms)):
            previous = self.coach.label if self.coach.ref is not None else None
            self.coach.set_reference(trace, "session")
            self.reference_id += 1
            if analysis is not None and previous and previous != self.coach.label:
                note = f"Nowy cel delty: {self.coach.label} (wcześniej: {previous})."
                analysis = {**analysis, "ref_change": note, "summary": f"{analysis.get('summary', '')} {note}".strip()}
        race_lap = self._race_lap(started) if self.grid_start else None
        counts = race_lap if self.grid_start else not lap.outlap
        if self.race_laps and counts and self.stops.take_lap():
            lap = replace(lap, facts={**lap.facts, "stop": True})
        stage = None if not self.race_laps else "race" if counts else "qualify" if self.server and self.session_type == QUALIFY else "practice"
        event = {"lap_no": lap.lap_no, "lap": max(0, (self.tracker._completed or 1) - 1 + (snap.lap_offset if snap is not None else 0)), "time_ms": lap.time_ms,
                 "valid": lap.valid, "offtracks": lap.offtracks, "reason": lap.reason, "outlap": lap.outlap,
                 "race_lap": race_lap, "stage": stage,
                 "tips": analysis or {}, "facts": lap.facts,
                 # Przebieg także niezaliczonego okrążenia: po zmianie zasad może się okazać rekordem.
                 "trace": trace.to_dict() if trace is not None and lap.reason != "boks" else None}
        with self.lock:
            event.update(stint=self.stint, mixed=self.lap_mixed, car=dict(self.car) or None)
            self.lap_mixed = False
            self.last_ms, self.last_valid, self.last_reason = lap.time_ms, lap.valid, lap.reason
            if analysis and not self.drill:
                # Flagi okrążenia dla komunikatu głosowego (voice.lap_phrase).
                self.tips = {"lap_no": lap.lap_no, **analysis, "valid": lap.valid, "outlap": lap.outlap,
                             "reason": lap.reason, "time_ms": lap.time_ms}
            self.events.append(event)
            if counts:
                self.race_count += 1
            if self.race_laps and self.race_count >= self.race_laps:
                self.finished = True

    def _race_lap(self, started):
        # Sekunda tolerancji na opóźnienie polecenia; okrążenie bez znanego początku się nie liczy.
        return self.race_go is not None and started is not None and started >= self.race_go - 1.0

    # ------------------------------------------------------------------ dla agenta i nakładek
    def take_events(self):
        with self.lock:
            events, self.events = self.events, []
        return events

    def set_message(self, text):
        with self.lock:
            self.message = {"id": time.time(), "text": text}

    def reference(self):
        ref = self.coach.ref
        if ref is None:
            return None
        data = ref.to_dict()
        return {"id": self.reference_id, "label": self.coach.label, **data}

    def summary(self):
        """Krótki stan do panelu instruktora (w sygnale życia agenta)."""
        with self.lock:
            return {"state": self.state, "lap_no": self.tracker.lap_no, "current_ms": self.live.get("current_ms"),
                    "delta_ms": self.live.get("delta_ms"), "last_ms": self.last_ms, "last_valid": self.last_valid,
                    "best_ms": self.session_best, "void": self.session_void, "pb_ms": self.pb_ms, "offtracks": self.offtracks,
                    "ref_label": self.coach.label if self.coach.ref else None, "tips": self.tips,
                    "targets": self.target_state(), "race_laps": self.race_laps, "finished": self.finished, "stint": self.stint}

    def overlay_state(self):
        with self.lock:
            return {"active": True, "state": self.state, "session": self.info,
                    "live": {**self.live, "last_ms": self.last_ms, "last_valid": self.last_valid,
                             "best_ms": self.session_best, "void": self.session_void, "last_reason": self.last_reason},
                    "pb_ms": self.pb_ms, "offtracks": self.offtracks, "targets": self.target_state(),
                    "ref": {"id": self.reference_id, "label": SOURCE_LABEL.get(self.coach.source, "")} if self.coach.ref else None,
                    "tips": self.tips, "message": self.message,
                    "race": self._race_state() if self.race_laps else None}

    def _race_state(self):
        state = {"laps": self.race_laps, "done": self.finished, "count": self.race_count, "stage": self.stage}
        if self.required_stop:
            state["stop"] = self.stops.done
        if self.game_penalty:
            state["game_penalty"] = self.game_penalty
        if state["stage"] == "qualify" and self.time_left_ms is not None:
            state["left_s"] = max(0, round(self.time_left_ms / 1000))
        if self.grid_start:
            go_in = None if self.race_go is None else self.race_go - time.time()
            state.update(waiting=self.race_go is None, go_in=round(go_in, 1) if go_in is not None and go_in > 0 else None)
        return state
