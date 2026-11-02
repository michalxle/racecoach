/** Stanowiska i sesje: aktywne sesje, mapa na żywo, stan pogody i serwera, przygotowanie i szybki przejazd. */
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  ArrowRight,
  Flag,
  Gauge,
  Monitor,
  Play,
  Plus,
  SlidersHorizontal,
  Square,
  MessageSquare,
  Layers,
  Users,
  Wifi,
  X,
  ListOrdered,
  SkipForward,
  Save,
} from "lucide-react";
import { api, date, lapTime, post, statusNames } from "./api";
import { ExerciseForm } from "./content";
import { Classification, CoachLive } from "./coaching";
import type { Data, Run, SessionTemplate, Station } from "./types";
import { carColors, Meter, TrackMap } from "./visuals";
import type { MapCar } from "./visuals";
import {
  empty,
  modeName,
  Badge,
  Initials,
  Empty,
  Button,
  PageIntro,
  weatherText,
  changeLabels,
} from "./ui";
import type { Modal } from "./ui";

export function Stations({
  data,
  onModal,
  action,
  pending,
  weatherAvailable,
}: {
  data: Data;
  onModal: (m: Modal) => void;
  action: (path: string, body?: unknown, message?: string) => Promise<void>;
  pending: boolean;
  weatherAvailable: boolean;
}) {
  const activeRuns = data.runs.filter(
    (r) => !["completed", "interrupted"].includes(r.status),
  );
  return (
    <>
      <PageIntro
        eyebrow="POŁĄCZONE STANOWISKA"
        title="Gotowość pod kontrolą."
        description="Przygotuj zajęcia, sprawdź sprzęt i rozpocznij sesję po potwierdzeniu stanowisk."
      >
        <Button secondary onClick={() => onModal({ kind: "pair" })}>
          <Plus size={16} />
          Zarejestruj agenta
        </Button>
        <Button secondary onClick={() => onModal({ kind: "quick" })}>
          <Gauge size={16} />
          Szybki przejazd
        </Button>
        <Button onClick={() => onModal({ kind: "run" })}>
          <Play size={16} />
          Przygotuj sesję
        </Button>
      </PageIntro>
      {!!activeRuns.length && (
        <section className="panel run-panel">
          <div className="panel-heading">
            <h2>Aktywne sesje</h2>
            <span className="muted">
              Gotowość jest potwierdzana przez agentów
            </span>
          </div>
          {activeRuns.map((r) => (
            <div key={r.id}>
              <div className="run-row">
                <div className="run-icon">
                  <Flag size={20} />
                </div>
                <div className="run-description">
                  <strong>{r.title}</strong>
                  <span>
                    {modeName(r.mode)} ·{" "}
                    {r.participants.map((p) => p.trainee_name).join(", ")}
                  </span>
                  <div className="run-members">
                    {r.participants.map((p) => (
                      <span key={p.id}>
                        {p.station_name}: {statusNames[p.status] || p.status}
                      </span>
                    ))}
                  </div>
                  <RunTags run={r} />
                  <ServerState run={r} />
                  <WeatherState run={r} />
                </div>
                <Badge status={r.status} />
                {!r.standings?.length &&
                  r.classification &&
                  r.classification.length > 0 && (
                    <div className="run-classification">
                      <span className="eyebrow">
                        Wyścig · {r.scenario.race_laps} okr.
                      </span>
                      <Classification rows={r.classification} />
                    </div>
                  )}
                <div className="row-actions">
                  {r.status === "ready" && (
                    <button
                      className="button small"
                      disabled={pending}
                      onClick={() =>
                        action(
                          `/runs/${r.id}/start`,
                          {},
                          "Start zlecony. Oczekiwanie na potwierdzenie gry.",
                        )
                      }
                    >
                      <Play size={14} />
                      Start
                    </button>
                  )}
                  <button
                    className="button secondary small"
                    disabled={pending || r.status === "stopping"}
                    onClick={() =>
                      action(
                        `/runs/${r.id}/stop`,
                        {},
                        "Zatrzymanie zlecone do stanowisk.",
                      )
                    }
                  >
                    <Square size={13} />
                    Zakończ
                  </button>
                  {r.status === "running" &&
                    r.scenario.grid_start &&
                    !!r.scenario.race_laps &&
                    !r.race_started && (
                      <button
                        className="button small race-go"
                        disabled={pending}
                        title="Wszyscy na starcie? Sygnał rusza odliczanie na stanowiskach (na serwerze AC – start sesji wyścigowej)."
                        onClick={() =>
                          action(
                            `/runs/${r.id}/race/start`,
                            {},
                            "Sygnał startu wysłany do stanowisk.",
                          )
                        }
                      >
                        <Flag size={14} />
                        Start wyścigu
                      </button>
                    )}
                  {r.status === "running" && (
                    <button
                      className="button secondary small"
                      onClick={() => onModal({ kind: "weather", id: r.id })}
                      disabled={
                        pending || !(r.weather_control ?? weatherAvailable)
                      }
                      title={
                        (r.weather_control ?? weatherAvailable)
                          ? undefined
                          : r.mode === "individual"
                            ? "Stanowisko nie zgłasza Custom Shaders Patch z WeatherFX; zmiana pogody podczas jazdy jest niedostępna."
                            : "Sesja grupowa: zmiana pogody podczas jazdy wymaga AssettoServer (START-RaceCoach.bat -AcServer) albo mostu pogodowego."
                      }
                    >
                      Zmień warunki
                    </button>
                  )}
                </div>
              </div>
              {r.standings && r.standings.length > 0 && <Standings run={r} />}
              {["starting", "running"].includes(r.status) && (
                <LiveRunMap run={r} stations={data.stations} />
              )}
            </div>
          ))}
        </section>
      )}
      <div className="station-grid">
        {data.stations.map((s) => {
          const t = s.state.telemetry,
            h = s.state.hardware;
          return (
            <section key={s.id} className="panel station-card">
              <div className="panel-heading">
                <div className="station-title">
                  <Monitor size={23} />
                  <div>
                    <h2>{s.name}</h2>
                    <span>
                      {s.simulated ? "Agent demonstracyjny" : "Agent Windows"}
                    </span>
                  </div>
                </div>
                <Badge
                  status={s.online ? s.state.game : "error"}
                  label={!s.online ? "Offline" : undefined}
                />
              </div>
              <div className="station-driver">
                {s.attempt ? (
                  <>
                    <Initials name={s.attempt.trainee_name} />
                    <div>
                      <strong>{s.attempt.trainee_name}</strong>
                      <span>Przypisany kursant</span>
                    </div>
                  </>
                ) : (
                  <>
                    <div className="avatar empty-avatar">
                      <Users size={17} />
                    </div>
                    <div>
                      <strong>Stanowisko dostępne</strong>
                      <span>Przypisz kursanta podczas przygotowania sesji</span>
                    </div>
                  </>
                )}
              </div>
              <div className="station-readout">
                <div>
                  <span>Prędkość</span>
                  <strong>
                    {s.online && s.state.game === "live" && t
                      ? Math.round(t.speed)
                      : "—"}
                    <small> km/h</small>
                  </strong>
                </div>
                <div>
                  <span>Bieg</span>
                  <strong>
                    {s.online && s.state.game === "live" && t
                      ? t.gear || "N"
                      : "—"}
                  </strong>
                </div>
                <div>
                  <span>Obroty</span>
                  <strong>
                    {s.online && s.state.game === "live" && t
                      ? Math.round(t.rpm).toLocaleString("pl-PL")
                      : "—"}
                    <small> rpm</small>
                  </strong>
                </div>
              </div>
              {s.online && s.state.coach && <CoachLive coach={s.state.coach} />}
              <div className="station-inputs">
                <Meter
                  label="Gaz"
                  value={s.state.game === "live" ? t?.throttle || 0 : 0}
                  color="green"
                />
                <Meter
                  label="Hamulec"
                  value={s.state.game === "live" ? t?.brake || 0 : 0}
                />
              </div>
              <div className="hardware-summary">
                <span>
                  <span className={h?.connected ? "green-dot" : "gray-dot"} />
                  {h?.firmware ||
                    (h?.connected
                      ? "Baza podłączona"
                      : "Brak połączonej bazy DD")}
                </span>
                <strong>
                  {h?.degrees ?? "—"}° <i /> {h?.strength ?? "—"}%
                </strong>
              </div>
              {(s.state.error || h?.error) && (
                <div className="notice error">{s.state.error || h?.error}</div>
              )}
              {h?.controllers?.map((c) => (
                <div key={c.id} className="controller-row">
                  <span>{c.name}</span>
                  <span>
                    Osie:{" "}
                    {c.axes.map((v) => Math.round(v * 100) + "%").join(" / ")} ·
                    Przyciski: {c.buttons}
                  </span>
                </div>
              ))}
              <StationQueue
                station={s}
                data={data}
                action={action}
                pending={pending}
              />
              <div className="station-card-footer">
                <span>
                  <Wifi size={13} />
                  {s.last_seen ? date(s.last_seen) : "Brak sygnału"}
                </span>
                <button
                  className="text-button"
                  disabled={
                    !s.online ||
                    s.state.game !== "idle" ||
                    !!s.attempt ||
                    !s.state.capabilities?.includes("hardware.profile")
                  }
                  onClick={() => onModal({ kind: "profile", id: s.id })}
                >
                  <SlidersHorizontal size={14} />
                  Profil DD
                </button>
                {!s.simulated && (
                  <>
                    <button
                      className="text-button"
                      disabled={!s.online}
                      onClick={() => onModal({ kind: "message", id: s.id })}
                    >
                      <MessageSquare size={14} />
                      Wiadomość
                    </button>
                    <a
                      className="text-button"
                      href={`/overlay/${encodeURIComponent(s.id)}`}
                      target="_blank"
                      rel="noreferrer"
                      title="Podgląd i układ nakładek w grze"
                    >
                      <Layers size={14} />
                      Nakładki
                    </a>
                  </>
                )}
              </div>
            </section>
          );
        })}
      </div>
      {!data.stations.length && (
        <section className="panel">
          <Empty title="Połącz pierwszego agenta">
            Token stanowiska otrzymasz po wybraniu „Zarejestruj agenta”.
          </Empty>
        </section>
      )}
    </>
  );
}

