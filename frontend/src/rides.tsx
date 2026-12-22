/** Jazda uruchamiana przez kursanta (z planu albo za zgodą instruktora) i zgłoszenia u instruktora. */
import { CarThumb } from "./cars";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Check,
  Clapperboard,
  ClipboardList,
  Flag,
  Gamepad2,
  Gauge,
  Hourglass,
  RotateCcw,
  Square,
  Target,
  X,
} from "lucide-react";
import { api, date, post, statusNames } from "./api";
import { carSettingsSummary, ExerciseForm } from "./content";
import { askText, Tip } from "./dialogs";
import { hasResult, RideResultView, TargetList, useRideResult } from "./goals";
import { LapTimes } from "./laprules";
import { ReferencePick } from "./references";
import type {
  Attempt,
  CarSettings,
  Conditions,
  Data,
  Lap,
  PlanItem,
} from "./types";
import { Badge, Button, Dialog, NO_RAIN, SKY_ONLY, weatherName } from "./ui";
import type { Page } from "./ui";
import { isoDay } from "./listing";
import { ScenarioSelect, SearchSelect } from "./picker";
import { PlanCalendar, QueueBar, soloItems } from "./training";
import type { QueueView } from "./training";

type Notify = (text: string, error?: boolean) => void;

export type RideRequest = {
  id: string;
  trainee_name: string;
  station_name: string;
  status: string;
  reason: string;
  created: number;
  car: string;
  track_name: string;
  layout: string;
  duration: number;
  conditions: Conditions;
  car_settings?: CarSettings | null;
};
type RideStation = {
  id: string;
  name: string;
  description: string;
  blocked: string;
  /** Czy deszczem da się sterować; sky_only = zmienia się samo niebo */
  rain: boolean;
  sky_only?: boolean;
  /** Co na tym stanowisku nie zadziała – zwykłymi słowami */
  notes: string[];
};
export type Ride = {
  stations: RideStation[];
  active: null | {
    id: string;
    status: string;
    mode: string;
    station_name: string;
    title: string;
  };
  requests: RideRequest[];
  /** Kolejka treningów na trwających zajęciach. */
  queue?: (QueueView & { class_id: string; title: string }) | null;
};

const requestNames: Record<string, string> = {
  pending: "Czeka na instruktora",
  approved: "Zatwierdzone",
  rejected: "Odrzucone",
  cancelled: "Wycofane",
  expired: "Wygasło",
};

function usePoll<T>(path: string, enabled: boolean, ms = 2000) {
  const [value, setValue] = useState<T | null>(null);
  const load = useCallback(
    () =>
      enabled
        ? api<T>(path)
            .then(setValue)
            .catch(() => {})
        : Promise.resolve(),
    [path, enabled],
  );
  useEffect(() => {
    void load();
    const timer = setInterval(load, ms);
    return () => clearInterval(timer);
  }, [load, ms]);
  return [value, load] as const;
}

export const useRide = (enabled: boolean) => usePoll<Ride>("/ride", enabled);

