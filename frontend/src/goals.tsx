/** Kryteria zaliczenia z liczb, podsumowanie po jeździe i cel na następną. */
import { useEffect, useState } from "react";
import { Check, Plus, Target as TargetIcon, X } from "lucide-react";
import { api } from "./api";
import { ms } from "./coaching";
import { RaceResultView } from "./race";
import type { RideResult, Target, TargetResult } from "./types";

type Kind = Target["kind"];
const kinds: [Kind, string, Target][] = [
  [
    "consistent",
    "Powtarzalne okrążenia",
    { kind: "consistent", laps: 3, ms: 1000 },
  ],
  ["time", "Czas okrążenia", { kind: "time", ms: 120000 }],
  ["clean", "Zaliczone okrążenia z rzędu", { kind: "clean", laps: 3 }],
  ["gap", "Strata do wzorca", { kind: "gap", ms: 1000 }],
  ["offtracks", "Limit wyjazdów poza tor", { kind: "offtracks", max: 0 }],
  ["contacts", "Limit kontaktów", { kind: "contacts", max: 0 }],
];

/** „1:42,5” albo „102,5” na milisekundy; null, gdy to nie czas. */
export function parseTime(text: string) {
  const m = /^(?:(\d{1,2}):)?(\d{1,3})(?:[.,](\d{1,3}))?$/.exec(text.trim());
  if (!m || (m[1] && Number(m[2]) > 59)) return null;
  return (
    (Number(m[1] ?? 0) * 60 + Number(m[2])) * 1000 +
    Number((m[3] ?? "").padEnd(3, "0"))
  );
}

function TimeInput({
  value,
  onChange,
}: {
  value: number;
  onChange: (ms: number) => void;
}) {
  const [text, setText] = useState(ms(value));
  return (
    <input
      aria-label="Czas okrążenia (minuty:sekundy)"
      className="target-time"
      value={text}
      required
      pattern="(\d{1,2}:[0-5]?\d|\d{1,3})([.,]\d{1,3})?"
      title="Wpisz czas, na przykład 1:42,5"
      onChange={(e) => {
        setText(e.target.value);
        const parsed = parseTime(e.target.value);
        if (parsed !== null) onChange(parsed);
      }}
      onBlur={() => parseTime(text) !== null && setText(ms(parseTime(text)))}
    />
  );
}

/** Klocki z liczbami: instruktor dodaje warunki, wszystkie muszą być spełnione w jednej jeździe. */
export function TargetEditor({
  value,
  onChange,
}: {
  value: Target[];
  onChange: (value: Target[]) => void;
}) {
  const put = (i: number, part: object) =>
    onChange(
      value.map((t, n) => (n === i ? ({ ...t, ...part } as Target) : t)),
    );
  const number = (
    label: string,
    current: number,
    min: number,
    max: number,
    set: (v: number) => void,
    step = 1,
  ) => (
    <input
      type="number"
      aria-label={label}
      required
      min={min}
      max={max}
      step={step}
      value={Number.isNaN(current) ? "" : current}
      onChange={(e) => set(e.target.valueAsNumber)}
    />
  );
  const free = kinds.filter(([k]) => !value.some((t) => t.kind === k));
  return (
    <fieldset className="targets-edit">
      <legend>Kryteria z liczb</legend>
      <p className="muted">
        System sprawdzi je sam i podpowie zaliczenie. Wszystkie muszą być
        spełnione w jednej jeździe.
      </p>
      {value.map((t, i) => (
        <div key={t.kind} className="target-row">
          <span>
            {t.kind === "consistent" && (
              <>
                {number("Liczba okrążeń", t.laps, 2, 50, (laps) =>
                  put(i, { laps }),
                )}{" "}
                okr. w granicach{" "}
                {number(
                  "Różnica czasów w sekundach",
                  t.ms / 1000,
                  0.1,
                  60,
                  (s) => put(i, { ms: Math.round(s * 1000) }),
                  0.1,
                )}{" "}
                s
              </>
            )}
            {t.kind === "time" && (
              <>
                Okrążenie poniżej{" "}
                <TimeInput value={t.ms} onChange={(v) => put(i, { ms: v })} />
              </>
            )}
            {t.kind === "clean" && (
              <>
                {number("Liczba okrążeń", t.laps, 1, 100, (laps) =>
                  put(i, { laps }),
                )}{" "}
                zaliczonych okrążeń z rzędu
              </>
            )}
            {t.kind === "gap" && (
              <>
                Strata do wzorca najwyżej{" "}
                {number(
                  "Strata w sekundach",
                  t.ms / 1000,
                  0,
                  60,
                  (s) => put(i, { ms: Math.round(s * 1000) }),
                  0.1,
                )}{" "}
                s
              </>
            )}
            {(t.kind === "offtracks" || t.kind === "contacts") && (
              <>
                Najwyżej{" "}
                {number("Dozwolona liczba", t.max, 0, 100, (max) =>
                  put(i, { max }),
                )}{" "}
                {t.kind === "offtracks" ? "wyjazdów poza tor" : "kontaktów"}
              </>
            )}
          </span>
          <button
            type="button"
            className="icon-button"
            aria-label="Usuń kryterium"
            title="Usuń kryterium"
            onClick={() => onChange(value.filter((_, n) => n !== i))}
          >
            <X size={15} />
          </button>
        </div>
      ))}
      {free.length > 0 && (
        <div className="target-add">
          {free.map(([k, label, start]) => (
            <button
              key={k}
              type="button"
              className="chip"
              onClick={() => onChange([...value, start])}
            >
              <Plus size={13} /> {label}
            </button>
          ))}
        </div>
      )}
    </fieldset>
  );
}

