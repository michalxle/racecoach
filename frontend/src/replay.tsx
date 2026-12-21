/** Powtórka sesji na mapie: pozycje wszystkich kierowców z suwakiem czasu i odtwarzaniem. */
import { useEffect, useMemo, useState } from "react";
import { Pause, Play } from "lucide-react";
import { api } from "./api";
import type { Replay as ReplayData, Track } from "./types";
import { carColors, TrackMap } from "./visuals";
import type { MapCar, MapMarker } from "./visuals";
import { SearchSelect } from "./picker";

const incidentNames: Record<string, string> = {
  offtrack: "Wyjazd poza tor",
  contact_car: "Kontakt z autem",
  contact_wall: "Kontakt z barierą",
};

export function incidentLabel(i: {
  kind: string;
  other?: string;
  speed: number;
}) {
  return `${incidentNames[i.kind] ?? i.kind}${i.other ? ` (${i.other})` : ""} · ${Math.round(i.speed)} km/h`;
}

function clock(seconds: number) {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Pozycja kierowcy w chwili t (interpolacja między próbkami). */
function at(points: ReplayData["tracks"][number]["points"], t: number) {
  if (
    !points.length ||
    t < points[0][0] ||
    t > points[points.length - 1][0] + 2
  )
    return null;
  let lo = 0,
    hi = points.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (points[mid][0] <= t) lo = mid;
    else hi = mid - 1;
  }
  const a = points[lo],
    b = points[Math.min(points.length - 1, lo + 1)];
  const f =
    b[0] > a[0] ? Math.min(1, Math.max(0, (t - a[0]) / (b[0] - a[0]))) : 0;
  return {
    x: a[1] + (b[1] - a[1]) * f,
    z: a[2] + (b[2] - a[2]) * f,
    lap: a[3],
    speed: a[5],
  };
}

export function Replay({ runId, track }: { runId: string; track: Track }) {
  const [data, setData] = useState<ReplayData | null>(null),
    [error, setError] = useState(""),
    [time, setTime] = useState(0),
    [playing, setPlaying] = useState(false),
    [speed, setSpeed] = useState(4);
  useEffect(() => {
    let active = true;
    setData(null);
    setTime(0);
    setPlaying(false);
    api<ReplayData>(`/runs/${runId}/replay`)
      .then((d) => active && setData(d))
      .catch((e) => active && setError((e as Error).message));
    return () => {
      active = false;
    };
  }, [runId]);
  useEffect(() => {
    if (!playing || !data) return;
    let last = performance.now(),
      frame = 0;
    const tick = (now: number) => {
      const dt = ((now - last) / 1000) * speed;
      last = now;
      setTime((t) => {
        const next = t + dt;
        if (next >= data.duration) {
          setPlaying(false);
          return data.duration;
        }
        return next;
      });
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, speed, data]);
  const cars: MapCar[] = useMemo(
    () =>
      (data?.tracks ?? []).flatMap((tr, i) => {
        const p = at(tr.points, time);
        return p
          ? [
              {
                id: tr.attempt_id,
                label: `${tr.name.split(" ")[0]} · okr. ${p.lap + 1}`,
                x: p.x,
                z: p.z,
                color: carColors[i % carColors.length],
              },
            ]
          : [];
      }),
    [data, time],
  );
  const markers: MapMarker[] = (data?.incidents ?? [])
    .filter((i) => i.at <= time)
    .map((i) => ({
      x: i.x,
      z: i.z,
      kind: i.kind,
      label: `${i.name}: ${incidentLabel(i)} · ${clock(i.at)}`,
      active: time - i.at < 3,
    }));
  if (error) return <div className="notice error">{error}</div>;
  if (!data) return <div className="loading-line">Wczytywanie powtórki…</div>;
  if (!data.tracks.length)
    return <p className="muted">Brak telemetrii do powtórki tej sesji.</p>;
  return (
    <div className="replay">
      <TrackMap
        track={track}
        cars={cars}
        markers={markers}
        caption={`Powtórka · ${clock(time)} / ${clock(data.duration)}`}
      />
      <div className="replay-controls">
        <button
          className="button small"
          type="button"
          onClick={() => {
            if (time >= data.duration) setTime(0);
            setPlaying(!playing);
          }}
        >
          {playing ? <Pause size={14} /> : <Play size={14} />}
          {playing ? "Pauza" : "Odtwórz"}
        </button>
        <input
          type="range"
          min={0}
          max={Math.ceil(data.duration * 10)}
          value={Math.round(time * 10)}
          aria-label="Czas powtórki"
          onChange={(e) => setTime(Number(e.target.value) / 10)}
        />
        <SearchSelect
          compact
          label=""
          ariaLabel="Prędkość odtwarzania"
          value={String(speed)}
          onChange={(v) => setSpeed(Number(v))}
          options={[1, 2, 4, 8, 16].map((s) => ({
            value: String(s),
            label: `×${s}`,
          }))}
        />
      </div>
      {data.incidents.length > 0 && (
        <div className="replay-incidents">
          {data.incidents.map((i, n) => (
            <button
              key={n}
              type="button"
              className={`incident-chip ${i.kind}`}
              onClick={() => {
                setPlaying(false);
                setTime(Math.max(0, i.at - 2));
              }}
            >
              {clock(i.at)} · {i.name.split(" ")[0]}: {incidentLabel(i)}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