/** Ostatnia zmiana pogody: żądane wartości i stan każdego stanowiska/serwera z odczytem z gry. */
export function WeatherState({ run }: { run: Run }) {
  const change = run.weather?.changes?.[0];
  if (!change) return null;
  return (
    <div className={`weather-state ${change.state}`}>
      <strong>
        Pogoda: {weatherText(change.target)} —{" "}
        {changeLabels[change.state] ?? change.state}
      </strong>
      {change.rows.map((row) => (
        <span key={row.station_id ?? "server"} className={`ws-${row.state}`}>
          {row.name}: {row.label}
          {row.sim ? ` (gra: ${weatherText(row.sim)})` : ""}
          {row.reason ? ` – ${row.reason}` : ""}
        </span>
      ))}
    </div>
  );
}

/** Stan zarządzanego serwera AC: czy działa i czy ustawił warunki startowe. */
export function ServerState({ run }: { run: Run }) {
  if (!run.server) return null;
  const rain = run.server.rain?.state;
  const text = !run.server.alive
    ? "Serwer AC nie działa – sprawdź server.log"
    : rain === "pending"
      ? "Serwer AC ustawia warunki startowe…"
      : rain === "failed"
        ? `Serwer AC nie ustawił warunków: ${run.server.rain?.error ?? ""}`
        : "Serwer AC działa";
  const tone =
    !run.server.alive || rain === "failed"
      ? "bad"
      : rain === "pending"
        ? "wait"
        : "";
  return <div className={`server-state ${tone}`}>{text}</div>;
}

