/** Stanowiska i sesje: aktywne sesje, mapa na żywo, stan pogody i serwera, przygotowanie i szybki przejazd. */
import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import {
  ArrowRight,
  Flag,
  Gauge,
  Monitor,
  Play,
  Plus,
  SlidersHorizontal,
  MessageSquare,
  Package,
  Layers,
  Users,
  Wifi,
  X,
  ListOrdered,
  LogIn,
  SkipForward,
  Save,
  Trash2,
  Settings,
  Tv,
} from "lucide-react";
import { api, date, lapTime, post } from "./api";
import { CarSettingsSection, ExerciseForm } from "./content";
import { CoachLive } from "./coaching";
import { OpenRooms, SeatGroupDialog } from "./classes";
import { ReplayControls } from "./gamereplay";
import { HallLinkDialog } from "./halllink";
import { CarLiveControls } from "./livecar";
import { TalkButton } from "./talk";
import { PackagesDialog, StationReadiness } from "./packages";
import { StationManage } from "./stationadmin";
import { RecentRuns, RunCard } from "./runs";
import type { Action } from "./runs";
import type { CarSettings, Data, Run, SessionTemplate, Station } from "./types";
import { confirmDialog, Tip } from "./dialogs";
import { carColors, Meter, TrackMap } from "./visuals";
import type { MapCar } from "./visuals";
import {
  Badge,
  Initials,
  Empty,
  Button,
  PageIntro,
  canRain,
  NO_RAIN,
  SKY_ONLY,
  skyOnly,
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
  onAnalysis,
  notify,
}: {
  data: Data;
  onModal: (m: Modal) => void;
  action: Action;
  pending: boolean;
  weatherAvailable: boolean;
  onAnalysis: (attemptId: string) => void;
  notify: (text: string, error?: boolean) => void;
}) {
  const activeRuns = data.runs.filter(
    (r) => !["completed", "interrupted"].includes(r.status),
  );
  const [managed, setManaged] = useState<string | null>(null);
  const [packages, setPackages] = useState(false);
  const [hall, setHall] = useState(false);
  const [group, setGroup] = useState(false);
  const managedStation = data.stations.find((s) => s.id === managed);
  return (
    <>
      <PageIntro title="Stanowiska">
        <Button secondary onClick={() => onModal({ kind: "pair" })}>
          <Plus size={16} />
          Dodaj stanowisko
        </Button>
        <Button secondary onClick={() => setHall(true)}>
          <Tv size={16} />
          Widok sali
        </Button>
        <Button secondary onClick={() => setPackages(true)}>
          <Package size={16} />
          Pakiety i serwer
        </Button>
        <Button secondary onClick={() => setGroup(true)}>
          <Users size={16} />
          Posadź grupę
        </Button>
        <Button secondary onClick={() => onModal({ kind: "quick" })}>
          <Gauge size={16} />
          Szybki przejazd
        </Button>
        <Button onClick={() => onModal({ kind: "run" })}>
          <Play size={16} />
          Nowa sesja
        </Button>
      </PageIntro>
      {hall && (
        <HallLinkDialog onClose={() => setHall(false)} notify={notify} />
      )}
      {group && (
        <SeatGroupDialog
          data={data}
          onClose={() => setGroup(false)}
          notify={notify}
        />
      )}
      <OpenRooms key={String(group)} data={data} notify={notify} />
      {!!activeRuns.length && (
        <section className="run-list" aria-label="Trwające sesje">
          {activeRuns.map((r) => (
            <RunCard
              key={r.id}
              run={r}
              data={data}
              action={action}
              pending={pending}
              onModal={onModal}
              weatherAvailable={weatherAvailable}
              notify={notify}
            />
          ))}
        </section>
      )}
      <RecentRuns
        data={data}
        action={action}
        pending={pending}
        onAnalysis={onAnalysis}
      />
      <div className="station-grid">
        {data.stations.map((s) => {
          const t = s.state.telemetry,
            h = s.state.hardware;
          return (
            <section
              key={s.id}
              className={`panel station-card ${s.state.game === "live" && !s.state.replay ? "" : "parked"}`}
            >
              <div className="panel-heading">
                <div className="station-title">
                  <Monitor size={23} />
                  <div>
                    <h2>{s.name}</h2>
                    <span>
                      {s.description ||
                        (s.simulated
                          ? "Stanowisko demonstracyjne"
                          : "Komputer z grą")}
                    </span>
                  </div>
                </div>
                <Badge
                  status={
                    !s.online
                      ? "error"
                      : s.state.replay
                        ? "replay"
                        : s.state.game
                  }
                  label={!s.online ? "Offline" : undefined}
                />
              </div>
              <div className="station-driver">
                {s.online && s.state.replay ? (
                  <>
                    <Initials name={s.state.replay.driver || "?"} />
                    <div>
                      <strong>{s.state.replay.driver || "Przejazd"}</strong>
                      <span>
                        Odtwarzany przejazd
                        {s.state.replay.title
                          ? `: ${s.state.replay.title}`
                          : ""}
                      </span>
                    </div>
                  </>
                ) : s.attempt ? (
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
                      <strong>Stanowisko wolne</strong>
                      <span>
                        {s.online
                          ? "Gotowe na kolejnego kursanta"
                          : "Uruchom START-Stanowisko.bat na tym komputerze"}
                      </span>
                    </div>
                    {s.online && s.state.game === "idle" && (
                      <button
                        className="button small station-new"
                        onClick={() => onModal({ kind: "run", id: s.id })}
                      >
                        <Play size={13} />
                        Nowa sesja
                      </button>
                    )}
                  </>
                )}
              </div>
              {s.online && s.state.replay && (
                <div className="station-replay">
                  <ReplayControls
                    stationId={s.id}
                    cameras={s.state.replay.cameras}
                  />
                </div>
              )}
              {s.session && (
                <SignedIn
                  station={s}
                  data={data}
                  action={action}
                  pending={pending}
                />
              )}
              <StationReadiness station={s} notify={notify} />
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
              {s.online && !s.simulated && (
                <div className="talk-row">
                  <TalkButton stations={[s.id]} notify={notify} />
                  {s.state.voice?.microphone === false && (
                    <span className="muted">
                      Bez mikrofonu: kursant słyszy, ale nie odpowie
                    </span>
                  )}
                </div>
              )}
              {s.online && s.state.coach && <CoachLive coach={s.state.coach} />}
              {s.online && (
                <CarLiveControls
                  station={s}
                  action={action}
                  pending={pending}
                />
              )}
              <div className="station-inputs">
                <Meter
                  label="Gaz"
                  value={s.state.game === "live" ? t?.throttle || 0 : 0}
                  color="throttle"
                />
                <Meter
                  label="Hamulec"
                  value={s.state.game === "live" ? t?.brake || 0 : 0}
                />
              </div>
              <div className="hardware-summary">
                <span>
                  <span className={h?.connected ? "green-dot" : "gray-dot"} />
                  {h?.connected
                    ? h.firmware || "Baza podłączona"
                    : "Ustawienia bazy DD z panelu: brak połączenia"}
                </span>
                <strong>
                  {h?.degrees ?? "—"}° <i /> {h?.strength ?? "—"}%
                </strong>
              </div>
              {s.online && h?.estop && (
                <div className="notice error">
                  Zatrzymanie awaryjne bazy – kierownica nie ma momentu. Zwolnij
                  grzybek i skasuj zatrzymanie w DD Control na stanowisku
                  (najpierw zamknij agenta).
                </div>
              )}
              {s.online && s.state.voice?.problem && (
                <div className="notice warning">
                  Głos: {s.state.voice.problem}
                </div>
              )}
              {(s.state.error || h?.error) && (
                <div className="notice error">{s.state.error || h?.error}</div>
              )}
              {s.online && h?.game_controllers && (
                <div className="controller-row">
                  <span>Kierownica i pedały w grze</span>
                  <span>
                    {h.game_controllers.map((c) => c.name).join(", ") ||
                      "niepodłączone"}
                  </span>
                </div>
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
                  onClick={() => setManaged(s.id)}
                  title="Nazwa, opis, token i usuwanie stanowiska"
                >
                  <Settings size={14} />
                  Zarządzaj
                </button>
                <button
                  className="text-button"
                  disabled={
                    !s.online ||
                    s.state.game !== "idle" ||
                    !!s.attempt ||
                    !s.state.capabilities?.includes("hardware.profile")
                  }
                  title={
                    s.state.capabilities?.includes("hardware.profile")
                      ? "Kąt obrotu i siła bazy"
                      : "Baza kierownicy nie jest podłączona – ustawienia i wskazówki w zakładce Sterowanie"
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
      {packages && (
        <PackagesDialog
          stations={data.stations}
          notify={notify}
          onClose={() => setPackages(false)}
        />
      )}
      {managedStation && (
        <StationManage
          station={managedStation}
          action={action}
          pending={pending}
          onClose={() => setManaged(null)}
        />
      )}
      {!data.stations.length && (
        <section className="panel">
          <Empty title="Dodaj pierwsze stanowisko">
            Kliknij „Dodaj stanowisko”, a panel pokaże token do wpisania na
            komputerze z grą.
          </Empty>
        </section>
      )}
    </>
  );
}

/** Ostatnia zmiana pogody: żądane wartości i stan każdego stanowiska/serwera z odczytem z gry. */
export function WeatherState({ run }: { run: Run }) {
  const change = run.weather?.changes?.[0];
  const w = run.weather;
  if (!change) {
    // Bez zmian w trakcie jazdy mówimy o pogodzie tylko wtedy, gdy gra pokazuje co innego niż scenariusz.
    if (!w?.requested || w.confirmed !== false || !w.readings?.length)
      return null;
    return (
      <div className="weather-state uncertain">
        <strong>W grze jest inaczej, niż zakłada scenariusz</strong>
        <span>Scenariusz: {weatherText(w.requested)}</span>
        <span>W grze: {weatherText(w.current)}</span>
      </div>
    );
  }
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
          {run.race?.stage === "practice"
            ? "Rozgrzewka – czekamy na sygnał startu"
            : run.race?.stage === "qualify"
              ? "Kwalifikacje – wyścig jeszcze się nie zaczął"
              : run.race?.provisional
                ? "Wynik wstępny – kary czekają na decyzję"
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
                <span className="cell-sub">
                  {row.station}
                  {row.penalty_s ? ` · kary: +${row.penalty_s} s` : ""}
                </span>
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
  // Własne ustawienia auta kierowcy; brak = jak w scenariuszu.
  car_settings?: CarSettings | null;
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

/** Przed startem: czy wybrane stanowisko ma auto i tor, dosięga serwera i czego na nim zabraknie. */
function StationFit({
  data,
  row,
  mode,
  exercise,
}: {
  data: Data;
  row: ParticipantRow;
  mode: string;
  exercise?: string;
}) {
  const station = data.stations.find((s) => s.id === row.station_id);
  if (!station || station.simulated) return null;
  const scenario = data.exercises.find((e) => e.id === exercise);
  const track = data.tracks.find((t) => t.id === scenario?.track_id);
  const catalog = station.state.catalog;
  const lacks =
    scenario && track && catalog
      ? [
          !catalog.includes(`car:${scenario.car}`) &&
            `auta ${data.carNames[scenario.car] ?? scenario.car}`,
          !catalog.includes(`track:${track.game_id}:${track.layout}`) &&
            `toru ${track.name}`,
        ].filter(Boolean)
      : [];
  const ready =
    mode === "multiplayer"
      ? station.readiness?.group
      : station.readiness?.individual;
  return (
    <div className="station-fit">
      {lacks.length > 0 ? (
        <p className="bad">
          Na tym stanowisku nie ma {lacks.join(" i ")}. Zainstaluj je w grze na
          tym komputerze albo wybierz inny scenariusz.
        </p>
      ) : (
        scenario && <p className="good">Auto i tor są na tym stanowisku.</p>
      )}
      {ready && ready.state !== "ready" && (
        <p className={ready.state === "not_ready" ? "bad" : "warn"}>
          {ready.text}
        </p>
      )}
    </div>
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
  const rain = !!data.exercises.find((e) => e.id === exercise)?.conditions.rain;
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
                        !s.online ||
                        s.state.game !== "idle" ||
                        !!s.attempt ||
                        (rain && !canRain(s))
                      }
                    >
                      {s.name}
                      {!s.online
                        ? " · offline"
                        : s.attempt
                          ? " · zajęte"
                          : rain && !canRain(s)
                            ? " · bez deszczu"
                            : rain && skyOnly(s)
                              ? " · deszcz tylko na niebie"
                              : ""}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <StationFit data={data} row={row} mode={mode} exercise={exercise} />
            <CarSettingsSection
              label="Ustawienia auta tego kierowcy"
              offLabel="Jak w scenariuszu"
              onLabel="Własne (opony, zużycie, paliwo, uszkodzenia, asysty)"
              value={row.car_settings ?? null}
              base={data.exercises.find((e) => e.id === exercise)?.car_settings}
              onChange={(car_settings) =>
                setRows(
                  rows.map((r, i) =>
                    i === index ? { ...r, car_settings } : r,
                  ),
                )
              }
              hint={
                mode === "multiplayer"
                  ? "Na wspólnym serwerze mieszankę opon i asysty każdy kierowca może mieć własne; zużycie opon, paliwa i uszkodzenia są wspólne dla wszystkich (różne wartości wymagają wyścigu wirtualnego, bez serwera)."
                  : "Te ustawienia zastępują ustawienia auta ze scenariusza tylko dla tego kierowcy."
              }
            />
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
  autoStart: boolean;
  pitTime: string;
  qualify: boolean;
  qualifyMin: string;
  requiredStop: boolean;
};

function Check({
  checked,
  onChange,
  title,
  children,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  title: string;
  children: ReactNode;
}) {
  return (
    <label className="check-row">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span>
        {title}
        <small>{children}</small>
      </span>
    </label>
  );
}

/** Tryb i rodzaj sesji, start po przygotowaniu oraz zwinięte opcje dodatkowe. */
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
  const group = value.mode === "multiplayer";
  return (
    <>
      <div className="segmented" role="radiogroup" aria-label="Tryb sesji">
        {[
          ["individual", "Indywidualna", "każdy jedzie u siebie"],
          ["multiplayer", "Grupowa", "kilku kursantów razem"],
        ].map(([id, label, hint]) => (
          <button
            type="button"
            key={id}
            role="radio"
            aria-checked={value.mode === id}
            className={value.mode === id ? "active" : ""}
            onClick={() => {
              set({ mode: id });
              onModeChange(id);
            }}
          >
            <strong>{label}</strong>
            <small>{hint}</small>
          </button>
        ))}
      </div>
      <div className="form-grid">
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
        {value.race && (
          <label>
            <span>
              Czas postoju w boksie (s){" "}
              <Tip>
                Tyle sekund dolicza się do wyniku za każdą obsługę w boksie.
                Czas jest stały, żeby szybszy komputer nie dawał przewagi.
              </Tip>
            </span>
            <input
              type="number"
              min={0}
              max={120}
              required
              value={value.pitTime}
              onChange={(e) => set({ pitTime: e.target.value })}
            />
          </label>
        )}
        <label>
          Po przygotowaniu
          <select
            value={value.autoStart ? "auto" : "wait"}
            onChange={(e) => set({ autoStart: e.target.value === "auto" })}
          >
            <option value="auto">Uruchom grę od razu</option>
            <option value="wait">Czekaj na mój „Start jazdy”</option>
          </select>
        </label>
      </div>
      {value.race && (
        <p className="muted">
          Po ostatnim okrążeniu stanowisko samo kończy jazdę, a panel liczy
          klasyfikację.
          {group &&
            " Bez serwera AC każdy jedzie u siebie (wyścig wirtualny), z serwerem – na wspólnym torze."}
        </p>
      )}
      {value.race && (
        <Check
          checked={value.requiredStop}
          onChange={(v) => set({ requiredStop: v })}
          title="Obowiązkowy postój w boksie"
        >
          Kto nie zatrzyma się w boksie, temu panel zaproponuje karę. O karze
          decydujesz Ty.
        </Check>
      )}
      {value.race && group && (
        <Check
          checked={value.qualify}
          onChange={(v) => set({ qualify: v })}
          title="Kwalifikacje przed wyścigiem"
        >
          Najlepsze czyste okrążenie ustala miejsce na starcie. Po czasie wyścig
          rusza sam. Wymaga serwera AC.
        </Check>
      )}
      {value.race && group && value.qualify && (
        <label className="qualify-time">
          Czas kwalifikacji (min)
          <input
            type="number"
            min={2}
            max={60}
            required
            value={value.qualifyMin}
            onChange={(e) => set({ qualifyMin: e.target.value })}
          />
        </label>
      )}
      {value.race && group && !value.qualify && (
        <Check
          checked={value.gridStart}
          onChange={(v) => set({ gridStart: v })}
          title="Start na sygnał instruktora"
        >
          Najpierw rozgrzewka, a wyścig rusza po kliknięciu „Start wyścigu”
          (odliczanie na stanowiskach). Na serwerze AC tak jest zawsze: wyścig
          rusza ze startem z pól. Panel pokazuje pozycje i straty na żywo.
        </Check>
      )}
      <details className="more-options">
        <summary>
          Więcej opcji
          <span className="muted">
            {[
              value.ghost ? "duch wzorca" : "",
              value.voice ? "głos" : "",
              group && !value.collisions ? "bez kolizji" : "",
            ]
              .filter(Boolean)
              .join(" · ") || "domyślne"}
          </span>
        </summary>
        <Check
          checked={value.ghost}
          onChange={(v) => set({ ghost: v })}
          title="Duch wzorca na torze"
        >
          Półprzezroczyste auto jedzie tak, jak przejazd wzorcowy w tej samej
          chwili okrążenia. Wymaga Custom Shaders Patch.
        </Check>
        <Check
          checked={value.voice}
          onChange={(v) => set({ voice: v })}
          title="Wskazówki głosowe po okrążeniu"
        >
          Po okrążeniu stanowisko mówi najważniejszą wskazówkę (np. „Zakręt 3:
          hamuj później”). Wiadomości instruktora, wezwania do boksu i zmiany
          ABS/TC są czytane zawsze.
        </Check>
        {group && (
          <>
            <Check
              checked={value.collisions}
              onChange={(v) => set({ collisions: v })}
              title="Kolizje między autami"
            >
              Po wyłączeniu auta przenikają się nawzajem, ale nadal uderzają w
              bariery. Wymaga AssettoServer i Custom Shaders Patch.
            </Check>
            <Check
              checked={value.showRivals}
              onChange={(v) => set({ showRivals: v })}
              title="Pozostali kierowcy na minimapie w grze"
            >
              Kropki z imionami w nakładce RaceCoach. Panel zawsze pokazuje
              wszystkich na mapie sesji.
            </Check>
          </>
        )}
      </details>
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
  auto_start: o.autoStart,
  pit_time_s: Number(o.pitTime),
  qualify_min:
    o.race && o.mode === "multiplayer" && o.qualify
      ? Number(o.qualifyMin)
      : null,
  required_stop: o.race && o.requiredStop,
  participants: rows.map((r) => ({
    ...r,
    plan_item_id: r.plan_item_id || null,
    car_settings: r.car_settings ?? null,
  })),
});

export const defaultSession: SessionSettings = {
  mode: "individual",
  race: false,
  raceLaps: "5",
  collisions: true,
  showRivals: true,
  ghost: true,
  voice: true,
  gridStart: false,
  autoStart: true,
  pitTime: "15",
  qualify: false,
  qualifyMin: "10",
  requiredStop: false,
};

function firstRow(data: Data, station?: string): ParticipantRow[] {
  return [
    {
      // Na stanowisku z zalogowanym kursantem sesja jest zwykle dla niego.
      trainee_id:
        data.trainees.find(
          (t) =>
            t.id ===
            data.stations.find((s) => s.id === (station || freeStation(data)))
              ?.session?.trainee_id,
        )?.id ||
        data.trainees[0]?.id ||
        "",
      station_id: station || freeStation(data),
      plan_item_id: "",
    },
  ];
}

/** Zalogowany kursant na karcie stanowiska: następna sesja z jego planu jednym kliknięciem. */
function SignedIn({
  station,
  data,
  action,
  pending,
}: {
  station: Station;
  data: Data;
  action: Action;
  pending: boolean;
}) {
  const session = station.session!;
  const next = data.plans
    .filter((p) => p.trainee_id === session.trainee_id)
    .flatMap((p) => p.items)
    .filter(
      (i) =>
        ["planned", "ready", "repeat"].includes(i.status) &&
        i.mode !== "multiplayer",
    )
    .sort(
      (a, b) =>
        (a.scheduled ?? "9999").localeCompare(b.scheduled ?? "9999") ||
        a.sequence - b.sequence,
    )[0];
  return (
    <div className="signed-in">
      <span>
        <LogIn size={15} />
        Zalogowany: <strong>{session.trainee_name}</strong>
        <small>
          {session.role === "instructor"
            ? "Instruktor"
            : next
              ? `Następna z planu: ${next.title}`
              : "Brak sesji do zrobienia w planie"}
        </small>
      </span>
      {next && !station.attempt && (
        <button
          className="button small"
          disabled={pending || !station.online || station.state.game !== "idle"}
          onClick={() =>
            void action(
              "/runs",
              {
                exercise_id: next.exercise_id,
                mode: "individual",
                auto_start: true,
                voice: true,
                participants: [
                  {
                    trainee_id: session.trainee_id,
                    station_id: station.id,
                    plan_item_id: next.id,
                  },
                ],
              },
              `Gra uruchomi się sama: ${next.title}, ${session.trainee_name}.`,
            )
          }
        >
          <Play size={13} />
          Uruchom z planu
        </button>
      )}
      <button
        className="text-button"
        disabled={pending}
        onClick={() =>
          void action(
            `/stations/${station.id}/logout`,
            {},
            `Wylogowano: ${session.trainee_name}.`,
          )
        }
      >
        Wyloguj
      </button>
    </div>
  );
}

/** Nowa sesja: ze scenariusza albo szybki przejazd – jedno okno, wspólne zasady. */
export function SessionForm({
  data,
  initial,
  station,
  onSubmit,
  onClose,
}: {
  data: Data;
  initial: "run" | "quick";
  station?: string;
  onSubmit: (kind: "run" | "quick", body: unknown) => Promise<unknown>;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<"run" | "quick">(
    initial === "run" && !data.exercises.some((e) => !e.archived)
      ? "quick"
      : initial,
  );
  return (
    <>
      <div className="tabs" role="tablist" aria-label="Co jedziemy">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "run"}
          className={tab === "run" ? "active" : ""}
          onClick={() => setTab("run")}
        >
          Ze scenariusza
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "quick"}
          className={tab === "quick" ? "active" : ""}
          onClick={() => setTab("quick")}
        >
          Szybki przejazd
        </button>
      </div>
      {tab === "run" ? (
        <RunForm
          data={data}
          station={station}
          onSubmit={(body) => onSubmit("run", body)}
          onClose={onClose}
        />
      ) : (
        <QuickRunForm
          data={data}
          station={station}
          onSubmit={(body) => onSubmit("quick", body)}
          onClose={onClose}
        />
      )}
    </>
  );
}

export function RunForm({
  data,
  station,
  onSubmit,
  onClose,
}: {
  data: Data;
  station?: string;
  onSubmit: (body: unknown) => Promise<unknown>;
  onClose: () => void;
}) {
  const available = data.exercises.filter((e) => !e.archived);
  const [exercise, setExercise] = useState(available[0]?.id || ""),
    [options, setOptions] = useState<SessionSettings>(defaultSession),
    [rows, setRows] = useState<ParticipantRow[]>(firstRow(data, station)),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [templates, setTemplates] = useState<SessionTemplate[]>([]),
    [template, setTemplate] = useState(""),
    [templateName, setTemplateName] = useState(""),
    [saved, setSaved] = useState("");
  const selected = available.find((e) => e.id === exercise);
  const loadTemplates = () =>
    api<SessionTemplate[]>("/session-templates")
      .then(setTemplates)
      .catch(() => {});
  useEffect(() => {
    loadTemplates();
  }, []);
  function applyTemplate(id: string) {
    setTemplate(id);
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
        car_settings: p.car_settings ?? null,
      })),
    );
    setTemplateName(t.name);
  }
  async function saveTemplate() {
    setError("");
    try {
      const result = await post<{ id: string; replaced: boolean }>(
        "/session-templates",
        {
          name: templateName.trim(),
          mode: options.mode,
          participants: rows.map(
            ({ trainee_id, station_id, car_settings }) => ({
              trainee_id,
              station_id,
              car_settings: car_settings ?? null,
            }),
          ),
          options: { ...options, exercise_id: exercise },
        },
      );
      await loadTemplates();
      setTemplate(result.id);
      setSaved(result.replaced ? "Szablon zaktualizowany" : "Szablon zapisany");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function deleteTemplate() {
    const t = templates.find((t) => t.id === template);
    if (
      !t ||
      !(await confirmDialog({
        title: "Usunąć szablon?",
        text: `„${t.name}” zniknie z listy. Sesje już przeprowadzone zostaną.`,
        confirm: "Usuń szablon",
        danger: true,
      }))
    )
      return;
    try {
      await api(`/session-templates/${t.id}`, { method: "DELETE" });
      setTemplate("");
      setTemplateName("");
      setSaved("Szablon usunięty");
      await loadTemplates();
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
        <div className="template-pick">
          <label>
            Szablon sesji
            <select
              value={template}
              onChange={(e) => applyTemplate(e.target.value)}
            >
              <option value="">Bez szablonu</option>
              {templates.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} · {t.participants.length} os.
                </option>
              ))}
            </select>
          </label>
          {template && (
            <button
              type="button"
              className="icon-button"
              aria-label="Usuń szablon"
              title="Usuń szablon"
              onClick={deleteTemplate}
            >
              <Trash2 size={16} />
            </button>
          )}
        </div>
      )}
      <h4 className="form-step">1. Co jedziemy</h4>
      <label>
        Scenariusz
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
      <SessionOptionsFields
        value={options}
        onChange={setOptions}
        onModeChange={() => setRows(rows.slice(0, 1))}
      />
      <h4 className="form-step">2. Kto i gdzie</h4>
      <Participants
        data={data}
        rows={rows}
        setRows={setRows}
        mode={options.mode}
        exercise={exercise}
      />
      <details className="more-options">
        <summary>
          Zapisz jako szablon
          <span className="muted">skład i ustawienia na kolejne zajęcia</span>
        </summary>
        <div className="template-save">
          <input
            aria-label="Nazwa szablonu"
            placeholder="np. Grupa wtorkowa"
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
            Zapisz
          </button>
          {saved && <span className="muted">{saved}</span>}
        </div>
      </details>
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
          {busy
            ? "Zlecanie…"
            : options.autoStart
              ? "Przygotuj i uruchom"
              : "Przygotuj stanowiska"}
          <ArrowRight size={16} />
        </button>
      </div>
    </form>
  );
}

/** Szybki przejazd: tor, auto i warunki bez zapisywania scenariusza. */
export function QuickRunForm({
  data,
  station,
  onSubmit,
  onClose,
}: {
  data: Data;
  station?: string;
  onSubmit: (body: unknown) => Promise<unknown>;
  onClose: () => void;
}) {
  const [options, setOptions] = useState<SessionSettings>(defaultSession),
    [rows, setRows] = useState<ParticipantRow[]>(firstRow(data, station));
  const dry = rows
    .map((r) => data.stations.find((s) => s.id === r.station_id))
    .find((s) => s && !canRain(s));
  const sky = rows
    .map((r) => data.stations.find((s) => s.id === r.station_id))
    .find((s) => s && skyOnly(s));
  return (
    <ExerciseForm
      data={data}
      quick
      onClose={onClose}
      submitLabel={
        options.autoStart ? "Przygotuj i uruchom" : "Przygotuj stanowiska"
      }
      onSubmit={(body) =>
        onSubmit({
          track_id: body.track_id,
          car: body.car,
          duration: body.duration,
          conditions: body.conditions,
          car_settings: body.car_settings,
          title: `Szybki przejazd · ${body.title}`.slice(0, 150),
          ...sessionBody(options, rows),
        })
      }
      rainBlocked={dry ? `${dry.name}: ${NO_RAIN}` : ""}
      rainNote={sky ? `${sky.name}: ${SKY_ONLY}` : ""}
      extra={
        <>
          <SessionOptionsFields
            value={options}
            onChange={setOptions}
            onModeChange={() => setRows(rows.slice(0, 1))}
          />
          <h4 className="form-step">Kto i gdzie</h4>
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
          Szybki przejazd nie trafia do listy scenariuszy (możesz go zapisać
          później z analizy), ale okrążenia liczą się do rankingów i historii.
        </p>
      }
    />
  );
}
