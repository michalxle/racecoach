import { CarThumb } from "./cars";
import { Fragment, useEffect, useMemo, useState } from "react";
import { Award, Medal, Timer, Trophy } from "lucide-react";
import { api, date } from "./api";
import { SearchSelect } from "./content";
import { LapRulesPanel, reasonText } from "./laprules";
import { Tip } from "./dialogs";
import { ProgressPanel } from "./progress";
import { PageIntro } from "./ui";
import type { Data } from "./types";
import { assistValue } from "./livecar";

export type CoachTips = {
  lap_no?: number;
  summary: string;
  lines: { corner: number; loss_ms: number; text: string }[];
};
export type CoachState = {
  state?: string;
  live?: {
    lap_no?: number;
    current_ms?: number;
    delta_ms?: number | null;
    last_ms?: number | null;
    last_valid?: boolean;
    best_ms?: number | null;
    void?: { time_ms: number; reason: string } | null;
    last_reason?: string;
  };
  pb_ms?: number | null;
  ref?: { label: string } | null;
  tips?: CoachTips | null;
  offtracks?: number;
  race?: { laps: number; done: boolean } | null;
  message?: { text: string } | null;
};
export type ClassRow = {
  attempt_id: string;
  position: number;
  trainee_name: string;
  station_name: string;
  laps: number;
  total_ms: number;
  best_ms: number | null;
  gap_ms: number | null;
  pit_stops?: number;
  penalty_s?: number;
  finished: boolean;
};

export function ms(value: number | null | undefined) {
  if (!value || value <= 0) return "—";
  const m = Math.floor(value / 60000),
    s = Math.floor((value % 60000) / 1000),
    x = Math.floor(value % 1000);
  return `${m}:${String(s).padStart(2, "0")}.${String(x).padStart(3, "0")}`;
}
const signed = (value: number) =>
  `${value >= 0 ? "+" : "−"}${(Math.abs(value) / 1000).toFixed(2)}`;