/** Cechy sesji widoczne przy aktywnej sesji: tryb grupy, kolizje, szybki przejazd. */
export function RunTags({ run }: { run: Run }) {
  const s = run.scenario;
  const tags = [
    s.quick ? "Szybki przejazd" : "",
    s.virtual_race ? "Wyścig wirtualny" : "",
    run.mode === "multiplayer" && !s.virtual_race
      ? s.collisions === false
        ? "Bez kolizji"
        : "Kolizje włączone"
      : "",
    run.mode === "multiplayer" && s.show_rivals === false
      ? "Rywale ukryci na minimapie"
      : "",
    s.conditions?.rain ? `Deszcz ${Math.round(s.conditions.rain * 100)}%` : "",
  ].filter(Boolean);
  if (!tags.length) return null;
  return (
    <div className="run-tags">
      {tags.map((t) => (
        <span key={t}>{t}</span>
      ))}
    </div>
  );
}

/** Pozycje w wyścigu na żywo: okrążenia, strata do lidera (z odczytu dystansu co ok. 1 s). */
export function Standings({ run }: { run: Run }) {
  const rows = run.standings ?? [];
  return (
    <div className="standings">
      <div className="standings-heading">
        <span className="eyebrow">
          POZYCJE NA ŻYWO · {run.scenario.race_laps} okr.
        </span>
        <span className="muted">
          {run.scenario.grid_start && !run.race_started
            ? "Rozgrzewka – czekamy na sygnał startu"
            : "Strata liczona w tym samym miejscu toru"}
        </span>
      </div>
      <table>
        <thead>
          <tr>
            <th>Poz.</th>
            <th>Kierowca</th>
            <th>Okr.</th>
            <th>Strata</th>
            <th>Najlepsze</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.attempt_id} className={row.finished ? "finished" : ""}>
              <td className="position">{row.position}</td>
              <td>
                <strong>{row.name}</strong>
                <span className="cell-sub">{row.station}</span>
              </td>
              <td>
                {row.laps}/{run.scenario.race_laps}
                {row.finished ? " 🏁" : ""}
              </td>
              <td className="time-value">
                {row.position === 1
                  ? "Lider"
                  : row.gap_s == null
                    ? "—"
                    : `+${row.gap_s.toFixed(1)} s`}
              </td>
              <td className="time-value">
                {row.best_ms ? lapTime(row.best_ms / 1000) : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Kolejka kursantów na stanowisku: kto jedzie następny i start jednym kliknięciem. */
export function StationQueue({
  station,
  data,
  action,
  pending,
}: {
  station: Station;
  data: Data;
  action: (
    path: string,
    body?: unknown,
    message?: string,
    method?: "POST" | "DELETE",
  ) => Promise<void>;
  pending: boolean;
}) {
  const scenarios = data.exercises.filter((e) => !e.archived);
  const queue = station.queue ?? [];
  const [open, setOpen] = useState(false),
    [trainee, setTrainee] = useState(data.trainees[0]?.id || ""),
    [exercise, setExercise] = useState(
      queue[queue.length - 1]?.exercise_id || scenarios[0]?.id || "",
    );
  const canStart =
    station.online && station.state.game === "idle" && !station.attempt;
  return (
    <div className="station-queue">
      <div className="station-queue-heading">
        <span>
          <ListOrdered size={14} />
          Kolejka {queue.length ? `· ${queue.length}` : ""}
        </span>
        <button
          className="text-button"
          type="button"
          onClick={() => setOpen(!open)}
        >
          <Plus size={13} />
          Dodaj
        </button>
      </div>
      {queue.length > 0 && (
        <ol>
          {queue.map((q) => (
            <li key={q.id}>
              <span>
                <strong>{q.trainee_name}</strong> · {q.exercise_title}
              </span>
              <button
                className="icon-button"
                aria-label={`Usuń ${q.trainee_name} z kolejki`}
                disabled={pending}
                onClick={() =>
                  action(`/queue/${q.id}`, {}, "Usunięto z kolejki.", "DELETE")
                }
              >
                <X size={13} />
              </button>
            </li>
          ))}
        </ol>
      )}
      {open && (
        <div className="queue-add">
          <select
            aria-label="Kursant do kolejki"
            value={trainee}
            onChange={(e) => setTrainee(e.target.value)}
          >
            {data.trainees.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
          <select
            aria-label="Scenariusz"
            value={exercise}
            onChange={(e) => setExercise(e.target.value)}
          >
            {scenarios.map((e) => (
              <option key={e.id} value={e.id}>
                {e.title}
              </option>
            ))}
          </select>
          <button
            className="button small"
            disabled={pending || !trainee || !exercise}
            onClick={() =>
              action(
                `/stations/${station.id}/queue`,
                { trainee_id: trainee, exercise_id: exercise },
                "Dodano do kolejki stanowiska.",
              )
            }
          >
            Dodaj
          </button>
        </div>
      )}
      {queue.length > 0 && (
        <button
          className="button small full"
          disabled={pending || !canStart}
          title={
            canStart
              ? "Przygotowanie i start bez drugiego kliknięcia"
              : "Stanowisko musi być wolne i online"
          }
          onClick={() =>
            action(
              `/stations/${station.id}/queue/next`,
              {},
              `Start: ${queue[0].trainee_name}. Jazda ruszy po potwierdzeniu gotowości.`,
            )
          }
        >
          <SkipForward size={14} />
          Start następnego: {queue[0].trainee_name.split(" ")[0]}
        </button>
      )}
    </div>
  );
}

/** Mapa toru z pozycjami wszystkich kierowców sesji (telemetria stanowisk, ok. 1 raz/s). */
export function LiveRunMap({
  run,
  stations,
}: {
  run: Run;
  stations: Station[];
}) {
  const track = run.scenario.track;
  if (!track?.geometry?.length) return null;
  const cars: MapCar[] = run.participants.flatMap((p, i) => {
    const station = stations.find((s) => s.id === p.station_id);
    const t =
      station?.online && station.state.game === "live"
        ? station.state.telemetry
        : undefined;
    if (!t || t.x == null || t.z == null) return [];
    return [
      {
        id: p.id,
        label: p.trainee_name.split(" ")[0],
        x: t.x,
        z: t.z,
        color: carColors[i % carColors.length],
      },
    ];
  });
  return (
    <div className="live-map">
      <TrackMap
        track={track}
        compact
        cars={cars}
        caption={
          cars.length
            ? `Na torze: ${cars.length} z ${run.participants.length} · pozycje co ok. 1 s`
            : "Pozycje pojawią się po wyjeździe na tor"
        }
      />
    </div>
  );
}

export type ParticipantRow = {
  trainee_id: string;
  station_id: string;
  plan_item_id: string;
};

export function freeStation(data: Data, rows: ParticipantRow[] = []) {
  return (
    data.stations.find(
      (s) =>
        s.online &&
        s.state.game === "idle" &&
        !s.attempt &&
        !rows.some((r) => r.station_id === s.id),
    )?.id || ""
  );
}

/** Uczestnicy sesji: kursant, stanowisko i (dla scenariusza) pozycja planu. */
export function Participants({
  data,
  rows,
  setRows,
  mode,
  exercise,
}: {
  data: Data;
  rows: ParticipantRow[];
  setRows: (rows: ParticipantRow[]) => void;
  mode: string;
  exercise?: string;
}) {
  return (
    <>
      {rows.map((row, index) => {
        const items = exercise
          ? data.plans
              .filter((p) => p.trainee_id === row.trainee_id)
              .flatMap((p) => p.items)
              .filter(
                (i) =>
                  i.exercise_id === exercise &&
                  ["either", mode].includes(i.mode) &&
                  !["passed", "skipped"].includes(i.status),
              )
          : [];
        function change(key: string, value: string) {
          setRows(
            rows.map((r, i) =>
              i === index
                ? {
                    ...r,
                    [key]: value,
                    ...(key === "trainee_id" ? { plan_item_id: "" } : {}),
                  }
                : r,
            ),
          );
        }
        return (
          <div className="participant" key={index}>
            <div className="participant-heading">
              <strong>Uczestnik {index + 1}</strong>
              {index > 0 && (
                <button
                  type="button"
                  className="icon-button"
                  aria-label="Usuń uczestnika"
                  onClick={() => setRows(rows.filter((_, i) => i !== index))}
                >
                  <X size={16} />
                </button>
              )}
            </div>
            <div className="form-grid">
              <label>
                Kursant
                <select
                  required
                  value={row.trainee_id}
                  onChange={(e) => change("trainee_id", e.target.value)}
                >
                  {data.trainees.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Stanowisko
                <select
                  required
                  value={row.station_id}
                  onChange={(e) => change("station_id", e.target.value)}
                >
                  <option value="">Wybierz gotowe stanowisko</option>
                  {data.stations.map((s) => (
                    <option
                      key={s.id}
                      value={s.id}
                      disabled={
                        !s.online || s.state.game !== "idle" || !!s.attempt
                      }
                    >
                      {s.name}
                      {!s.online ? " · offline" : s.attempt ? " · zajęte" : ""}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {exercise && (
              <label>
                Sesja z planu kursanta
                <select
                  value={row.plan_item_id}
                  onChange={(e) => change("plan_item_id", e.target.value)}
                >
                  <option value="">Próba dodatkowa, poza planem</option>
                  {items.map((i) => (
                    <option key={i.id} value={i.id}>
                      {i.sequence}. {i.title}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
        );
      })}
      {mode === "multiplayer" && (
        <button
          type="button"
          className="button secondary full"
          disabled={rows.length >= data.stations.length}
          onClick={() =>
            setRows([
              ...rows,
              {
                trainee_id:
                  data.trainees.find(
                    (t) => !rows.some((r) => r.trainee_id === t.id),
                  )?.id || "",
                station_id: freeStation(data, rows),
                plan_item_id: "",
              },
            ])
          }
        >
          <Plus size={16} />
          Dodaj uczestnika
        </button>
      )}
    </>
  );
}

export type SessionSettings = {
  mode: string;
  race: boolean;
  raceLaps: string;
  collisions: boolean;
  showRivals: boolean;
  ghost: boolean;
  voice: boolean;
  gridStart: boolean;
};

/** Tryb, rodzaj sesji i opcje sesji grupowej (kolizje, rywale na minimapie). */
export function SessionOptionsFields({
  value,
  onChange,
  onModeChange,
}: {
  value: SessionSettings;
  onChange: (value: SessionSettings) => void;
  onModeChange: (mode: string) => void;
}) {
  const set = (patch: Partial<SessionSettings>) =>
    onChange({ ...value, ...patch });
  return (
    <>
      <div className="form-grid">
        <label>
          Tryb sesji
          <select
            value={value.mode}
            onChange={(e) => {
              set({ mode: e.target.value });
              onModeChange(e.target.value);
            }}
          >
            <option value="individual">Indywidualna</option>
            <option value="multiplayer">Grupowa</option>
          </select>
        </label>
        <label>
          Rodzaj
          <select
            value={value.race ? "race" : "practice"}
            onChange={(e) => set({ race: e.target.value === "race" })}
          >
            <option value="practice">Trening na czas sesji</option>
            <option value="race">Wyścig na liczbę okrążeń</option>
          </select>
        </label>
        {value.race && (
          <label>
            Liczba okrążeń
            <input
              type="number"
              min={1}
              max={200}
              required
              value={value.raceLaps}
              onChange={(e) => set({ raceLaps: e.target.value })}
            />
          </label>
        )}
      </div>
      {value.race && (
        <p className="muted">
          Po przejechaniu zadanej liczby okrążeń stanowisko kończy sesję, a
          panel liczy klasyfikację. W trybie grupowym bez serwera AC każdy
          jedzie u siebie (wyścig wirtualny).
        </p>
      )}
      {value.race && value.mode === "multiplayer" && (
        <label className="check-row">
          <input
            type="checkbox"
            checked={value.gridStart}
            onChange={(e) => set({ gridStart: e.target.checked })}
          />
          <span>
            Start na sygnał instruktora
            <small>
              Kierowcy jadą rozgrzewkę, a wyścig rusza po kliknięciu „Start
              wyścigu”: odliczanie na stanowiskach, a na serwerze AC – przejście
              do sesji wyścigowej. Panel pokazuje pozycje i straty na żywo.
            </small>
          </span>
        </label>
      )}
      <label className="check-row">
        <input
          type="checkbox"
          checked={value.ghost}
          onChange={(e) => set({ ghost: e.target.checked })}
        />
        <span>
          Znacznik wzorca na torze
          <small>
            Półprzezroczysty pierścień ze strzałką pokazuje, gdzie w tej chwili
            okrążenia jest przejazd wzorcowy. Wymaga Custom Shaders Patch.
          </small>
        </span>
      </label>
      <label className="check-row">
        <input
          type="checkbox"
          checked={value.voice}
          onChange={(e) => set({ voice: e.target.checked })}
        />
        <span>
          Komunikaty głosowe
          <small>
            Po okrążeniu stanowisko czyta najważniejszą wskazówkę (np. „Zakręt 3
            – hamuj później”) i wiadomości instruktora.
          </small>
        </span>
      </label>
      {value.mode === "multiplayer" && (
        <>
          <label className="check-row">
            <input
              type="checkbox"
              checked={value.collisions}
              onChange={(e) => set({ collisions: e.target.checked })}
            />
            <span>
              Kolizje między autami
              <small>
                Wyłączone: tryb ducha – auta przenikają się, zostają kolizje z
                torem. Wymaga AssettoServer i CSP na stanowiskach.
              </small>
            </span>
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={value.showRivals}
              onChange={(e) => set({ showRivals: e.target.checked })}
            />
            <span>
              Pozostali kierowcy na minimapie w grze
              <small>
                Niebieskie kropki z imionami w nakładce RaceCoach. Panel zawsze
                pokazuje wszystkich na mapie sesji.
              </small>
            </span>
          </label>
        </>
      )}
    </>
  );
}

export const sessionBody = (o: SessionSettings, rows: ParticipantRow[]) => ({
  mode: o.mode,
  race_laps: o.race ? Number(o.raceLaps) : null,
  collisions: o.mode !== "multiplayer" || o.collisions,
  show_rivals: o.showRivals,
  ghost: o.ghost,
  voice: o.voice,
  grid_start: o.race && o.mode === "multiplayer" && o.gridStart,
  participants: rows.map((r) => ({
    ...r,
    plan_item_id: r.plan_item_id || null,
  })),
});

export const defaultSession: SessionSettings = {
  mode: "individual",
  race: false,
  raceLaps: "5",
  collisions: true,
  showRivals: true,
  ghost: true,
  voice: false,
  gridStart: false,
};

export function RunForm({
  data,
  onSubmit,
  onClose,
}: {
  data: Data;
  onSubmit: (body: unknown) => Promise<unknown>;
  onClose: () => void;
}) {
  const available = data.exercises.filter((e) => !e.archived);
  const [exercise, setExercise] = useState(available[0]?.id || ""),
    [options, setOptions] = useState<SessionSettings>(defaultSession),
    [rows, setRows] = useState<ParticipantRow[]>([
      {
        trainee_id: data.trainees[0]?.id || "",
        station_id: freeStation(data),
        plan_item_id: "",
      },
    ]),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [templates, setTemplates] = useState<SessionTemplate[]>([]),
    [templateName, setTemplateName] = useState(""),
    [saved, setSaved] = useState("");
  const selected = available.find((e) => e.id === exercise);
  useEffect(() => {
    api<SessionTemplate[]>("/session-templates")
      .then(setTemplates)
      .catch(() => {});
  }, []);
  function applyTemplate(id: string) {
    const t = templates.find((t) => t.id === id);
    if (!t) return;
    const o = t.options as Partial<SessionSettings> & { exercise_id?: string };
    setOptions({ ...defaultSession, ...o, mode: t.mode });
    if (o.exercise_id && available.some((e) => e.id === o.exercise_id))
      setExercise(o.exercise_id);
    setRows(
      t.participants.map((p) => ({
        trainee_id: p.trainee_id,
        station_id: p.station_id,
        plan_item_id: "",
      })),
    );
    setTemplateName(t.name);
  }
  async function saveTemplate() {
    setError("");
    try {
      const result = await post<{ replaced: boolean }>("/session-templates", {
        name: templateName.trim(),
        mode: options.mode,
        participants: rows.map(({ trainee_id, station_id }) => ({
          trainee_id,
          station_id,
        })),
        options: { ...options, exercise_id: exercise },
      });
      setTemplates(await api<SessionTemplate[]>("/session-templates"));
      setSaved(result.replaced ? "Szablon zaktualizowany" : "Szablon zapisany");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await onSubmit({ exercise_id: exercise, ...sessionBody(options, rows) });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={save}>
      {templates.length > 0 && (
        <label>
          Szablon sesji
          <select
            defaultValue=""
            onChange={(e) => applyTemplate(e.target.value)}
          >
            <option value="" disabled>
              Wczytaj zapisany skład i ustawienia…
            </option>
            {templates.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name} · {t.participants.length} os.
              </option>
            ))}
          </select>
        </label>
      )}
      <label>
        Ćwiczenie
        <select
          required
          value={exercise}
          onChange={(e) => {
            setExercise(e.target.value);
            setRows(rows.map((r) => ({ ...r, plan_item_id: "" })));
          }}
        >
          {available.map((e) => (
            <option key={e.id} value={e.id}>
              {e.title} · {e.track_name}
            </option>
          ))}
        </select>
      </label>
      <SessionOptionsFields
        value={options}
        onChange={setOptions}
        onModeChange={() => setRows(rows.slice(0, 1))}
      />
      {selected && (
        <div className="session-preview">
          <Flag size={18} />
          <span>
            {data.carNames[selected.car] ?? selected.car} · {selected.duration}{" "}
            min · {selected.conditions.air_temp}°C ·{" "}
            {selected.conditions.rain ? "deszcz" : "sucho"}
          </span>
        </div>
      )}
      <Participants
        data={data}
        rows={rows}
        setRows={setRows}
        mode={options.mode}
        exercise={exercise}
      />
      <p className="muted">
        Agent sprawdzi zawartość i gotowość. Przy sesji grupowej wszyscy
        uczestnicy korzystają z tego samego scenariusza.
      </p>
      <div className="template-save">
        <input
          aria-label="Nazwa szablonu"
          placeholder="Nazwa szablonu, np. Grupa wtorkowa"
          value={templateName}
          onChange={(e) => {
            setTemplateName(e.target.value);
            setSaved("");
          }}
        />
        <button
          type="button"
          className="button secondary small"
          disabled={templateName.trim().length < 2}
          onClick={saveTemplate}
        >
          <Save size={14} />
          Zapisz jako szablon
        </button>
        {saved && <span className="muted">{saved}</span>}
      </div>
      {error && (
        <div className="notice error" role="alert">
          {error}
        </div>
      )}
      <div className="dialog-actions">
        <button type="button" className="button secondary" onClick={onClose}>
          Anuluj
        </button>
        <button className="button" disabled={busy || !available.length}>
          {busy ? "Zlecanie…" : "Przygotuj stanowiska"}
          <ArrowRight size={16} />
        </button>
      </div>
    </form>
  );
}

/** Szybki przejazd: tor, auto i warunki bez zapisywania scenariusza. */
export function QuickRunForm({
  data,
  onSubmit,
  onClose,
}: {
  data: Data;
  onSubmit: (body: unknown) => Promise<unknown>;
  onClose: () => void;
}) {
  const [options, setOptions] = useState<SessionSettings>(defaultSession),
    [rows, setRows] = useState<ParticipantRow[]>([
      {
        trainee_id: data.trainees[0]?.id || "",
        station_id: freeStation(data),
        plan_item_id: "",
      },
    ]);
  return (
    <ExerciseForm
      data={data}
      quick
      onClose={onClose}
      submitLabel="Przygotuj stanowiska"
      onSubmit={(body) =>
        onSubmit({
          track_id: body.track_id,
          car: body.car,
          duration: body.duration,
          conditions: body.conditions,
          title: `Szybki przejazd · ${body.title}`.slice(0, 150),
          ...sessionBody(options, rows),
        })
      }
      extra={
        <>
          <SessionOptionsFields
            value={options}
            onChange={setOptions}
            onModeChange={() => setRows(rows.slice(0, 1))}
          />
          <Participants
            data={data}
            rows={rows}
            setRows={setRows}
            mode={options.mode}
          />
        </>
      }
      note={
        <p className="muted">
          Szybki przejazd nie trafia do listy scenariuszy, ale okrążenia liczą
          się do rankingów auta i toru, a przejazd jest w historii i analizie.
        </p>
      }
    />
  );
}
