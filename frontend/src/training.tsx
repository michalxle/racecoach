/** Treningi osób: kalendarz planu, wybór treningu (z planu, scenariusz albo szybki przejazd), kolejka na zajęciach i odliczanie przerwy. */
import { CarThumb } from "./cars";
import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import {
  ArrowDown,
  ArrowUp,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Pause,
  Play,
  Plus,
  RotateCcw,
  SkipForward,
  Square,
  X,
} from "lucide-react";
import { statusNames } from "./api";
import { ExerciseForm } from "./content";
import {
  clock,
  dayMarks,
  isoDay,
  itemsOn,
  monthGrid,
  OPEN_STATUSES,
  planForDay,
} from "./listing";
import { ScenarioSelect } from "./picker";
import type { Data, Exercise, PlanItem } from "./types";
import { Badge, Dialog } from "./ui";

/** Trening do zapisu w centrali: dokładnie jedno pole. */
export type TrainingInput =
  | { plan_item_id: string }
  | { exercise_id: string }
  | { quick: QuickTraining };
export type QuickTraining = {
  track_id: string;
  car: string;
  duration: number;
  title: string;
  conditions: Record<string, unknown>;
  car_settings: unknown;
};
/** Wiersz listy treningów: z centrali (kolejka zajęć) albo przygotowywany w formularzu. */
export type TrainingRow = {
  id: string | null;
  status: string;
  source: "plan" | "scenario" | "quick";
  title: string;
  track: string;
  car: string;
  duration: number;
  blocked: string;
  plan_item_id?: string | null;
  exercise_id?: string | null;
  scheduled?: string | null;
  item_status?: string | null;
  quick?: QuickTraining | null;
};
export type QueueView = {
  auto: boolean;
  items: TrainingRow[];
  state: "idle" | "running" | "break" | "paused" | "stopped";
  left_s: number | null;
  note: string;
};

const MONTHS = [
  "styczeń",
  "luty",
  "marzec",
  "kwiecień",
  "maj",
  "czerwiec",
  "lipiec",
  "sierpień",
  "wrzesień",
  "październik",
  "listopad",
  "grudzień",
];
const WEEKDAYS = ["Pn", "Wt", "Śr", "Cz", "Pt", "So", "Nd"];
export const rowNames: Record<string, string> = {
  waiting: "Czeka",
  running: "W trakcie",
  done: "Przejechany",
  cut: "Przerwany przed czasem",
  failed: "Przerwany awarią",
  skipped: "Pominięty",
};
const rowBadge: Record<string, string> = {
  waiting: "planned",
  running: "running",
  done: "completed",
  cut: "repeat",
  failed: "failed",
  skipped: "skipped",
};

export const dayLabel = (day: string) =>
  new Date(`${day}T12:00`).toLocaleDateString("pl-PL", {
    weekday: "long",
    day: "numeric",
    month: "long",
  });

/** Treningi z planu kursanta, które da się przejechać samemu (bez sesji grupowych). */
export const soloItems = (data: Data, traineeId: string) =>
  data.plans
    .filter((p) => p.trainee_id === traineeId)
    .flatMap((p) => p.items)
    .filter((i) => i.mode !== "multiplayer");

export function input(row: TrainingRow): TrainingInput {
  if (row.source === "quick" && row.quick) return { quick: row.quick };
  if (row.source === "plan" && row.plan_item_id)
    return { plan_item_id: row.plan_item_id };
  return { exercise_id: row.exercise_id! };
}

export function fromItem(item: PlanItem, data: Data): TrainingRow {
  const e = data.exercises.find((x) => x.id === item.exercise_id);
  return {
    id: null,
    status: "waiting",
    source: "plan",
    title: item.title,
    track: e?.track_name ?? "",
    car: e?.car ?? "",
    duration: e?.duration ?? 0,
    blocked: itemBlock(item, e),
    plan_item_id: item.id,
    scheduled: item.scheduled,
    item_status: item.status,
  };
}

const fromExercise = (e: Exercise): TrainingRow => ({
  id: null,
  status: "waiting",
  source: "scenario",
  title: e.title,
  track: e.track_name,
  car: e.car,
  duration: e.duration,
  blocked: "",
  exercise_id: e.id,
});