/** Kryteria z wynikiem jazdy (ptaszek i wartość) albo same opisy w planie. */
export function TargetList({
  targets,
}: {
  targets: (TargetResult | { text: string })[];
}) {
  if (!targets.length) return null;
  return (
    <ul className="target-list">
      {targets.map((t) => {
        const result = "done" in t ? t : null;
        return (
          <li key={t.text} className={result?.done ? "done" : ""}>
            {result?.done ? <Check size={15} /> : <TargetIcon size={15} />}
            <span>{t.text}</span>
            {result && (
              <b>
                {result.value}
                <span className="sr-only">
                  {result.done ? ", spełnione" : ", niespełnione"}
                </span>
              </b>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** Podsumowanie przychodzi ze stanowiska chwilę po końcu jazdy, więc odświeżamy je razem ze statusem próby. */
export function useRideResult(attemptId: string, version: unknown) {
  const [result, setResult] = useState<RideResult | null>(null);
  useEffect(() => {
    let current = true;
    api<RideResult>(`/attempts/${attemptId}/summary`)
      .then((r) => current && setResult(r))
      .catch(() => current && setResult(null));
    return () => {
      current = false;
    };
  }, [attemptId, version]);
  return result;
}

function DrillResult({ drill }: { drill: NonNullable<RideResult["drill"]> }) {
  const scores = drill.reps.flatMap((r) => (r.score ? [r.score] : []));
  return (
    <div className="drill-result">
      <h3>
        Ćwiczenie: {drill.name}
        {scores.length > 0 && (
          <span className="muted">
            średnia ocena{" "}
            {(scores.reduce((a, b) => a + b, 0) / scores.length)
              .toFixed(1)
              .replace(".", ",")}{" "}
            z 5
          </span>
        )}
      </h3>
      {drill.reps.length ? (
        <ol className="drill-reps">
          {drill.reps.map((r) => (
            <li key={r.n} title={r.text}>
              <small>Próba {r.n}</small>
              <b>{r.score ?? "–"}</b>
              <span>
                {(r.time_ms / 1000).toFixed(2).replace(".", ",")} s
                {r.offtrack ? " · poza torem" : ""}
              </span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="muted">Nie było ani jednej pełnej próby.</p>
      )}
    </div>
  );
}

/** Trzy zakręty z największą stratą, kryteria i cel – to samo na stanowisku, w analizie i przy ocenie. */
export function RideResultView({
  result,
  goal = true,
}: {
  result: RideResult;
  goal?: boolean;
}) {
  return (
    <div className="ride-result">
      {result.race && <RaceResultView race={result.race} />}
      {result.drill && <DrillResult drill={result.drill} />}
      {result.corners.length > 0 && (
        <div>
          <h3>
            Tu tracisz najwięcej
            <span className="muted">
              średnio na okrążeniu, wobec: {result.vs}
            </span>
          </h3>
          <ol className="corner-losses">
            {result.corners.map((c) => (
              <li key={c.corner}>
                <b>Zakręt {c.corner}</b>
                <span>{c.text}</span>
                <strong>
                  +{(c.loss_ms / 1000).toFixed(2).replace(".", ",")} s
                </strong>
              </li>
            ))}
          </ol>
        </div>
      )}
      {result.targets.length > 0 && (
        <div>
          <h3>
            Kryteria sesji
            <span className="muted">
              {result.met
                ? "wszystkie spełnione"
                : `spełnione ${result.targets.filter((t) => t.done).length} z ${result.targets.length}`}
            </span>
          </h3>
          <TargetList targets={result.targets} />
        </div>
      )}
      {goal && result.goal && (
        <div className="next-goal">
          <TargetIcon size={18} />
          <div>
            <small>Cel na następną jazdę</small>
            <strong>{result.goal}</strong>
          </div>
        </div>
      )}
    </div>
  );
}

export const hasResult = (r: RideResult | null): r is RideResult =>
  !!r &&
  !!(
    r.race ||
    r.corners.length ||
    r.targets.length ||
    r.goal ||
    r.drill?.reps.length
  );

/** Panel w analizie przejazdu. */
export function RideResultPanel({
  attemptId,
  version,
}: {
  attemptId: string;
  version: unknown;
}) {
  const result = useRideResult(attemptId, version);
  if (!hasResult(result)) return null;
  return (
    <section className="panel">
      <div className="panel-heading">
        <h2>Podsumowanie jazdy</h2>
      </div>
      <div className="panel-body">
        <RideResultView result={result} />
      </div>
    </section>
  );
}
