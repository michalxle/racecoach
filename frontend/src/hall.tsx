/** Widok sali na telewizor: kafle stanowisk albo duża mapa z klasyfikacją jazdy grupowej; na dole kolejka. Tylko podgląd. */
import React, { useEffect, useRef, useState } from "react";
import ReactDOM from "react-dom/client";
import { api, lapTime } from "./api";
import { Logo } from "./nav";
import type { Track } from "./types";
import { carColors, TrackMap } from "./visuals";
import "./style.css";

type Tile = {
  id: string;
  name: string;
  state: "offline" | "free" | "preparing" | "driving" | "replay";
  attempt_id: string | null;
  driver: string | null;
  title: string | null;
  track: string | null;
  lap_no: number | null;
  current_ms: number | null;
  last_ms: number | null;
  best_ms: number | null;
  delta_ms: number | null;
  waiting_for: string | null;
  queue: { name: string; title: string }[];
};
type Group = {
  id: string;
  title: string;
  race_laps: number | null;
  waiting: boolean;
  stage: "practice" | "qualify" | "race" | null;
  track_key: string;
  track: Track | null;
  cars: { id: string; name: string; x: number; z: number; color: number }[];
  table: {
    attempt_id: string;
    position: number;
    name: string;
    laps: number;
    gap_s: number | null;
    best_ms: number | null;
    finished: boolean;
    penalty_s?: number;
  }[];
};
type Hall = { time: number; stations: Tile[]; group: Group | null };

const ms = (v: number | null) => (v == null ? "—" : lapTime(v / 1000));
const STATE = {
  offline: "Wyłączone",
  free: "Wolne",
  preparing: "Przygotowanie",
  driving: "Jedzie",
  replay: "Analiza przejazdu",
};

function Queue({ stations }: { stations: Tile[] }) {
  const rows = stations.flatMap((s) =>
    s.queue.map((q, i) => ({ ...q, station: s.name, place: i + 1 })),
  );
  return (
    <section className="hall-queue">
      <h2>Kolejka</h2>
      {rows.length ? (
        <ol>
          {rows.map((r, i) => (
            <li key={i}>
              <b>{r.place}</b>
              <strong>{r.name}</strong>
              <span>{r.station}</span>
            </li>
          ))}
        </ol>
      ) : (
        <p>Nikt nie czeka</p>
      )}
    </section>
  );
}

function StationTile({ s }: { s: Tile }) {
  return (
    <article className={`hall-tile ${s.state}`}>
      <header>
        <span>{s.name}</span>
        {(s.driver || s.waiting_for) && (
          <em>{s.driver ? STATE[s.state] : "Czeka"}</em>
        )}
      </header>
      {s.state === "replay" ? (
        <>
          <h2>{s.driver || "Przejazd"}</h2>
          <p>Oglądamy przejazd{s.title ? ` · ${s.title}` : ""}</p>
        </>
      ) : s.driver ? (
        <>
          <h2>{s.driver}</h2>
          <p>{[s.track, s.title].filter(Boolean).join(" · ")}</p>
          <dl>
            <div>
              <dt>{s.lap_no ? `Okrążenie ${s.lap_no}` : "Okrążenie"}</dt>
              <dd>{ms(s.current_ms)}</dd>
            </div>
            <div>
              <dt>Ostatnie</dt>
              <dd>{ms(s.last_ms)}</dd>
            </div>
            <div className="best">
              <dt>Najlepsze</dt>
              <dd>{ms(s.best_ms)}</dd>
            </div>
            <div
              className={
                s.delta_ms == null ? "" : s.delta_ms > 0 ? "slower" : "faster"
              }
            >
              <dt>Do wzorca</dt>
              <dd>
                {s.delta_ms == null
                  ? "—"
                  : `${s.delta_ms > 0 ? "+" : "−"}${Math.abs(s.delta_ms / 1000).toFixed(2)}`}
              </dd>
            </div>
          </dl>
        </>
      ) : s.waiting_for ? (
        <>
          <h2>{s.waiting_for}</h2>
          <p>Zapraszamy na stanowisko</p>
        </>
      ) : (
        <h2 className="empty-tile">{STATE[s.state]}</h2>
      )}
    </article>
  );
}