/** Powód, dla którego treningu z planu nie da się teraz przejechać. */
export function itemBlock(item: PlanItem, e?: Exercise) {
  if (item.status === "running") return "Ten trening właśnie trwa";
  if (item.status === "skipped") return "Pominięty w planie";
  if (!e) return "Scenariusza już nie ma";
  if (e.archived) return "Scenariusz jest w archiwum – popraw pozycję planu";
  return "";
}

/** Podpowiedź na dzień zajęć (to samo liczy centrala, dopóki nikt nie zmieni listy). */
export const suggestion = (data: Data, traineeId: string, day: string) =>
  planForDay(soloItems(data, traineeId), day)
    .map((i) => fromItem(i, data))
    .filter((r) => !r.blocked);

const rowDetail = (r: TrainingRow, data: Data) =>
  [
    r.source === "quick"
      ? "szybki przejazd"
      : r.source === "scenario"
        ? "scenariusz"
        : r.scheduled
          ? `plan, ${dayLabel(r.scheduled)}`
          : "plan, bez terminu",
    r.track,
    r.car && (data.carNames[r.car] ?? r.car),
    r.duration ? `${r.duration} min` : "",
  ]
    .filter(Boolean)
    .join(" · ");

/** Miniaturowy kalendarz z listą treningów wybranego dnia i treningami bez terminu. */
export function PlanCalendar({
  data,
  items,
  day,
  onDay,
  action,
}: {
  data: Data;
  items: PlanItem[];
  day: string;
  onDay: (day: string) => void;
  /** Przycisk przy treningu (wybór, start…). */
  action: (item: PlanItem) => ReactNode;
}) {
  const [month, setMonth] = useState(() => {
    const d = new Date(`${day}T12:00`);
    return { year: d.getFullYear(), month: d.getMonth() };
  });
  const marks = useMemo(() => dayMarks(items), [items]);
  const today = isoDay(new Date());
  const cells = monthGrid(month.year, month.month);
  const shift = (by: number) => {
    const d = new Date(month.year, month.month + by, 1);
    setMonth({ year: d.getFullYear(), month: d.getMonth() });
  };
  const list = itemsOn(items, day);
  const loose = itemsOn(items, null);
  const row = (i: PlanItem) => {
    const e = data.exercises.find((x) => x.id === i.exercise_id);
    return (
      <li
        key={i.id}
        className={OPEN_STATUSES.includes(i.status) ? "" : "closed"}
      >
        {e && <CarThumb car={e.car} />}
        <div>
          <strong>{i.title}</strong>
          <small>
            {[
              e?.track_name,
              e && (data.carNames[e.car] ?? e.car),
              e && `${e.duration} min`,
            ]
              .filter(Boolean)
              .join(" · ")}
            {i.last_ride
              ? ` · ostatnio ${new Date(i.last_ride * 1000).toLocaleDateString("pl-PL")}`
              : ""}
          </small>
        </div>
        <Badge status={i.status} />
        {action(i)}
      </li>
    );
  };
  return (
    <div className="plan-calendar">
      <div
        className="mini-calendar"
        role="group"
        aria-label="Kalendarz treningów"
      >
        <div className="mc-head">
          <button
            type="button"
            className="icon-button"
            aria-label="Poprzedni miesiąc"
            onClick={() => shift(-1)}
          >
            <ChevronLeft size={16} />
          </button>
          <strong>
            {MONTHS[month.month]} {month.year}
          </strong>
          <button
            type="button"
            className="icon-button"
            aria-label="Następny miesiąc"
            onClick={() => shift(1)}
          >
            <ChevronRight size={16} />
          </button>
        </div>
        <div className="mc-grid">
          {WEEKDAYS.map((w) => (
            <span key={w} className="mc-weekday">
              {w}
            </span>
          ))}
          {cells.map((c, n) => {
            if (!c) return <span key={n} />;
            const m = marks.get(c);
            return (
              <button
                type="button"
                key={c}
                className={`mc-day ${c === day ? "chosen" : ""} ${c === today ? "today" : ""}`}
                aria-pressed={c === day}
                aria-label={`${dayLabel(c)}${m ? `: do zrobienia ${m.open}, przejechane ${m.done}` : ""}`}
                onClick={() => onDay(c)}
              >
                {Number(c.slice(8))}
                {m && (
                  <i>
                    {m.open > 0 && <b className="open" />}
                    {m.done > 0 && <b className="done" />}
                  </i>
                )}
              </button>
            );
          })}
        </div>
        <div className="mc-legend">
          <span>
            <b className="open" /> do zrobienia
          </span>
          <span>
            <b className="done" /> przejechane
          </span>
          {day !== today && (
            <button
              type="button"
              className="text-button"
              onClick={() => {
                const d = new Date();
                setMonth({ year: d.getFullYear(), month: d.getMonth() });
                onDay(today);
              }}
            >
              Dziś
            </button>
          )}
        </div>
      </div>
      <div className="plan-day">
        <h4>
          <CalendarDays size={15} /> {day === today ? "Dziś, " : ""}
          {dayLabel(day)}
        </h4>
        {list.length ? (
          <ul>{list.map(row)}</ul>
        ) : (
          <p className="muted">Na ten dzień nie ma treningów w planie.</p>
        )}
        {loose.length > 0 && (
          <details>
            <summary>Bez terminu ({loose.length})</summary>
            <ul>{loose.map(row)}</ul>
          </details>
        )}
      </div>
    </div>
  );
}

