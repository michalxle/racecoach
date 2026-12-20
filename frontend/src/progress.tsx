/** Postęp kursanta: trzy wykresy (tempo, powtarzalność, incydenty), jeden punkt = jedna jazda. */
import { useEffect, useState } from "react";
import { api, date } from "./api";
import { ms } from "./coaching";
import { useWidth } from "./visuals";

type Ride = {
  attempt_id: string;
  date: number;
  title: string;
  laps: number;
  valid: number;
  best_ms: number | null;
  median_ms: number | null;
  spread_ms: number | null;
  incidents: number;
};
type Series = {
  name: string;
  color: string;
  value: (r: Ride) => number | null;
};
const BLUE = "#0f4ff5",
  ORANGE = "#eb6834";
const seconds = (v: number) => `${(v / 1000).toFixed(2).replace(".", ",")} s`;
const plain = (v: number) => v.toFixed(1).replace(".", ",");

/** Okrągłe podziałki osi: 2–4 linie w zakresie danych. */
export function ticks(min: number, max: number) {
  const span = max - min || Math.max(1, Math.abs(max) * 0.01);
  const power = 10 ** Math.floor(Math.log10(span / 3));
  const step =
    [1, 2, 5, 10].map((k) => k * power).find((s) => span / s <= 4) ??
    10 * power;
  const first = Math.floor(min / step) * step,
    out = [];
  for (let v = first; v < max + step; v += step) out.push(v);
  return out;
}

function Chart({
  title,
  hint,
  rides,
  series,
  format,
  zero = false,
  onOpen,
}: {
  title: string;
  hint: string;
  rides: Ride[];
  series: Series[];
  format: (v: number) => string;
  zero?: boolean;
  onOpen: (id: string) => void;
}) {
  const { ref, width } = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const height = 190,
    left = 62,
    right = 18,
    top = 14,
    bottom = 28;
  const values = rides.flatMap((r) =>
    series.map((s) => s.value(r)).filter((v): v is number => v !== null),
  );
  if (!values.length)
    return (
      <figure className="progress-chart" ref={ref}>
        <figcaption>
          <strong>{title}</strong>
          <span>{hint}</span>
        </figcaption>
        <p className="muted">
          Za mało zaliczonych okrążeń, żeby to policzyć (potrzeba trzech w
          jednej jeździe).
        </p>
      </figure>
    );
  const marks = ticks(zero ? 0 : Math.min(...values), Math.max(...values));
  const low = marks[0],
    high = marks[marks.length - 1];
  const x = (i: number) =>
    rides.length === 1
      ? (left + width - right) / 2
      : left + (i / (rides.length - 1)) * (width - left - right);
  const y = (v: number) =>
    top + (1 - (v - low) / (high - low || 1)) * (height - top - bottom);
  const line = (s: Series) => {
    const pts = rides.flatMap((r, i) => {
      const v = s.value(r);
      return v === null ? [] : [`${x(i).toFixed(1)},${y(v).toFixed(1)}`];
    });
    return `M${pts.join("L")}`;
  };
  const slot =
    rides.length === 1 ? width : (width - left - right) / (rides.length - 1);
  const shown = hover === null ? null : rides[hover];
  return (
    <figure className="progress-chart" ref={ref}>
      <figcaption>
        <strong>{title}</strong>
        <span>{hint}</span>
        {series.length > 1 && (
          <span className="progress-legend">
            {series.map((s) => (
              <span key={s.name}>
                <i style={{ background: s.color }} />
                {s.name}
              </span>
            ))}
          </span>
        )}
      </figcaption>
      <div className="progress-plot" onPointerLeave={() => setHover(null)}>
        <svg viewBox={`0 0 ${width} ${height}`} height={height}>
          {marks.map((v) => (
            <g key={v}>
              <line
                x1={left}
                x2={width - right}
                y1={y(v)}
                y2={y(v)}
                className="grid"
              />
              <text x={left - 8} y={y(v) + 4} textAnchor="end">
                {format(v)}
              </text>
            </g>
          ))}
          {rides.length > 1 && (
            <text x={left} y={height - 6}>
              {date(rides[0].date)}
            </text>
          )}
          <text
            x={rides.length === 1 ? x(0) : width - right}
            y={height - 6}
            textAnchor={rides.length === 1 ? "middle" : "end"}
          >
            {date(rides[rides.length - 1].date)}
          </text>
          {hover !== null && (
            <line
              x1={x(hover)}
              x2={x(hover)}
              y1={top}
              y2={height - bottom}
              className="cross"
            />
          )}
          {series.map((s) => (
            <path key={s.name} d={line(s)} stroke={s.color} className="line" />
          ))}
          {series.map((s) =>
            rides.map((r, i) => {
              const v = s.value(r);
              return v === null ? null : (
                <circle
                  key={`${s.name}${r.attempt_id}`}
                  cx={x(i)}
                  cy={y(v)}
                  r={hover === i ? 6 : 4}
                  fill={s.color}
                />
              );
            }),
          )}
          {rides.map((r, i) => (
            <rect
              key={r.attempt_id}
              x={x(i) - slot / 2}
              y={0}
              width={slot}
              height={height}
              fill="transparent"
              className="hit"
              role="button"
              tabIndex={0}
              aria-label={`${date(r.date)}: ${series
                .map((s) => {
                  const v = s.value(r);
                  return `${s.name} ${v === null ? "brak" : format(v)}`;
                })
                .join(", ")}. Otwórz przejazd`}
              onPointerEnter={() => setHover(i)}
              onFocus={() => setHover(i)}
              onBlur={() => setHover(null)}
              onClick={() => onOpen(r.attempt_id)}
              onKeyDown={(e) => {
                if (e.key !== "Enter" && e.key !== " ") return;
                e.preventDefault();
                onOpen(r.attempt_id);
              }}
            />
          ))}
        </svg>
        {shown && hover !== null && (
          <div
            className="progress-tip"
            style={
              x(hover) > width / 2
                ? { right: width - x(hover) + 12 }
                : { left: x(hover) + 12 }
            }
          >
            {series.map((s) => {
              const v = s.value(shown);
              return (
                <div key={s.name}>
                  <i style={{ background: s.color }} />
                  <b>{v === null ? "–" : format(v)}</b> {s.name}
                </div>
              );
            })}
            <small>
              {date(shown.date)} · okrążenia: {shown.laps}
            </small>
          </div>
        )}
      </div>
    </figure>
  );
}

