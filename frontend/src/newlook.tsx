/** Próba nowego wyglądu (koncept graficzny): górny pasek, Plan dnia i Ocena przejazdu dla instruktora.
 *  Włącza go przełącznik w panelu; style są w newlook.css i działają tylko pod klasą .look-new. */
import { useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  ArrowRight,
  CalendarDays,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  LogOut,
  MapPin,
  Menu,
  Monitor,
  Pencil,
  Plus,
  Timer,
  Undo2,
  UserCog,
} from "lucide-react";
import { date, lapTime, statusNames } from "./api";
import { FirstSteps } from "./firststeps";
import type { Attempt, Data, User } from "./types";
import { Badge, Initials, navigation } from "./ui";
import type { Modal, Page } from "./ui";
import "./newlook.css";

const KEY = "racecoach-wyglad";
export function useNewLook(): [boolean, (on: boolean) => void] {
  const [on, setOn] = useState(() => {
    try {
      return localStorage.getItem(KEY) === "nowy";
    } catch {
      return false;
    }
  });
  return [
    on,
    (next) => {
      setOn(next);
      try {
        localStorage.setItem(KEY, next ? "nowy" : "stary");
      } catch {
        /* Bez pamięci przeglądarki wybór działa do odświeżenia strony. */
      }
    },
  ];
}

/** Strony objęte próbą; reszta zostaje w dotychczasowym stylu. */
export const trialPages: Page[] = ["overview", "stations"];

const shortNames: Partial<Record<Page, string>> = {
  overview: "Pulpit",
  plans: "Plany",
  analysis: "Analiza",
  controls: "Sterowanie",
  settings: "Integracje",
};
const main: Page[] = ["overview", "stations", "trainees", "plans"];
const wide: Page[] = ["exercises", "attempts", "analysis"];
const phone: Page[] = ["overview", "stations", "trainees", "attempts"];

function Logo() {
  return (
    <span className="nl-logo">
      <svg viewBox="0 0 52 44" width="40" height="34" aria-hidden="true">
        <path
          fill="#ff2d43"
          d="M24 0c14 0 24 9 27 21l1 6H31c-4 0-6-2-6-5s2-5 6-5h13C40 9 33 5 24 5 11 5 4 13 4 24c0 5 1 9 3 12l14 8 22-4 6-9H30c-8 0-13-4-13-9s5-9 13-9h18C44 4 35 0 24 0Z"
        />
        <path
          fill="#ff2d43"
          d="M24 2C10 2 1 11 1 24c0 5 1 10 4 13l16 6 22-5 5-8H30c-7 0-11-3-11-8s4-8 11-8h17C42 6 34 2 24 2Z"
        />
      </svg>
      <b>RACECOACH</b>
    </span>
  );
}