/** Okno wyboru treningu: z planu (kalendarz), scenariusz albo szybki przejazd. Otwierane nad formularzem, więc w portalu. */
export function TrainingDialog({
  data,
  traineeId,
  day,
  onPick,
  onClose,
}: {
  data: Data;
  traineeId: string;
  day: string;
  onPick: (row: TrainingRow) => void;
  onClose: () => void;
}) {
  const items = soloItems(data, traineeId);
  const [tab, setTab] = useState<"plan" | "scenario" | "quick">(
      items.length ? "plan" : "scenario",
    ),
    [chosenDay, setChosenDay] = useState(day),
    [exercise, setExercise] = useState("");
  const name = data.trainees.find((t) => t.id === traineeId)?.name ?? "";
  const solo = data.exercises.filter(
    (e) => !e.archived && e.mode !== "multiplayer",
  );
  return createPortal(
    // Zdarzenia z okna nie mogą dotrzeć do formularza, nad którym je otwarto (np. wysłać zajęć).
    <div
      onSubmit={(e) => e.stopPropagation()}
      onClick={(e) => e.stopPropagation()}
    >
      <Dialog title="Wybierz trening" subtitle={name} onClose={onClose}>
        <div className="segmented" role="tablist">
          {(
            [
              ["plan", "Z planu", "kalendarz kursanta"],
              ["scenario", "Scenariusz", "z listy scenariuszy"],
              ["quick", "Szybki przejazd", "tor, auto i warunki"],
            ] as const
          ).map(([id, label, hint]) => (
            <button
              type="button"
              key={id}
              role="tab"
              aria-selected={tab === id}
              className={tab === id ? "active" : ""}
              onClick={() => setTab(id)}
            >
              <strong>{label}</strong>
              <small>{hint}</small>
            </button>
          ))}
        </div>
        {tab === "plan" &&
          (items.length ? (
            <PlanCalendar
              data={data}
              items={items}
              day={chosenDay}
              onDay={setChosenDay}
              action={(i) => {
                const row = fromItem(i, data);
                return (
                  <button
                    type="button"
                    className="button small secondary"
                    disabled={!!row.blocked}
                    title={row.blocked || undefined}
                    onClick={() => {
                      onPick(row);
                      onClose();
                    }}
                  >
                    {i.status === "passed" ? (
                      <RotateCcw size={13} />
                    ) : (
                      <Plus size={13} />
                    )}
                    {i.status === "passed" ? "Powtórz" : "Wybierz"}
                  </button>
                );
              }}
            />
          ) : (
            <p className="muted">
              {name} nie ma jeszcze planu treningowego. Wybierz scenariusz albo
              szybki przejazd.
            </p>
          ))}
        {tab === "scenario" && (
          <>
            <ScenarioSelect
              data={data}
              exercises={solo}
              value={exercise}
              onChange={setExercise}
            />
            <div className="dialog-actions">
              <button
                type="button"
                className="button"
                disabled={!exercise}
                onClick={() => {
                  onPick(fromExercise(solo.find((e) => e.id === exercise)!));
                  onClose();
                }}
              >
                <Plus size={15} /> Dodaj do listy
              </button>
            </div>
          </>
        )}
        {tab === "quick" && (
          <ExerciseForm
            data={data}
            quick
            onClose={onClose}
            submitLabel="Dodaj do listy"
            onSubmit={async (body) => {
              const quick: QuickTraining = {
                track_id: body.track_id,
                car: body.car,
                duration: body.duration,
                title: `Szybki przejazd · ${body.title}`.slice(0, 150),
                conditions: body.conditions,
                car_settings: body.car_settings,
              };
              onPick({
                id: null,
                status: "waiting",
                source: "quick",
                title: quick.title,
                track: body.title.split(" · ")[0] ?? "",
                car: body.car,
                duration: body.duration,
                blocked: "",
                quick,
              });
              onClose();
            }}
          />
        )}
      </Dialog>
    </div>,
    document.body,
  );
}