export function ProgressPanel({
  trainee,
  name,
  combo,
  comboLabel,
  version,
  onOpen,
}: {
  trainee: string;
  name: string;
  combo: string;
  comboLabel: string;
  version: number;
  onOpen: (id: string) => void;
}) {
  const [rides, setRides] = useState<Ride[] | null>(null);
  useEffect(() => {
    if (!trainee || !combo) return setRides([]);
    let current = true;
    const [track, layout, car, cond] = combo.split("|");
    api<Ride[]>(
      `/trainees/${trainee}/progress?${new URLSearchParams({ track, layout, car, cond })}`,
    )
      .then((r) => current && setRides(r))
      .catch(() => current && setRides([]));
    return () => {
      current = false;
    };
  }, [trainee, combo, version]);
  if (!combo || !rides) return null;
  return (
    <section className="panel progress-panel">
      <div className="panel-heading">
        <div>
          <h2>Postęp</h2>
          <span className="muted">
            {[name, comboLabel].filter(Boolean).join(" · ")}
          </span>
        </div>
      </div>
      <div className="panel-body">
        {!rides.length ? (
          <p className="muted">
            Na tym torze w tym aucie nie ma jeszcze pełnych okrążeń tej osoby.
          </p>
        ) : (
          <>
            <p className="muted">
              Jeden punkt to jedna jazda. Kliknij go, żeby otworzyć przejazd.
              Niżej znaczy lepiej.
            </p>
            <div className="progress-grid">
              <Chart
                title="Tempo"
                hint="zaliczone okrążenia jazdy"
                rides={rides}
                format={ms}
                onOpen={onOpen}
                series={[
                  {
                    name: "najlepsze",
                    color: BLUE,
                    value: (r) => r.best_ms,
                  },
                  {
                    name: "typowe (mediana)",
                    color: ORANGE,
                    value: (r) => r.median_ms,
                  },
                ]}
              />
              <Chart
                title="Powtarzalność"
                hint="o tyle okrążenie różni się zwykle od typowego"
                rides={rides}
                zero
                format={seconds}
                onOpen={onOpen}
                series={[
                  { name: "różnica", color: BLUE, value: (r) => r.spread_ms },
                ]}
              />
              <Chart
                title="Incydenty"
                hint="wyjazdy i kontakty na 10 okrążeń"
                rides={rides}
                zero
                format={plain}
                onOpen={onOpen}
                series={[
                  {
                    name: "na 10 okrążeń",
                    color: BLUE,
                    value: (r) => r.incidents,
                  },
                ]}
              />
            </div>
            <details className="more-options">
              <summary>Pokaż jako tabelę</summary>
              <table className="classification">
                <thead>
                  <tr>
                    <th>Data</th>
                    <th>Sesja</th>
                    <th>Najlepsze</th>
                    <th>Typowe</th>
                    <th>Różnica</th>
                    <th>Incydenty</th>
                    <th>Okr.</th>
                  </tr>
                </thead>
                <tbody>
                  {rides.map((r) => (
                    <tr key={r.attempt_id}>
                      <td>{date(r.date)}</td>
                      <td>
                        <button
                          className="text-button"
                          onClick={() => onOpen(r.attempt_id)}
                        >
                          {r.title || "Przejazd"}
                        </button>
                      </td>
                      <td className="mono">{ms(r.best_ms)}</td>
                      <td className="mono">{ms(r.median_ms)}</td>
                      <td className="mono">
                        {r.spread_ms === null ? "—" : seconds(r.spread_ms)}
                      </td>
                      <td>{plain(r.incidents)}</td>
                      <td>
                        {r.valid}/{r.laps}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          </>
        )}
      </div>
    </section>
  );
}