export function TopNav({
  page,
  onPage,
  user,
  connected,
  onAccount,
  onLogout,
  onOldLook,
}: {
  page: Page;
  onPage: (p: Page) => void;
  user: User;
  connected: boolean;
  onAccount: () => void;
  onLogout: () => void;
  onOldLook: () => void;
}) {
  const items = navigation.map((n) => ({
    ...n,
    short: shortNames[n.id] ?? n.name,
  }));
  const link = (id: Page, extra = "") => {
    const n = items.find((x) => x.id === id)!;
    return (
      <button
        key={id}
        className={`nl-link ${extra} ${page === id ? "active" : ""}`}
        aria-current={page === id ? "page" : undefined}
        onClick={() => onPage(id)}
      >
        <n.icon size={20} />
        {n.short}
      </button>
    );
  };
  const menu = (hidden: Page[]) =>
    items.map((n) => (
      <button
        key={n.id}
        className={hidden.includes(n.id) ? "nl-dup" : ""}
        onClick={() => onPage(n.id)}
      >
        <n.icon size={16} />
        {n.name}
      </button>
    ));
  return (
    <>
      <header className="nl-top">
        <div className="nl-bar">
          <button
            className="nl-home"
            aria-label="RaceCoach – pulpit"
            onClick={() => onPage("overview")}
          >
            <Logo />
          </button>
          <nav className="nl-nav" aria-label="Nawigacja główna">
            {main.map((id) => link(id))}
            {wide.map((id) => link(id, "nl-wide"))}
            <Dropdown
              label={
                <>
                  Więcej <ChevronDown size={14} />
                </>
              }
              active={![...main, ...wide].includes(page)}
            >
              {items
                .filter((n) => !main.includes(n.id))
                .map((n) => (
                  <button
                    key={n.id}
                    className={wide.includes(n.id) ? "nl-narrow" : ""}
                    onClick={() => onPage(n.id)}
                  >
                    <n.icon size={16} />
                    {n.name}
                  </button>
                ))}
            </Dropdown>
          </nav>
          <Dropdown
            right
            label={
              <>
                <Initials name={user.name} />
                <span className="nl-user">
                  {user.nickname || user.name}
                  <small>
                    <i className={connected ? "" : "off"} />
                    {connected ? "Instruktor" : "Brak połączenia"}
                  </small>
                </span>
                <ChevronDown size={14} />
              </>
            }
          >
            <button onClick={onAccount}>
              <UserCog size={16} />
              Moje konto
            </button>
            <button onClick={onOldLook}>
              <Undo2 size={16} />
              Wróć do starego wyglądu
            </button>
            <button onClick={onLogout}>
              <LogOut size={16} />
              Wyloguj
            </button>
          </Dropdown>
        </div>
      </header>
      <nav className="nl-phone" aria-label="Nawigacja na telefonie">
        {phone.map((id) => link(id))}
        <Dropdown
          up
          right
          active={!phone.includes(page)}
          label={
            <>
              <Menu size={20} />
              Więcej
            </>
          }
        >
          {menu(phone)}
        </Dropdown>
      </nav>
    </>
  );
}

/** Menu zamykane wyborem, kliknięciem obok i klawiszem Esc. */
function Dropdown({
  label,
  children,
  active = false,
  right = false,
  up = false,
}: {
  label: ReactNode;
  children: ReactNode;
  active?: boolean;
  right?: boolean;
  up?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  return (
    <div
      ref={box}
      className={`nl-drop ${right ? "right" : ""} ${up ? "up" : ""}`}
      onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
      onBlur={(e) => {
        if (!box.current?.contains(e.relatedTarget)) setOpen(false);
      }}
    >
      <button
        className={`nl-link ${active ? "active" : ""}`}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {label}
      </button>
      {open && (
        <div
          className="nl-menu"
          // Safari nie daje fokusu klikniętym przyciskom; bez tego onBlur zamknąłby menu przed kliknięciem.
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => setOpen(false)}
        >
          {children}
        </div>
      )}
    </div>
  );
}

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
  data.attempts.filter(
    (a) =>
      ["completed", "interrupted"].includes(a.status) &&
      a.sample_count > 0 &&
      a.trainee_id !== "reference" &&
      !a.result?.decision &&
      a.created > Date.now() / 1000 - 14 * 86400,
  );