function StationPick({
  ride,
  value,
  onChange,
}: {
  ride: Ride;
  value: string;
  onChange: (id: string) => void;
}) {
  const notes = ride.stations.find((s) => s.id === value)?.notes ?? [];
  return (
    <>
      <SearchSelect
        label="Stanowisko, przy którym siedzisz"
        required
        placeholder="Wybierz wolne stanowisko"
        value={value}
        onChange={onChange}
        options={ride.stations.map((s) => ({
          value: s.id,
          label: s.name,
          detail: [s.blocked, s.description].filter(Boolean).join(" · "),
          disabled: !!s.blocked,
        }))}
      />
      {notes.length > 0 && (
        <div className="notice station-notes">
          <strong>Na tym stanowisku:</strong>
          <ul>
            {notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

const onlyFree = (ride: Ride) => {
  const free = ride.stations.filter((s) => !s.blocked);
  return free.length === 1 ? free[0].id : "";
};

/** „Rozpocznij jazdę” przy pozycji planu kursanta. */
export function StartPlanItem({
  item,
  ride,
  reload,
  notify,
  data,
}: {
  item: PlanItem;
  data: Data;
  ride: Ride | null;
  reload: () => Promise<void>;
  notify: Notify;
}) {
  const [open, setOpen] = useState(false),
    [station, setStation] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  if (!ride || ["skipped", "running"].includes(item.status)) return null;
  const again = ["passed", "done"].includes(item.status);
  if (item.mode === "multiplayer")
    return <span className="muted">Sesję grupową uruchamia instruktor</span>;
  const exercise = data.exercises.find((e) => e.id === item.exercise_id);
  const track = data.tracks.find((t) => t.id === exercise?.track_id);
  // Cel z ostatniej jazdy tym autem na tym torze, tak samo jak potem na nakładce w grze.
  const goal =
    data.attempts
      .filter(
        (a) =>
          a.next_goal &&
          a.scenario.track_id === track?.game_id &&
          a.scenario.layout === track?.layout &&
          a.scenario.car === exercise?.car,
      )
      .sort((a, b) => b.created - a.created)[0]?.next_goal || item.goal;
  return (
    <>
      <button
        className="button small"
        disabled={!!ride.active}
        title={ride.active ? "Najpierw zakończ trwającą jazdę" : undefined}
        onClick={() => {
          setError("");
          setStation(onlyFree(ride));
          setOpen(true);
        }}
      >
        {again ? <RotateCcw size={14} /> : <Flag size={14} />}
        {again ? "Powtórz" : "Rozpocznij jazdę"}
      </button>
      {open && (
        <Dialog
          title="Rozpocznij jazdę"
          subtitle={item.title}
          onClose={() => setOpen(false)}
        >
          {exercise && (
            <div className="with-car ride-car">
              <CarThumb car={exercise.car} large />
              <div>
                <strong>{data.carNames[exercise.car] ?? exercise.car}</strong>
                <span className="cell-sub">
                  {exercise.track_name} · {exercise.duration} min
                </span>
              </div>
            </div>
          )}
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setBusy(true);
              setError("");
              try {
                await post("/ride/plan", {
                  plan_item_id: item.id,
                  station_id: station,
                });
                await reload();
                setOpen(false);
                notify("Gra uruchomi się sama na wybranym stanowisku.");
              } catch (err) {
                setError((err as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            <div className="next-goal">
              <Target size={18} />
              <div>
                <small>Cel tej jazdy</small>
                <strong>{goal}</strong>
                <TargetList targets={item.targets} />
              </div>
            </div>
            <StationPick ride={ride} value={station} onChange={setStation} />
            {exercise && track && (
              <ReferencePick
                track={track.game_id}
                layout={track.layout}
                car={exercise.car}
                notify={notify}
              />
            )}
            <p className="muted">
              Auto, tor i warunki pochodzą ze scenariusza instruktora.
              Sterowanie i siłę zwrotną weźmiemy z Twoich ustawień.
            </p>
            {error && (
              <div className="notice error" role="alert">
                {error}
              </div>
            )}
            <div className="dialog-actions">
              <button
                type="button"
                className="button secondary"
                onClick={() => setOpen(false)}
              >
                Anuluj
              </button>
              <button className="button" disabled={busy || !station}>
                {busy ? "Uruchamianie…" : "Uruchom grę"}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </>
  );
}

/** Treningi kursanta: dzisiejsze na górze, pozostałe w kalendarzu. Każdy można uruchomić od razu. */
export function MyTrainings({
  data,
  ride,
  traineeId,
  reload,
  notify,
}: {
  data: Data;
  ride: Ride | null;
  traineeId: string;
  reload: () => Promise<void>;
  notify: Notify;
}) {
  const [day, setDay] = useState(() => isoDay(new Date()));
  const items = soloItems(data, traineeId);
  if (!items.length) return null;
  return (
    <section className="panel my-trainings">
      <div className="panel-heading">
        <h2>Moje treningi</h2>
        <span className="muted">
          Wybierz dzień w kalendarzu, żeby zobaczyć inne treningi
        </span>
      </div>
      <PlanCalendar
        data={data}
        items={items}
        day={day}
        onDay={setDay}
        action={(item) => (
          <StartPlanItem
            item={item}
            data={data}
            ride={ride}
            reload={reload}
            notify={notify}
          />
        )}
      />
    </section>
  );
}

/** Podsumowanie na ekranie stanowiska zaraz po zakończeniu jazdy. */
export function RideSummary({
  attempt,
  onAnalyse,
  onAgain,
  onClose,
}: {
  attempt: Attempt;
  onAnalyse: () => void;
  /** Ta sama sesja z planu jeszcze raz; szybki przejazd wymaga nowej zgody, więc go nie ma. */
  onAgain?: () => Promise<void>;
  onClose: () => void;
}) {
  const [laps, setLaps] = useState<Lap[]>([]),
    [busy, setBusy] = useState(false);
  // Ostatnie okrążenia dochodzą z gry jeszcze przez chwilę po jej zamknięciu.
  useEffect(() => {
    let current = true;
    api<Lap[]>(`/attempts/${attempt.id}/laps`)
      .then((l) => current && setLaps(l))
      .catch(() => {});
    return () => {
      current = false;
    };
  }, [attempt.id, attempt.sample_count, attempt.status]);
  const result = useRideResult(
    attempt.id,
    `${attempt.status}${attempt.next_goal ?? ""}${attempt.sample_count}`,
  );
  const full = laps.filter((l) => l.complete && !l.outlap);
  const counted = full.filter((l) => l.counted).length;
  return (
    <section className="panel ride-summary" aria-live="polite">
      <div className="panel-heading">
        <div className="with-car">
          <CarThumb car={attempt.scenario.car} large />
          <div>
            <span className="eyebrow">KONIEC JAZDY</span>
            <h2>{attempt.exercise_title}</h2>
            <span className="muted">
              {attempt.scenario.track.name}
              {attempt.note ? ` · ${attempt.note}` : ""}
            </span>
          </div>
        </div>
        <button
          className="icon-button"
          aria-label="Zamknij podsumowanie"
          onClick={onClose}
        >
          <X size={17} />
        </button>
      </div>
      <div className="ride-summary-body">
        <div>
          <small>Najlepsze okrążenie</small>
          <strong className="time-value">
            <LapTimes best={attempt.best} uncounted={attempt.void} />
          </strong>
        </div>
        <div>
          <small>Pełne okrążenia</small>
          <strong>{full.length}</strong>
        </div>
        <div>
          <small>Zaliczone</small>
          <strong>{counted}</strong>
        </div>
        <div className="ride-summary-actions">
          <Button disabled={attempt.sample_count <= 10} onClick={onAnalyse}>
            Zobacz analizę
          </Button>
          {onAgain && (
            <Button
              secondary
              disabled={busy}
              onClick={() => {
                setBusy(true);
                void onAgain().finally(() => setBusy(false));
              }}
            >
              <RotateCcw size={15} />
              Jedź jeszcze raz
            </Button>
          )}
        </div>
      </div>
      {hasResult(result) && <RideResultView result={result} />}
    </section>
  );
}

/** Pulpit kursanta: trwająca jazda, zgłoszenie szybkiego przejazdu i decyzje instruktora. */
export function TraineeRide({
  data,
  ride,
  reload,
  notify,
  onPage,
}: {
  data: Data;
  ride: Ride | null;
  reload: () => Promise<void>;
  notify: Notify;
  onPage: (p: Page) => void;
}) {
  const [open, setOpen] = useState(false),
    [station, setStation] = useState("");
  if (!ride) return null;
  const pending = ride.requests.some((r) => r.status === "pending");
  const chosen = ride.stations.find((s) => s.id === station);
  const run = (action: () => Promise<unknown>, done: string) =>
    action()
      .then(reload)
      .then(() => notify(done))
      .catch((e: Error) => notify(e.message, true));
  return (
    <section className="panel ride-panel">
      <div className="panel-heading">
        <div>
          <h2>
            {ride.active
              ? ride.active.title
              : "Siądź przy stanowisku i zacznij"}{" "}
            {!ride.active && (
              <Tip>
                Szybki przejazd to dowolne auto i tor poza planem. Wysyłasz
                prośbę, a gra uruchomi się sama, gdy instruktor się zgodzi.
              </Tip>
            )}
          </h2>
        </div>
        {!ride.active && (
          <Button
            disabled={pending}
            onClick={() => {
              setStation(onlyFree(ride));
              setOpen(true);
            }}
          >
            <Gauge size={16} />
            Poproś o szybki przejazd
          </Button>
        )}
      </div>
      <div className="ride-body">
        {ride.queue && (
          <QueueBar
            queue={ride.queue}
            onAction={(action) =>
              void run(
                () => post("/ride/queue", { action }),
                action === "start"
                  ? "Następny trening uruchamia się."
                  : action === "pause"
                    ? "Przerwa wstrzymana. Wróć, kiedy będziesz gotowy."
                    : "Odliczanie wznowione.",
              )
            }
          />
        )}
        {ride.active ? (
          <div className="ride-row">
            <Badge status={ride.active.status} />
            <span>{ride.active.station_name}</span>
            {ride.active.mode === "individual" ? (
              <button
                className="button secondary small"
                disabled={ride.active.status === "stopping"}
                onClick={() =>
                  void run(
                    () => post("/ride/stop"),
                    "Kończymy jazdę i zapisujemy dane.",
                  )
                }
              >
                <Square size={13} /> Zakończ jazdę
              </button>
            ) : (
              <span className="muted">Sesję grupową kończy instruktor</span>
            )}
          </div>
        ) : (
          <div className="ride-ways">
            <button
              type="button"
              className="way"
              onClick={() => onPage("plans")}
            >
              <ClipboardList size={18} />
              <span>
                <strong>Sesja z planu</strong>
                <small>Wybierasz ją w Planach i ruszasz od razu.</small>
              </span>
            </button>
            <button
              type="button"
              className="way"
              onClick={() => onPage("controls")}
            >
              <Gamepad2 size={18} />
              <span>
                <strong>Twoje sterowanie</strong>
                <small>
                  Siła kierownicy, pedały i przyciski – działają na każdym
                  stanowisku.
                </small>
              </span>
            </button>
            <button
              type="button"
              className="way"
              onClick={() => onPage("attempts")}
            >
              <Clapperboard size={18} />
              <span>
                <strong>Obejrzyj swoją jazdę</strong>
                <small>
                  Analiza zakrętów albo odtworzenie przejazdu w grze.
                </small>
              </span>
            </button>
          </div>
        )}
        {ride.requests.slice(0, 3).map((r) => (
          <div className="ride-row" key={r.id}>
            <Badge
              status={
                r.status === "rejected"
                  ? "failed"
                  : r.status === "approved"
                    ? "succeeded"
                    : r.status === "pending"
                      ? "queued"
                      : "skipped"
              }
              label={requestNames[r.status] ?? statusNames[r.status]}
            />
            <span>
              {r.track_name} · {data.carNames[r.car] ?? r.car} ·{" "}
              {r.station_name}
              <small>
                {date(r.created)}
                {r.reason ? ` · ${r.reason}` : ""}
              </small>
            </span>
            {r.status === "pending" && (
              <button
                className="text-button"
                onClick={() =>
                  void run(
                    () =>
                      api(`/ride/requests/${r.id}`, {
                        method: "DELETE",
                      }),
                    "Zgłoszenie wycofane.",
                  )
                }
              >
                Wycofaj
              </button>
            )}
          </div>
        ))}
      </div>
      {open && (
        <Dialog
          title="Szybki przejazd"
          subtitle="Instruktor zobaczy zgłoszenie i je zatwierdzi albo odrzuci."
          onClose={() => setOpen(false)}
        >
          <ExerciseForm
            data={data}
            quick
            onClose={() => setOpen(false)}
            submitLabel="Wyślij do instruktora"
            rainBlocked={
              chosen && !chosen.rain ? `${chosen.name}: ${NO_RAIN}` : ""
            }
            rainNote={chosen?.sky_only ? `${chosen.name}: ${SKY_ONLY}` : ""}
            extra={
              <StationPick ride={ride} value={station} onChange={setStation} />
            }
            onSubmit={async (body) => {
              await post("/ride/requests", {
                station_id: station,
                track_id: body.track_id,
                car: body.car,
                duration: body.duration,
                conditions: body.conditions,
                car_settings: body.car_settings,
              });
              await reload();
              setOpen(false);
              notify("Zgłoszenie wysłane do instruktora.");
            }}
          />
        </Dialog>
      )}
    </section>
  );
}

/** Instruktor zalogowany na stanowisku: scenariusz albo szybki przejazd od razu, bez prośby o zgodę. */
export function InstructorRide({
  data,
  ride,
  stationId,
  reload,
  notify,
}: {
  data: Data;
  ride: Ride | null;
  stationId: string;
  reload: () => Promise<void>;
  notify: Notify;
}) {
  const [quick, setQuick] = useState(false),
    [exercise, setExercise] = useState(""),
    [busy, setBusy] = useState(false);
  const here = ride?.stations.find((s) => s.id === stationId);
  if (!ride || !here) return null;
  const scenarios = data.exercises.filter((e) => !e.archived);
  const start = async (action: () => Promise<unknown>, done: string) => {
    setBusy(true);
    try {
      await action();
      await reload();
      notify(done);
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="panel ride-panel">
      <div className="panel-heading">
        <div>
          <h2>{ride.active ? ride.active.title : "Jazda instruktora"}</h2>
          <span className="muted">
            Okrążenia zapisują się na Twoim koncie, poza rankingiem kursantów. W
            panelu udostępnisz je wybranym osobom.
          </span>
        </div>
        {!ride.active && (
          <Button
            secondary
            disabled={!!here.blocked}
            onClick={() => setQuick(true)}
          >
            <Gauge size={16} />
            Szybki przejazd
          </Button>
        )}
      </div>
      <div className="ride-body">
        {ride.active ? (
          <div className="ride-row">
            <Badge status={ride.active.status} />
            <span>{ride.active.station_name}</span>
            <button
              className="button secondary small"
              disabled={busy || ride.active.status === "stopping"}
              onClick={() =>
                void start(
                  () => post("/ride/stop"),
                  "Kończymy jazdę i zapisujemy dane.",
                )
              }
            >
              <Square size={13} /> Zakończ jazdę
            </button>
          </div>
        ) : (
          <>
            {here.blocked && (
              <div className="notice warning">
                Stanowisko jest teraz niedostępne: {here.blocked}.
              </div>
            )}
            {here.notes.length > 0 && (
              <div className="notice station-notes">
                <ul>
                  {here.notes.map((n) => (
                    <li key={n}>{n}</li>
                  ))}
                </ul>
              </div>
            )}
            <form
              className="instructor-start"
              onSubmit={(e) => {
                e.preventDefault();
                void start(
                  () =>
                    post("/ride/now", {
                      exercise_id: exercise,
                      station_id: stationId,
                    }),
                  "Gra uruchomi się sama.",
                );
              }}
            >
              <ScenarioSelect
                data={data}
                exercises={scenarios}
                required
                value={exercise}
                onChange={setExercise}
              />
              <button
                className="button"
                disabled={busy || !exercise || !!here.blocked}
              >
                <Flag size={15} />
                Uruchom grę
              </button>
            </form>
          </>
        )}
      </div>
      {quick && (
        <Dialog title="Szybki przejazd" onClose={() => setQuick(false)}>
          <ExerciseForm
            data={data}
            quick
            onClose={() => setQuick(false)}
            submitLabel="Uruchom grę"
            rainBlocked={here.rain ? "" : `${here.name}: ${NO_RAIN}`}
            rainNote={here.sky_only ? `${here.name}: ${SKY_ONLY}` : ""}
            onSubmit={async (body) => {
              await post("/ride/quick", {
                station_id: stationId,
                track_id: body.track_id,
                car: body.car,
                duration: body.duration,
                conditions: body.conditions,
                car_settings: body.car_settings,
              });
              await reload();
              setQuick(false);
              notify("Gra uruchomi się sama.");
            }}
          />
        </Dialog>
      )}
    </section>
  );
}

/** Krótki sygnał dźwiękowy nowego zgłoszenia (przeglądarka może go zablokować przed pierwszym kliknięciem). */
export function chime() {
  try {
    const context = new AudioContext();
    const tone = context.createOscillator(),
      volume = context.createGain();
    tone.frequency.value = 880;
    volume.gain.setValueAtTime(0.08, context.currentTime);
    volume.gain.exponentialRampToValueAtTime(0.001, context.currentTime + 0.5);
    tone.connect(volume).connect(context.destination);
    tone.start();
    tone.stop(context.currentTime + 0.5);
    tone.onended = () => void context.close();
  } catch {
    /* bez dźwięku zostaje baner */
  }
}

/** Zgłoszenia kursantów – baner na każdej stronie panelu instruktora. */
export function RideRequests({
  carNames,
  refresh,
  notify,
}: {
  carNames: Record<string, string>;
  refresh: () => Promise<void>;
  notify: Notify;
}) {
  const [rows, load] = usePoll<RideRequest[]>("/ride/requests", true);
  const [busy, setBusy] = useState("");
  const seen = useRef(new Set<string>());
  const count = rows?.length ?? 0;
  useEffect(() => {
    if (!rows) return;
    if (rows.some((r) => !seen.current.has(r.id))) chime();
    seen.current = new Set(rows.map((r) => r.id));
  }, [rows]);
  useEffect(() => {
    const title = document.title.replace(/^\(\d+\) /, "");
    document.title = count ? `(${count}) ${title}` : title;
    return () => {
      document.title = title;
    };
  }, [count]);
  async function decide(r: RideRequest, approve: boolean) {
    let reason: string | null = "";
    if (!approve) {
      reason = await askText({
        title: "Odrzuć prośbę o przejazd",
        text: `${r.trainee_name}: ${r.track_name}, ${carNames[r.car] ?? r.car}. Powód zobaczy na swoim pulpicie.`,
        confirm: "Odrzuć prośbę",
        input: {
          label: "Powód dla kursanta (opcjonalnie)",
          suggestions: [
            "Stanowisko jest potrzebne na zajęcia",
            "Najpierw sesja z planu",
            "Wybierz inne auto lub tor",
          ],
        },
      });
      if (reason === null) return;
    }
    setBusy(r.id);
    try {
      await post(
        `/ride/requests/${r.id}/${approve ? "approve" : "reject"}`,
        approve ? {} : { reason },
      );
      notify(
        approve
          ? `Zatwierdzono – gra uruchomi się na: ${r.station_name}.`
          : "Zgłoszenie odrzucone.",
      );
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy("");
      await Promise.all([load(), refresh()]);
    }
  }
  if (!rows?.length) return null;
  return (
    <section className="panel ride-requests" aria-live="polite">
      {rows.map((r) => (
        <div className="ride-row" key={r.id}>
          <Hourglass size={18} />
          <CarThumb car={r.car} />
          <span>
            <strong>{r.trainee_name}</strong> prosi o szybki przejazd na
            stanowisku <strong>{r.station_name}</strong>
            <small>
              {r.track_name}
              {r.layout ? ` (${r.layout})` : ""} · {carNames[r.car] ?? r.car} ·{" "}
              {r.duration} min · {weatherName(r.conditions.weather)}
              {r.conditions.rain
                ? ` · deszcz ${Math.round(r.conditions.rain * 100)}%`
                : ""}{" "}
              · {r.conditions.time} · powietrze {r.conditions.air_temp}°C, tor{" "}
              {r.conditions.road_temp}°C · przyczepność{" "}
              {Math.round(r.conditions.grip * 100)}%
              {r.car_settings ? ` · ${carSettingsSummary(r.car_settings)}` : ""}
            </small>
          </span>
          <button
            className="button small"
            disabled={!!busy}
            onClick={() => void decide(r, true)}
          >
            <Check size={14} /> Zatwierdź
          </button>
          <button
            className="button secondary small"
            disabled={!!busy}
            onClick={() => void decide(r, false)}
          >
            <X size={14} /> Odrzuć
          </button>
        </div>
      ))}
    </section>
  );
}