function GroupView({ group, track }: { group: Group; track: Track | null }) {
  const color = new Map(
    group.cars.map((c) => [c.id, carColors[c.color % carColors.length]]),
  );
  return (
    <div className="hall-group">
      <section className="hall-map">
        {track?.geometry?.length ? (
          <TrackMap
            track={track}
            height={Math.max(360, window.innerHeight * 0.6)}
            cars={group.cars.map((c) => ({
              id: c.id,
              label: c.name,
              x: c.x,
              z: c.z,
              color: carColors[c.color % carColors.length],
            }))}
          />
        ) : (
          <p>Ten tor nie ma mapy</p>
        )}
      </section>
      <section className="hall-table">
        <h2>
          {group.title}
          <small>
            {group.race_laps
              ? group.waiting
                ? "Czekamy na start"
                : group.stage === "qualify"
                  ? "Kwalifikacje, najlepsze okrążenia"
                  : `Wyścig, ${group.race_laps} okr.`
              : "Najlepsze okrążenia"}
          </small>
        </h2>
        <ol>
          {group.table.map((r) => (
            <li key={r.attempt_id} className={r.finished ? "finished" : ""}>
              <b>{r.position}</b>
              <i style={{ background: color.get(r.attempt_id) ?? "#556071" }} />
              <strong>{r.name}</strong>
              <span>
                {group.stage === "race"
                  ? `${r.laps}/${group.race_laps}`
                  : r.laps}{" "}
                okr.
                {r.penalty_s ? ` · kary +${r.penalty_s} s` : ""}
              </span>
              <span className="time">
                {group.stage !== "race" || r.position === 1
                  ? ms(r.best_ms)
                  : r.gap_s == null
                    ? "—"
                    : `+${r.gap_s.toFixed(1)} s`}
              </span>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}

function HallScreen() {
  const [hall, setHall] = useState<Hall | null>(null),
    [error, setError] = useState(""),
    [clock, setClock] = useState(new Date());
  const track = useRef<Track | null>(null),
    trackKey = useRef("");
  useEffect(() => {
    const code = new URLSearchParams(location.search).get("kod") ?? "";
    let active = true,
      timer: ReturnType<typeof setTimeout>;
    const loop = async () => {
      let wait = 1000;
      try {
        const next = await api<Hall>(
          `/hall?${new URLSearchParams({ kod: code, track: trackKey.current })}`,
        );
        if (next.group?.track) {
          track.current = next.group.track;
          trackKey.current = next.group.track_key;
        }
        setHall(next);
        setError("");
      } catch (e) {
        setError((e as Error).message || "Brak połączenia z centralą");
        wait = 10000;
      }
      setClock(new Date());
      if (active) timer = setTimeout(loop, wait);
    };
    void loop();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, []);
  const others =
    hall?.stations.filter(
      (s) => !hall.group?.table.some((r) => r.attempt_id === s.attempt_id),
    ) ?? [];
  return (
    <div className="hall">
      <header>
        <Logo />
        <time>
          {clock.toLocaleTimeString("pl-PL", {
            hour: "2-digit",
            minute: "2-digit",
          })}
        </time>
      </header>
      {error && <p className="hall-error">{error}</p>}
      {hall && (
        <main>
          {hall.group && <GroupView group={hall.group} track={track.current} />}
          <div className={`hall-tiles ${hall.group ? "small" : ""}`}>
            {(hall.group
              ? others.filter((s) => s.driver || s.waiting_for)
              : hall.stations
            ).map((s) => (
              <StationTile key={s.id} s={s} />
            ))}
          </div>
          <Queue stations={hall.stations} />
        </main>
      )}
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <HallScreen />
  </React.StrictMode>,
);