export function DayPlan({
  data,
  onModal,
  onPage,
  onAnalysis,
}: {
  data: Data;
  onModal: (m: Modal) => void;
  onPage: (p: Page) => void;
  onAnalysis: (id: string) => void;
}) {
  const today = new Date();
  const [day, setDay] = useState(today);
  const key = dayKey(day);
  const planned = data.plans.flatMap((p) =>
    p.items
      .filter((i) => i.scheduled)
      .map((i) => ({ ...i, trainee: p.trainee_name })),
  );
  const rides = data.attempts
    .filter((a) => a.trainee_id !== "reference")
    .map((a) => ({ ...a, day: dayKey(new Date(a.created * 1000)) }));
  const open = (status: string) => !["passed", "skipped"].includes(status);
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
                n = ridesOn(k).length + plannedOn(k).length;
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
              <button
                className={`button ${i ? "secondary" : ""}`}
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

const decisions: [string, string, string][] = [
  ["passed", "Zaliczone", "Sesja w planie dostaje status „Zaliczona”."],
  ["repeat", "Do powtórzenia", "Sesja w planie wraca do zrobienia."],
  ["none", "Tylko wskazówka", "Plan się nie zmienia."],
];

export function ReviewPage({
  attempt,
  data,
  onBack,
  onAnalysis,
  onSave,
}: {
  attempt: Attempt;
  data: Data;
  onBack: () => void;
  onAnalysis: (id: string) => void;
  onSave: (body: { note: string; decision: string }) => Promise<unknown>;
}) {
  const [note, setNote] = useState(attempt.note || ""),
    [decision, setDecision] = useState(attempt.result?.decision || ""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const item = data.plans
    .flatMap((p) => p.items)
    .find((i) => i.id === attempt.plan_item_id);
  const first = attempt.trainee_name.split(" ")[0];
  async function save() {
    setBusy(true);
    setError("");
    try {
      await onSave({ note, decision: decision || "none" });
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  return (
    <>
      <button className="text-button nl-back" onClick={onBack}>
        <ChevronLeft size={17} />
        Wróć
      </button>
      <div className="page-intro">
        <div>
          <h1>Ocena przejazdu</h1>
          <div className="nl-facts">
            <span>
              <CalendarDays size={17} />
              {date(attempt.created)}
            </span>
            <span>
              <MapPin size={17} />
              {attempt.scenario.track.name}
            </span>
            <span>
              <Monitor size={17} />
              {attempt.station_name}
            </span>
          </div>
        </div>
        <div className="nl-person">
          <Initials name={attempt.trainee_name} />
          <div>
            <span className="nl-meta">Kursant</span>
            <strong>{attempt.trainee_name}</strong>
          </div>
        </div>
      </div>
      <div className="nl-grid review">
        <section className="panel nl-card">
          <div className="nl-head line">
            <h2>{attempt.exercise_title}</h2>
            <Badge status={attempt.status} />
          </div>
          {item && (
            <dl className="nl-goal">
              <dt>Cel sesji</dt>
              <dd>{item.goal || "Nie wpisano celu."}</dd>
              <dt>Kryteria zaliczenia</dt>
              <dd>{item.criteria.replace(/^"|"$/g, "")}</dd>
            </dl>
          )}
          <span className="nl-meta">Decyzja</span>
          <div className="nl-choices" role="radiogroup" aria-label="Decyzja">
            {decisions.map(([id, label, text]) => (
              <button
                key={id}
                role="radio"
                aria-checked={decision === id}
                className={decision === id ? "on" : ""}
                onClick={() => setDecision(id)}
              >
                <strong>{label}</strong>
                <small>{text}</small>
              </button>
            ))}
          </div>
          <div className="nl-result">
            <strong>
              Najlepsze okrążenie
              <small>
                {attempt.best
                  ? "najszybsze zaliczone w tym przejeździe"
                  : "brak zaliczonego okrążenia"}
              </small>
            </strong>
            <b>{attempt.best ? lapTime(attempt.best.time_ms / 1000) : "—"}</b>
          </div>
          <button
            className="text-button"
            onClick={() => onAnalysis(attempt.id)}
          >
            <Timer size={16} />
            Otwórz analizę przejazdu
            <ArrowRight size={16} />
          </button>
        </section>
        <section className="panel nl-card">
          <div className="nl-head line">
            <h2>Informacja dla kursanta</h2>
          </div>
          <label>
            Wskazówka po przejeździe
            <textarea
              rows={7}
              value={note}
              placeholder="Co poszło dobrze i nad czym popracować następnym razem?"
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <p className="muted">
            Po zapisaniu {first} zobaczy ocenę i wskazówkę przy tym przejeździe.
          </p>
          {error && (
            <div className="notice error" role="alert">
              {error}
            </div>
          )}
          <div className="nl-actions">
            <button className="button secondary" onClick={onBack}>
              Anuluj
            </button>
            <button
              className="button"
              disabled={busy || (!decision && !note.trim())}
              title={
                !decision && !note.trim()
                  ? "Wybierz decyzję albo wpisz wskazówkę"
                  : statusNames[decision]
              }
              onClick={() => void save()}
            >
              {busy ? "Zapisywanie…" : "Zapisz ocenę"}
              <ArrowRight size={17} />
            </button>
          </div>
        </section>
      </div>
    </>
  );
}