/** Trener na żywo w karcie stanowiska: okrążenie, delta, czasy i ostatnie wskazówki. */
export function CoachLive({ coach }: { coach: CoachState }) {
  const live = coach.live ?? {};
  const lap = (live.lap_no ?? 0) + 1;
  const delta = live.delta_ms;
  return (
    <div className="coach-live">
      <div className="coach-row">
        <div>
          <span>
            {coach.race
              ? `Wyścig ${Math.min(lap, coach.race.laps)}/${coach.race.laps}${coach.race.done ? " · meta" : ""}`
              : `Okrążenie ${lap}`}
          </span>
          <strong className="mono">{ms(live.current_ms)}</strong>
        </div>
        <div>
          <span>Delta{coach.ref ? ` · ${coach.ref.label}` : ""}</span>
          <strong
            className={`mono ${delta == null ? "" : delta < 0 ? "good" : "bad"}`}
          >
            {delta == null ? "—" : signed(delta)}
          </strong>
        </div>
        <div>
          <span>Ostatnie</span>
          <strong
            className={`mono ${live.last_ms && live.last_valid === false ? "uncounted" : ""}`}
            title={
              live.last_valid === false
                ? `Niezaliczone: ${reasonText(live.last_reason)}`
                : undefined
            }
          >
            {ms(live.last_ms)}
          </strong>
        </div>
        <div>
          <span>Najlepsze / rekord</span>
          <strong className="mono">
            {ms(live.best_ms)} <small>/ {ms(coach.pb_ms)}</small>
          </strong>
          {live.void && (!live.best_ms || live.void.time_ms < live.best_ms) && (
            <small className="uncounted">
              {ms(live.void.time_ms)} – {reasonText(live.void.reason)}
            </small>
          )}
        </div>
      </div>
      {coach.tips && (
        <div className="coach-tips">
          <b>Po okrążeniu {coach.tips.lap_no}:</b> {coach.tips.summary}
          {coach.tips.lines.map((l) => (
            <div key={l.corner}>
              <span className="corner">{l.corner}</span>
              {l.text.replace(/^Zakręt \d+, /, "")}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function Classification({ rows }: { rows: ClassRow[] }) {
  if (!rows.length) return null;
  return (
    <table className="classification">
      <thead>
        <tr>
          <th>Poz.</th>
          <th>Kursant</th>
          <th>Okr.</th>
          <th>Czas</th>
          <th>Strata</th>
          <th>Najlepsze</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.attempt_id} className={r.finished ? "finished" : ""}>
            <td>{r.position}</td>
            <td>
              {r.trainee_name}
              <small>
                {" "}
                · {r.station_name}
                {r.pit_stops ? ` · boks: ${r.pit_stops}` : ""}
                {r.penalty_s ? ` · kary: +${r.penalty_s} s` : ""}
              </small>
            </td>
            <td>{r.laps}</td>
            <td className="mono">{ms(r.total_ms)}</td>
            <td className="mono">
              {r.position === 1
                ? "—"
                : r.gap_ms == null
                  ? "okr."
                  : signed(r.gap_ms)}
            </td>
            <td className="mono">{ms(r.best_ms)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

type LapRow = {
  lap_no: number;
  time_ms: number;
  valid: boolean;
  outlap?: boolean;
  offtracks: number;
  reason: string;
  tips: Partial<CoachTips>;
  stint?: number;
  mixed?: boolean;
  car?: { compound?: string; abs?: number | null; tc?: number | null } | null;
};

type CarEventRow = {
  kind: "assist" | "assist_manual" | "assist_manual_cleared" | "pit";
  assist: "abs" | "tc" | null;
  stage: string;
  lap_no: number;
  detail: {
    state?: string;
    action?: string;
    before?: number | null;
    after?: number | null;
    value?: number;
    expected?: number;
    tyres?: string;
    compound?: string;
    reason?: string;
    request?: { tyres?: string; refuel?: boolean; repair?: boolean };
  };
};

const stageNames: Record<string, string> = {
  called: "wezwany do boksu",
  remind: "przypomnienie o zjeździe",
  pitlane: "wjazd do alei",
  drive_through: "przejazd aleją bez postoju",
  stopped: "postój w boksie",
  service: "zmiana w boksie (przeładowanie gry)",
  serviced: "nowe ustawienia wczytane",
  failed: "zmiana w boksie nieudana",
  done: "wyjazd z boksu",
  cancelled: "wezwanie odwołane",
};

function carEventText(e: CarEventRow) {
  const name = e.assist === "tc" ? "Kontrola trakcji" : "ABS";
  const d = e.detail;
  if (e.kind === "assist")
    return d.state === "applied"
      ? `${name}: ${assistValue(d.before)} → ${assistValue(d.after)} (instruktor)`
      : `${name}: bez zmiany${d.reason ? ` – ${d.reason}` : ""}`;
  if (e.kind === "assist_manual")
    return `${name}: kursant zmienił na ${assistValue(d.value)} (ustawione ${assistValue(d.expected)})`;
  if (e.kind === "assist_manual_cleared")
    return `${name}: wrócił do poziomu instruktora`;
  let text = stageNames[e.stage] ?? e.stage;
  if (e.stage === "called" && d.request?.tyres)
    text += ` (opony ${d.request.tyres})`;
  if (e.stage === "done" && d.tyres && d.tyres !== "none")
    text +=
      d.tyres === "verified"
        ? ` – opony zgodne (${d.compound})`
        : d.tyres === "mismatch"
          ? ` – INNA mieszanka (${d.compound || "?"})`
          : " – mieszanka niepotwierdzona";
  return "Pit stop: " + text;
}

function stintText(lap: LapRow) {
  const car = lap.car;
  const parts = [`Odcinek ${lap.stint ?? 1}`];
  if (car?.compound) parts.push(`opony ${car.compound}`);
  if (car?.abs != null) parts.push(`ABS ${assistValue(car.abs)}`);
  if (car?.tc != null) parts.push(`TC ${assistValue(car.tc)}`);
  return parts.join(" · ");
}

/** Okrążenia zmierzone przez grę i wskazówki trenera dla jednej próby. */
export function AttemptCoach({ attemptId }: { attemptId: string }) {
  const [laps, setLaps] = useState<LapRow[] | null>(null);
  const [events, setEvents] = useState<CarEventRow[]>([]);
  useEffect(() => {
    setLaps(null);
    setEvents([]);
    api<LapRow[]>(`/attempts/${attemptId}/coach`)
      .then(setLaps)
      .catch(() => setLaps([]));
    api<CarEventRow[]>(`/attempts/${attemptId}/car-events`)
      .then(setEvents)
      .catch(() => setEvents([]));
  }, [attemptId]);
  if (!laps || !laps.length) return null;
  const stints = laps.some((l) => (l.stint ?? 1) > 1);
  const shown = events.filter(
    (e) => e.kind !== "pit" || !["pitlane", "remind"].includes(e.stage),
  );
  const best = Math.min(...laps.filter((l) => l.valid).map((l) => l.time_ms));
  return (
    <section className="panel coach-laps">
      <div className="panel-heading">
        <div>
          <span className="eyebrow">TRENER NA STANOWISKU</span>
          <h2>Okrążenia z gry i wskazówki</h2>
        </div>
      </div>
      {!!shown.length && (
        <ul className="car-events" aria-label="Zmiany auta w trakcie jazdy">
          {shown.map((e, i) => (
            <li key={i}>
              Okr. {e.lap_no}: {carEventText(e)}
            </li>
          ))}
        </ul>
      )}
      <ol>
        {laps.map((l, i) => (
          <Fragment key={l.lap_no}>
            {stints &&
              (i === 0 || (laps[i - 1].stint ?? 1) !== (l.stint ?? 1)) && (
                <li className="stint-head">{stintText(l)}</li>
              )}
            <li className={l.valid ? "" : "invalid"}>
              <div className="lap-head">
                <b>Okrążenie {l.lap_no}</b>
                <span
                  className={`mono ${l.time_ms === best ? "best" : ""}`}
                  title={
                    l.valid
                      ? undefined
                      : `Nie liczy się: ${reasonText(l.reason)}`
                  }
                >
                  {ms(l.time_ms)}
                </span>
                <span className="muted">
                  {l.valid
                    ? l.offtracks
                      ? `zaliczone, wyjazdy poza tor: ${l.offtracks}`
                      : "zaliczone"
                    : l.outlap
                      ? "wyjazdowe z boksu – nie liczy się"
                      : `niezaliczone: ${reasonText(l.reason)}`}
                </span>
              </div>
              {l.mixed && (
                <p className="mixed-note">
                  W tym okrążeniu zmieniły się ustawienia auta – nie porównuj go
                  jak zwykłego.
                </p>
              )}
              {l.tips?.summary && <p>{l.tips.summary}</p>}
              {l.tips?.lines?.map((t) => (
                <p key={t.corner} className="tip">
                  <span className="corner">{t.corner}</span>
                  {t.text.replace(/^Zakręt \d+, /, "")}
                </p>
              ))}
            </li>
          </Fragment>
        ))}
      </ol>
    </section>
  );
}

type Combo = {
  track: string;
  layout: string;
  car: string;
  cond: "dry" | "wet";
  track_name: string;
  laps: number;
  valid_laps: number;
  record_ms: number;
  drivers: number;
};
type BoardRow = {
  rank: number;
  trainee_id: string;
  name: string;
  best_ms: number;
  gap_ms: number;
  laps: number;
  date: number | null;
};
type Profile = {
  stats: {
    laps: number;
    valid_laps: number;
    offtracks: number;
    distance_km: number;
    sessions: number;
  };
  records: {
    track: string;
    layout: string;
    car: string;
    cond?: "dry" | "wet";
    track_name: string;
    best_ms: number;
    date: number;
    rank: number | null;
    drivers: number;
    progress: { date: number; time_ms: number }[];
    void?: { time_ms: number; reason: string } | null;
  }[];
  uncounted: {
    track: string;
    layout: string;
    car: string;
    cond: string;
    track_name: string;
    time_ms: number;
    reason: string;
  }[];
  races: {
    run_id: string;
    date: number;
    position: number;
    drivers: number;
    track_name: string;
    car: string;
  }[];
  achievements: {
    title: string;
    desc: string;
    done: boolean;
    progress: string;
  }[];
};

function Sparkline({ points }: { points: number[] }) {
  if (points.length < 2) return null;
  const min = Math.min(...points),
    max = Math.max(...points),
    span = max - min || 1;
  const d = points
    .map(
      (p, i) =>
        `${i ? "L" : "M"}${(i / (points.length - 1)) * 100},${4 + ((p - min) / span) * 22}`,
    )
    .join(" ");
  return (
    <svg
      className="sparkline"
      viewBox="0 0 100 30"
      preserveAspectRatio="none"
      role="img"
      aria-label="Postęp czasów okrążeń"
    >
      <path d={d} />
    </svg>
  );
}

/** Rankingi auto+tor, rekordy, postęp i osiągnięcia kursantów. */
export function Rankings({
  data,
  privileged,
  selfId,
  notify,
  onAnalysis,
}: {
  data: Data;
  privileged: boolean;
  selfId: string;
  onAnalysis: (id: string) => void;
  notify: (text: string, error?: boolean) => void;
}) {
  // Zmiana zasad przelicza okrążenia, więc tabele trzeba wczytać od nowa.
  const [version, setVersion] = useState(0);
  const [combos, setCombos] = useState<Combo[]>([]),
    [combo, setCombo] = useState(""),
    [board, setBoard] = useState<BoardRow[]>([]),
    [trainee, setTrainee] = useState(privileged ? "" : selfId),
    [profile, setProfile] = useState<Profile | null>(null);
  useEffect(() => {
    api<Combo[]>("/combos")
      .then((list) => {
        setCombos(list);
        const keys = list.map(
          (c) => `${c.track}|${c.layout}|${c.car}|${c.cond}`,
        );
        setCombo((old) => (keys.includes(old) ? old : (keys[0] ?? "")));
      })
      .catch(() => setCombos([]));
  }, [version]);
  useEffect(() => {
    if (!combo) return setBoard([]);
    const [track, layout, car, cond] = combo.split("|");
    api<BoardRow[]>(
      `/leaderboard?${new URLSearchParams({ track, layout, car, cond })}`,
    )
      .then(setBoard)
      .catch(() => setBoard([]));
  }, [combo, version]);
  useEffect(() => {
    if (!trainee && privileged && data.trainees[0])
      setTrainee(data.trainees[0].id);
  }, [data.trainees, privileged, trainee]);
  useEffect(() => {
    if (!trainee) return;
    api<Profile>(`/trainees/${trainee}/profile`)
      .then(setProfile)
      .catch(() => setProfile(null));
  }, [trainee, version]);
  const options = useMemo(
    () =>
      combos.map((c) => ({
        value: `${c.track}|${c.layout}|${c.car}|${c.cond}`,
        // Mokre i suche okrążenia nie są porównywalne – osobne rankingi.
        label: `${c.track_name || c.track} · ${data.carNames[c.car] ?? c.car} · ${c.cond === "wet" ? "mokro" : "sucho"}`,
        car: c.car,
        detail: `rekord ${ms(c.record_ms)} · kursanci: ${c.drivers} · zaliczone okrążenia: ${c.valid_laps}`,
      })),
    [combos, data.carNames],
  );
  return (
    <>
      <PageIntro title="Rankingi i rekordy" />
      <LapRulesPanel
        privileged={privileged}
        onSaved={(text) => {
          notify(text);
          setVersion((v) => v + 1);
        }}
      />
      <div className="rankings-grid">
        <section className="panel">
          <div className="panel-heading">
            <div>
              <h2>Najlepsze czasy</h2>
            </div>
          </div>
          <div className="panel-body">
            {options.length ? (
              <SearchSelect
                label="Auto i tor"
                value={combo}
                options={options}
                onChange={setCombo}
              />
            ) : (
              <p className="muted">
                Ranking pojawi się po pierwszym zaliczonym okrążeniu. Okrążenie
                z wyjazdem z boksu się nie liczy.
              </p>
            )}
            {board.length > 0 && (
              <table className="classification">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Kursant</th>
                    <th>Czas</th>
                    <th>Strata</th>
                    <th>Okr.</th>
                    <th>Data</th>
                  </tr>
                </thead>
                <tbody>
                  {board.map((r) => (
                    <tr
                      key={r.trainee_id}
                      className={r.rank === 1 ? "finished" : ""}
                    >
                      <td>{r.rank === 1 ? <Trophy size={14} /> : r.rank}</td>
                      <td>{r.name}</td>
                      <td className="mono">{ms(r.best_ms)}</td>
                      <td className="mono">
                        {r.rank === 1 ? "—" : signed(r.gap_ms)}
                      </td>
                      <td>{r.laps}</td>
                      <td>{r.date ? date(r.date) : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </section>
        <section className="panel">
          <div className="panel-heading">
            <div>
              <h2>Rekordy i osiągnięcia</h2>
            </div>
          </div>
          <div className="panel-body">
            {privileged && (
              <SearchSelect
                label="Kursant"
                value={trainee}
                options={data.trainees.map((t) => ({
                  value: t.id,
                  label: t.name,
                  detail: t.email,
                }))}
                onChange={setTrainee}
              />
            )}
            {profile && (
              <>
                <div className="profile-stats">
                  <div>
                    <Timer size={15} />
                    <b>{profile.stats.laps}</b> okrążeń
                  </div>
                  <div>
                    <b>{profile.stats.valid_laps}</b> zaliczonych
                  </div>
                  <div>
                    <b>{profile.stats.distance_km}</b> km
                  </div>
                  <div>
                    <b>{profile.stats.sessions}</b> sesji
                  </div>
                </div>
                <h3>Rekordy osobiste</h3>
                {profile.records.length ? (
                  <ul className="records">
                    {profile.records.map((r) => (
                      <li key={`${r.track}|${r.layout}|${r.car}|${r.cond}`}>
                        <CarThumb car={r.car} />
                        <div>
                          <b>{r.track_name || r.track}</b>
                          <small>
                            {data.carNames[r.car] ?? r.car}
                            {r.cond === "wet" ? " · mokro" : ""}
                          </small>
                        </div>
                        <Sparkline points={r.progress.map((p) => p.time_ms)} />
                        <div className="record-time">
                          <span className="mono">{ms(r.best_ms)}</span>
                          {r.void && r.void.time_ms < r.best_ms && (
                            <small className="uncounted">
                              {ms(r.void.time_ms)} niezaliczone:{" "}
                              {reasonText(r.void.reason)}
                            </small>
                          )}
                          <small>
                            {r.rank ? `${r.rank}. z ${r.drivers}` : ""}
                          </small>
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted">Brak zaliczonych okrążeń.</p>
                )}
                {profile.uncounted.length > 0 && (
                  <>
                    <h3>
                      Jeszcze bez zaliczonego okrążenia{" "}
                      <Tip>
                        Na tych torach jest już czas, ale każde okrążenie
                        złamało zasady zaliczania. Przejedź jedno czysto, a
                        trafi do rankingu.
                      </Tip>
                    </h3>
                    <ul className="records">
                      {profile.uncounted.map((r) => (
                        <li key={`${r.track}|${r.layout}|${r.car}|${r.cond}`}>
                          <CarThumb car={r.car} />
                          <div>
                            <b>{r.track_name || r.track}</b>
                            <small>{data.carNames[r.car] ?? r.car}</small>
                          </div>
                          <div className="record-time">
                            <span className="mono uncounted">
                              {ms(r.time_ms)}
                            </span>
                            <small>{reasonText(r.reason)}</small>
                          </div>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                {profile.races.length > 0 && (
                  <>
                    <h3>Wyścigi</h3>
                    <ul className="records">
                      {profile.races.map((r) => (
                        <li key={r.run_id}>
                          <CarThumb car={r.car} />
                          <div>
                            <b>{r.track_name}</b>
                            <small>
                              {date(r.date)} · {data.carNames[r.car] ?? r.car}
                            </small>
                          </div>
                          <div className="record-time">
                            <span>
                              {r.position <= 3 && <Medal size={14} />}{" "}
                              {r.position}. miejsce
                            </span>
                            <small>z {r.drivers}</small>
                          </div>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                <h3>Osiągnięcia</h3>
                <div className="achievements">
                  {profile.achievements.map((a) => (
                    <div key={a.title} className={a.done ? "done" : ""}>
                      <Award size={18} />
                      <b>{a.title}</b>
                      <small>{a.desc}</small>
                      {!a.done && a.progress && <em>{a.progress}</em>}
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        </section>
      </div>
      <ProgressPanel
        trainee={trainee}
        name={
          privileged
            ? (data.trainees.find((t) => t.id === trainee)?.name ?? "")
            : ""
        }
        combo={combo}
        comboLabel={options.find((o) => o.value === combo)?.label ?? ""}
        version={version}
        onOpen={onAnalysis}
      />
    </>
  );
}
