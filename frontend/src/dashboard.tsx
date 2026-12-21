/** Pulpit: plan dnia instruktora i strona główna kursanta. */
import { useState } from "react";
import type { ReactNode } from "react";
import {
  ArrowRight,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Flag,
  MapPin,
  Monitor,
  Check,
  Pencil,
  Plus,
  Timer,
} from "lucide-react";
import { date, lapTime } from "./api";
import { DayClasses, useClasses } from "./classes";
import { FirstSteps } from "./firststeps";
import type { Data, User } from "./types";
import { Badge, Initials } from "./ui";
import type { Modal, Page } from "./ui";

/** Dzień jako RRRR-MM-DD, tak jak termin w planie. */
const dayKey = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const shift = (d: Date, days: number) =>
  new Date(d.getFullYear(), d.getMonth(), d.getDate() + days);
const monday = (d: Date) => shift(d, -((d.getDay() + 6) % 7));
const format = (d: Date, options: Intl.DateTimeFormatOptions) => {
  const text = new Intl.DateTimeFormat("pl-PL", options).format(d);
  return text[0].toUpperCase() + text.slice(1);
};
const hour = (t: number) =>
  new Intl.DateTimeFormat("pl-PL", {
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(t * 1000));
const count = (n: number, one: string, few: string, many: string) =>
  `${n} ${n === 1 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? few : many}`;

/** Zakończone przejazdy z nagraniem, których instruktor jeszcze nie ocenił. */
const toReview = (data: Data) =>
  data.attempts
    .filter(
      (a) =>
        ["completed", "interrupted"].includes(a.status) &&
        a.sample_count > 0 &&
        a.trainee_id !== "reference" &&
        !a.by_instructor &&
        !a.result?.decision &&
        a.created > Date.now() / 1000 - 14 * 86400,
    )
    // Gotowe do zaliczenia na początku: wystarczy jedno kliknięcie.
    .sort((a, b) => Number(!!b.criteria_met) - Number(!!a.criteria_met));

export function DayPlan({
  data,
  onModal,
  onPage,
  onAnalysis,
  onPass,
  notify,
}: {
  data: Data;
  notify: (text: string, error?: boolean) => void;
  /** „Zalicz” jednym kliknięciem, gdy wszystkie kryteria z liczb są spełnione. */
  onPass: (a: Data["attempts"][number]) => Promise<void>;
  onModal: (m: Modal) => void;
  onPage: (p: Page) => void;
  onAnalysis: (id: string) => void;
}) {
  const today = new Date();
  const [day, setDay] = useState(today);
  const key = dayKey(day);
  const [classes, reloadClasses] = useClasses();
  const classesOn = (k: string) =>
    classes.filter((c) => dayKey(new Date(c.starts * 1000)) === k);
  const planned = data.plans.flatMap((p) =>
    p.items
      .filter((i) => i.scheduled)
      .map((i) => ({ ...i, trainee: p.trainee_name })),
  );
  const rides = data.attempts
    .filter((a) => a.trainee_id !== "reference")
    .map((a) => ({ ...a, day: dayKey(new Date(a.created * 1000)) }));
  // „Zrealizowany, do oceny” czeka już na ocenę, więc nie jest otwartą pozycją dnia.
  const open = (status: string) =>
    !["passed", "skipped", "done"].includes(status);
  const plannedOn = (k: string) =>
    planned.filter((i) => i.scheduled === k && open(i.status));
  const ridesOn = (k: string) =>
    rides.filter((a) => a.day === k).sort((a, b) => a.created - b.created);
  const week = Array.from({ length: 7 }, (_, i) => shift(monday(day), i));
  const dayRides = ridesOn(key),
    dayPlan = plannedOn(key),
    waiting = toReview(data);
  const active = data.runs.find(
    (r) => !["completed", "interrupted"].includes(r.status),
  );
  const online = data.stations.filter((s) => s.online).length;
  const isToday = key === dayKey(today);
  return (
    <>
      <div className="page-intro">
        <h1>Plan dnia</h1>
        <div className="intro-actions">
          <button className="button" onClick={() => onModal({ kind: "run" })}>
            Nowa sesja
            <Plus size={18} />
          </button>
        </div>
      </div>
      <FirstSteps data={data} onModal={onModal} onPage={onPage} />
      <div className="nl-grid">
        <section className="panel nl-week">
          <div className="nl-head">
            <h2>{format(day, { month: "long", year: "numeric" })}</h2>
            <div>
              <button
                className="text-button"
                disabled={isToday}
                onClick={() => setDay(new Date())}
              >
                Dzisiaj
              </button>
              <button
                className="icon-button"
                aria-label="Poprzedni tydzień"
                onClick={() => setDay(shift(day, -7))}
              >
                <ChevronLeft size={18} />
              </button>
              <button
                className="icon-button"
                aria-label="Następny tydzień"
                onClick={() => setDay(shift(day, 7))}
              >
                <ChevronRight size={18} />
              </button>
            </div>
          </div>
          <div className="nl-days">
            {week.map((d) => {
              const k = dayKey(d),
                n =
                  ridesOn(k).length + plannedOn(k).length + classesOn(k).length;
              return (
                <button
                  key={k}
                  className={`${k === key ? "on" : ""} ${k === dayKey(today) ? "today" : ""}`}
                  aria-pressed={k === key}
                  aria-label={`${format(d, { weekday: "long", day: "numeric", month: "long" })}, ${count(n, "pozycja", "pozycje", "pozycji")}`}
                  onClick={() => setDay(d)}
                >
                  <small>
                    {["nd", "pon", "wt", "śr", "czw", "pt", "sob"][d.getDay()]}
                  </small>
                  <b>{d.getDate()}</b>
                  <span>
                    {Array.from({ length: Math.min(n, 4) }, (_, i) => (
                      <i key={i} />
                    ))}
                  </span>
                </button>
              );
            })}
          </div>
        </section>
        <section className="nl-photo">
          {active ? (
            <>
              <span className="nl-slash">Trwa sesja</span>
              <h2>{active.title}</h2>
              <p>
                <Monitor size={17} />
                {active.participants.map((p) => p.trainee_name).join(", ")}
              </p>
              <button className="button" onClick={() => onPage("stations")}>
                Prowadź sesję
                <ArrowRight size={17} />
              </button>
            </>
          ) : (
            <>
              <span className="nl-slash">
                {isToday
                  ? "Podsumowanie dnia"
                  : format(day, { day: "numeric", month: "long" })}
              </span>
              <h2>
                {count(dayRides.length, "przejazd", "przejazdy", "przejazdów")}
              </h2>
              <p>
                <CalendarDays size={17} />
                {count(dayPlan.length, "sesja", "sesje", "sesji")} w planie
              </p>
              <p>
                <Monitor size={17} />
                Stanowiska online: {online} z {data.stations.length}
              </p>
            </>
          )}
        </section>
        <DayClasses
          classes={classesOn(key)}
          data={data}
          selected={day}
          reload={reloadClasses}
          notify={notify}
        />
        <section className="panel nl-list">
          <div className="nl-head line">
            <h2>
              {format(day, { weekday: "long", day: "numeric", month: "long" })}
            </h2>
            <button className="text-button" onClick={() => onPage("plans")}>
              Plany szkolenia
              <ArrowRight size={16} />
            </button>
          </div>
          {dayRides.map((a) => (
            <button
              key={a.id}
              className={`nl-row ${["running", "starting"].includes(a.status) ? "now" : ""}`}
              onClick={() =>
                a.sample_count > 0 ? onAnalysis(a.id) : onPage("stations")
              }
            >
              <time>{hour(a.created)}</time>
              <Initials name={a.trainee_name} />
              <span className="nl-who">
                <strong>{a.trainee_name}</strong>
                <span>{a.exercise_title}</span>
              </span>
              <Badge
                status={
                  a.result?.decision && a.result.decision !== "none"
                    ? a.result.decision
                    : a.status
                }
              />
              <ChevronRight size={17} />
            </button>
          ))}
          {dayPlan.map((i) => (
            <button
              key={i.id}
              className="nl-row"
              onClick={() => onPage("plans")}
            >
              <time className="plan">Plan</time>
              <Initials name={i.trainee} />
              <span className="nl-who">
                <strong>{i.trainee}</strong>
                <span>{i.title}</span>
              </span>
              <Badge
                status={i.status === "ready" ? "planned" : i.status}
                label={i.status === "ready" ? "Zaplanowana" : undefined}
              />
              <ChevronRight size={17} />
            </button>
          ))}
          {!dayRides.length && !dayPlan.length && (
            <p className="nl-empty">
              {isToday
                ? "Na dziś nic nie zaplanowano. Uruchom „Nowa sesja” albo ustaw termin sesji w planie szkolenia."
                : "Tego dnia nie ma jazd ani zaplanowanych sesji."}
            </p>
          )}
        </section>
        <section className="panel nl-review">
          <div className="nl-head line">
            <h2>
              Do oceny
              {waiting.length > 0 && (
                <em className="nl-count">{waiting.length}</em>
              )}
            </h2>
            {waiting.length > 3 && (
              <button
                className="text-button"
                onClick={() => onPage("attempts")}
              >
                Wszystkie
                <ArrowRight size={16} />
              </button>
            )}
          </div>
          {waiting.slice(0, 3).map((a, i) => (
            <div key={a.id} className="nl-todo">
              <span className="nl-meta">{date(a.created)}</span>
              <strong>{a.trainee_name}</strong>
              <span>{a.exercise_title}</span>
              {a.criteria_met != null && (
                <span className={a.criteria_met ? "met" : ""}>
                  {a.criteria_met
                    ? "Wszystkie kryteria spełnione"
                    : "Nie wszystkie kryteria spełnione"}
                </span>
              )}
              {a.criteria_met && (
                <button className="button" onClick={() => void onPass(a)}>
                  <Check size={15} />
                  Zalicz
                </button>
              )}
              <button
                className={`button ${i || a.criteria_met ? "secondary" : ""}`}
                onClick={() => onModal({ kind: "review", id: a.id })}
              >
                Oceń przejazd
                <Pencil size={15} />
              </button>
            </div>
          ))}
          {!waiting.length && (
            <p className="nl-empty">
              Wszystkie przejazdy z ostatnich dwóch tygodni są ocenione.
            </p>
          )}
        </section>
      </div>
    </>
  );
}

const day = (value: string) =>
  format(new Date(`${value}T12:00`), { day: "numeric", month: "long" });

/** Postęp w planie jako obrotomierz: 270 stopni z 36 kresek. */
function Gauge({ part }: { part: number }) {
  const ticks = 36;
  return (
    <svg viewBox="0 0 200 180" className="nl-gauge" aria-hidden="true">
      {Array.from({ length: ticks }, (_, i) => (
        <line
          key={i}
          x1="100"
          y1="12"
          x2="100"
          y2="30"
          transform={`rotate(${-135 + (i * 270) / (ticks - 1)} 100 100)`}
          className={part > 0 && i < part * ticks ? "on" : ""}
        />
      ))}
    </svg>
  );
}

/** Pulpit kursanta: najbliższa sesja, postęp w planie i ostatni przejazd ze wskazówką instruktora. */
export function TraineeHome({
  data,
  user,
  children,
  onPage,
  onAnalysis,
}: {
  data: Data;
  user: User;
  /** Trwająca jazda i prośby o szybki przejazd. */
  children?: ReactNode;
  onPage: (p: Page) => void;
  onAnalysis: (id: string) => void;
}) {
  const all = data.plans.flatMap((p) =>
    p.items.map((i) => ({ ...i, plan: p })),
  );
  const todo = all
    .filter((i) => !["passed", "skipped", "done"].includes(i.status))
    .sort(
      (a, b) =>
        (a.scheduled ?? "9999").localeCompare(b.scheduled ?? "9999") ||
        a.sequence - b.sequence,
    );
  const next = todo[0],
    plan = next?.plan ?? data.plans[0],
    passed = plan?.items.filter((i) => i.status === "passed").length ?? 0,
    total = plan?.items.length ?? 0;
  const exercise = data.exercises.find((e) => e.id === next?.exercise_id);
  const last = data.attempts.find(
    (a) => a.trainee_id === user.id && a.sample_count > 0,
  );
  const decision = last?.result?.decision;
  return (
    <>
      <div className="page-intro">
        <h1>Cześć, {user.nickname || user.name.split(" ")[0]}!</h1>
        <span className="nl-date">
          <CalendarDays size={18} />
          {format(new Date(), {
            weekday: "long",
            day: "numeric",
            month: "long",
            year: "numeric",
          })}
        </span>
      </div>
      <section className="nl-photo nl-hero">
        <span className="nl-slash">
          {next ? "Najbliższa sesja" : "Plan szkolenia"}
        </span>
        <h2>
          {next
            ? next.title
            : total
              ? "Plan zrobiony!"
              : "Plan jest w przygotowaniu"}
        </h2>
        {next ? (
          <div className="nl-facts">
            <span>
              <CalendarDays size={17} />
              {next.scheduled ? day(next.scheduled) : "Bez terminu"}
            </span>
            {exercise && (
              <span>
                <MapPin size={17} />
                {exercise.track_name}
              </span>
            )}
            {exercise && (
              <span>
                <Timer size={17} />
                {exercise.duration} min
              </span>
            )}
          </div>
        ) : (
          <p>
            {total
              ? "Masz zaliczone wszystkie sesje. O kolejne zapytaj instruktora."
              : "Instruktor doda tu Twoje sesje. Na razie możesz poprosić o szybki przejazd."}
          </p>
        )}
        {total > 0 && (
          <button className="button" onClick={() => onPage("plans")}>
            {next ? "Szczegóły sesji" : "Zobacz plan"}
            <ArrowRight size={17} />
          </button>
        )}
      </section>
      {children}
      <div className="nl-grid trainee">
        <section className="panel nl-card">
          <div className="nl-head line">
            <h2>Twój postęp</h2>
            <button className="text-button" onClick={() => onPage("rankings")}>
              Wyniki
              <ArrowRight size={16} />
            </button>
          </div>
          {total ? (
            <>
              <div className="nl-progress">
                <div className="nl-dial">
                  <Gauge part={passed / total} />
                  <div>
                    <b>{Math.round((passed / total) * 100)}%</b>
                    <small>planu</small>
                  </div>
                </div>
                <div>
                  <strong>{plan.title}</strong>
                  <span>
                    {passed} z {total} sesji zaliczonych
                  </span>
                </div>
              </div>
              {todo[1] && (
                <div className="nl-next">
                  <span>
                    <Flag size={17} />
                    Potem
                  </span>
                  <strong>{todo[1].title}</strong>
                </div>
              )}
            </>
          ) : (
            <p className="nl-empty">
              Postęp pojawi się, gdy instruktor przygotuje Twój plan.
            </p>
          )}
        </section>
        <section className="panel nl-card">
          <div className="nl-head line">
            <h2>Ostatni przejazd</h2>
            {last && (
              <button
                className="text-button"
                onClick={() => onAnalysis(last.id)}
              >
                Zobacz analizę
                <ArrowRight size={16} />
              </button>
            )}
          </div>
          {last ? (
            <>
              <div className="nl-last">
                <div>
                  <span className="nl-meta">
                    {date(last.created)} / {last.scenario.track.name}
                  </span>
                  <strong>{last.exercise_title}</strong>
                  <Badge
                    status={
                      decision && decision !== "none" ? decision : last.status
                    }
                  />
                </div>
                <div>
                  <b>{last.best ? lapTime(last.best.time_ms / 1000) : "—"}</b>
                  <small>
                    {last.best ? "najlepsze okrążenie" : "brak zaliczonego"}
                  </small>
                </div>
              </div>
              <blockquote className="nl-quote">
                <strong>Wskazówka instruktora</strong>
                {decision && last.note
                  ? last.note
                  : "Instruktor jeszcze nie ocenił tego przejazdu."}
              </blockquote>
              {last.next_goal && (
                <blockquote className="nl-quote">
                  <strong>Cel na następną jazdę</strong>
                  {last.next_goal}
                </blockquote>
              )}
            </>
          ) : (
            <p className="nl-empty">
              Po pierwszej jeździe zobaczysz tu swój wynik i wskazówkę.
            </p>
          )}
        </section>
      </div>
    </>
  );
}