/** Lista treningów jednej osoby w kolejności jazdy: przesuwanie, usuwanie i dodawanie. Przejechanych nie da się zmienić. */
export function TrainingEditor({
  data,
  traineeId,
  day,
  rows,
  auto,
  onChange,
  onAuto,
  busy,
}: {
  data: Data;
  traineeId: string;
  day: string;
  rows: TrainingRow[];
  /** Lista wynika z planu na dzień zajęć. */
  auto: boolean;
  onChange: (waiting: TrainingRow[]) => void;
  /** Powrót do listy z planu; brak = niedostępny. */
  onAuto?: () => void;
  busy?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const fixed = rows.filter((r) => r.status !== "waiting");
  const waiting = rows.filter((r) => r.status === "waiting");
  const minutes = waiting.reduce((sum, r) => sum + r.duration, 0);
  const move = (from: number, to: number) => {
    const next = [...waiting];
    next.splice(to, 0, next.splice(from, 1)[0]);
    onChange(next);
  };
  return (
    <div className="training-editor">
      <div className="te-head">
        <span className="muted">
          {auto
            ? waiting.length
              ? `Z planu na ${dayLabel(day)}`
              : `Brak planu na ${dayLabel(day)}`
            : "Treningi wybrane przez instruktora"}
          {minutes > 0 &&
            ` · razem ok. ${minutes + Math.max(0, waiting.length - 1)} min`}
        </span>
        {!auto && onAuto && (
          <button
            type="button"
            className="text-button"
            disabled={busy}
            onClick={onAuto}
          >
            Wróć do planu na ten dzień
          </button>
        )}
      </div>
      <ol>
        {fixed.map((r) => (
          <li key={r.id ?? r.title} className="fixed">
            <div>
              <strong>{r.title}</strong>
              <small>{rowDetail(r, data)}</small>
            </div>
            <Badge
              status={rowBadge[r.status] ?? r.status}
              label={rowNames[r.status] ?? r.status}
            />
          </li>
        ))}
        {waiting.map((r, n) => (
          <li
            key={`${r.id ?? ""}${n}${r.title}`}
            className={r.blocked ? "blocked" : ""}
          >
            <div>
              <strong>{r.title}</strong>
              <small>{r.blocked || rowDetail(r, data)}</small>
            </div>
            {r.item_status && r.item_status !== "planned" && (
              <Badge status={r.item_status} />
            )}
            <span className="te-actions">
              <button
                type="button"
                className="icon-button"
                aria-label={`Wyżej: ${r.title}`}
                disabled={busy || n === 0}
                onClick={() => move(n, n - 1)}
              >
                <ArrowUp size={14} />
              </button>
              <button
                type="button"
                className="icon-button"
                aria-label={`Niżej: ${r.title}`}
                disabled={busy || n === waiting.length - 1}
                onClick={() => move(n, n + 1)}
              >
                <ArrowDown size={14} />
              </button>
              <button
                type="button"
                className="icon-button"
                aria-label={`Usuń z listy: ${r.title}`}
                disabled={busy}
                onClick={() => onChange(waiting.filter((_, i) => i !== n))}
              >
                <X size={14} />
              </button>
            </span>
          </li>
        ))}
      </ol>
      <button
        type="button"
        className="button secondary small"
        disabled={busy || rows.length >= 20}
        onClick={() => setOpen(true)}
      >
        <Plus size={14} />
        {waiting.length ? "Dodaj trening" : "Wybierz trening"}
      </button>
      {open && (
        <TrainingDialog
          data={data}
          traineeId={traineeId}
          day={day}
          onPick={(r) => onChange([...waiting, r])}
          onClose={() => setOpen(false)}
        />
      )}
    </div>
  );
}

/** Pozostały czas przerwy liczony na miejscu między odświeżeniami. */
export function useCountdown(left: number | null) {
  // Liczymy od chwili, w której serwer podał ostatnią wartość, nie od pierwszego wyświetlenia.
  const [base, setBase] = useState(() => ({ left, at: Date.now() }));
  const [now, setNow] = useState(() => Date.now());
  if (base.left !== left) setBase({ left, at: Date.now() });
  useEffect(() => {
    if (left === null) return;
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, [left]);
  return left === null
    ? null
    : Math.max(0, left - Math.max(0, now - base.at) / 1000);
}

/** Stan kolejki: odliczanie przerwy, wstrzymanie i start następnego treningu. */
export function QueueBar({
  queue,
  onAction,
  busy,
  instructor,
  why,
}: {
  queue: QueueView;
  onAction: (action: "start" | "pause" | "resume" | "skip" | "stop") => void;
  busy?: boolean;
  instructor?: boolean;
  /** Powód, dla którego nie da się teraz uruchomić treningu (np. brak stanowiska). */
  why?: string;
}) {
  const left = useCountdown(queue.state === "break" ? queue.left_s : null);
  const next = queue.items.find((r) => r.status === "waiting");
  const done = queue.items.filter((r) => r.status !== "waiting").length;
  if (!next && queue.state === "idle") return null;
  return (
    <div
      className={`queue-bar q-${queue.state}`}
      role="status"
      aria-live="polite"
    >
      <span className="qb-text">
        {queue.state === "running" && (
          <>
            Trening {done} z {queue.items.length}
          </>
        )}
        {queue.state === "break" && next && (
          <>
            <span>
              Następny trening za{" "}
              <strong className="qb-clock">{clock(left ?? 0)}</strong>
            </span>
            <small>{next.title}</small>
          </>
        )}
        {queue.state === "paused" && next && (
          <>
            Przerwa wstrzymana. Następny: {next.title}
            {queue.left_s ? ` (zostało ${clock(queue.left_s)})` : ""}
          </>
        )}
        {(queue.state === "idle" || queue.state === "stopped") && next && (
          <>Następny: {next.title}</>
        )}
        {queue.note && queue.state === "stopped" && <small>{queue.note}</small>}
      </span>
      {queue.state === "break" && (
        <button
          type="button"
          className="button secondary small"
          disabled={busy}
          onClick={() => onAction("pause")}
        >
          <Pause size={13} /> Wstrzymaj
        </button>
      )}
      {queue.state === "paused" && (
        <button
          type="button"
          className="button secondary small"
          disabled={busy}
          onClick={() => onAction("resume")}
        >
          <Play size={13} /> Kontynuuj
        </button>
      )}
      {next && queue.state !== "running" && (
        <button
          type="button"
          className="button small"
          disabled={busy || !!next.blocked || !!why}
          title={next.blocked || why || undefined}
          onClick={() => onAction("start")}
        >
          <Play size={13} />{" "}
          {queue.state === "idle" || queue.state === "stopped"
            ? "Uruchom"
            : "Zacznij teraz"}
        </button>
      )}
      {instructor && next && queue.state !== "running" && (
        <button
          type="button"
          className="button secondary small"
          disabled={busy}
          title="Pomiń następny trening"
          onClick={() => onAction("skip")}
        >
          <SkipForward size={13} /> Pomiń
        </button>
      )}
      {instructor && ["break", "paused"].includes(queue.state) && (
        <button
          type="button"
          className="button secondary small"
          disabled={busy}
          onClick={() => onAction("stop")}
        >
          <Square size={13} /> Zatrzymaj kolejkę
        </button>
      )}
    </div>
  );
}

export { statusNames };
