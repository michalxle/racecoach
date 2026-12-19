/** Baza kierownicy DD w zakładce Sterowanie: te same ustawienia FFB, co w DD Control.
 *  Opis pól (nazwy, zakresy, jednostki) przychodzi z wheel-control na stanowisku, więc panel obsługuje
 *  OpenFFBoard i FFBeast bez osobnego kodu. */
import { useEffect, useState } from "react";
import { RefreshCw, Zap } from "lucide-react";
import { Button } from "./ui";

export type Wheel = { firmware: string; values: Record<string, number> };
type WheelField = {
  key: string;
  label: string;
  kind: string;
  unit: string;
  description: string;
  min: number;
  max: number;
  step: number;
  scale: number;
  decimals: number;
  sliderMin: number;
  sliderMax: number;
  options: { label: string; value: number }[];
};
export type WheelSchema = {
  firmware: string;
  name: string;
  strength_key: string;
  max_strength: number;
  sections: { title: string; subtitle: string; fields: WheelField[] }[];
  values: Record<string, number>;
};

export function WheelBase({
  stationId,
  traineeId,
  online,
  base,
  own,
  mode,
  canEdit,
  run,
  onChange,
  notify,
}: {
  stationId: string;
  /** Kursant, którego zgoda instruktora dotyczy; instruktor jej nie potrzebuje. */
  traineeId?: string;
  online: boolean;
  base?: Wheel;
  own?: Wheel;
  mode: "station" | "trainee";
  canEdit: boolean;
  run: (path: string, body?: unknown) => Promise<Record<string, unknown>>;
  onChange: (wheel: Wheel | undefined) => void;
  notify: (text: string, error?: boolean) => void;
}) {
  const [schema, setSchema] = useState<WheelSchema | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const path = `/stations/${encodeURIComponent(stationId)}/controls/wheel`;
  useEffect(() => {
    setSchema(null);
    setProblem("");
  }, [stationId]);

  async function load() {
    setBusy(true);
    setProblem("");
    try {
      setSchema(
        (await run(path, { trainee_id: traineeId })) as unknown as WheelSchema,
      );
    } catch (e) {
      setSchema(null);
      setProblem((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  // Ustawienia zapisane dla innej bazy (inny firmware) nie pasują do tego stanowiska.
  const mine = own && own.firmware === schema?.firmware ? own.values : {};
  const station =
    mode === "trainee" && base?.firmware === schema?.firmware
      ? (base?.values ?? {})
      : {};
  const value = (key: string) =>
    mine[key] ?? station[key] ?? schema?.values[key] ?? 0;
  const set = (key: string, v: number) =>
    schema &&
    onChange({ firmware: schema.firmware, values: { ...mine, [key]: v } });

  async function applyNow() {
    if (!schema) return;
    setBusy(true);
    try {
      const values: Record<string, number> = {};
      for (const s of schema.sections)
        for (const f of s.fields)
          if (value(f.key) !== schema.values[f.key])
            values[f.key] = value(f.key);
      if (!Object.keys(values).length)
        return notify("Baza ma już te ustawienia.");
      const done = (await run(`${path}/apply`, {
        values,
        trainee_id: traineeId,
      })) as {
        values: Record<string, number>;
      };
      setSchema({ ...schema, values: { ...schema.values, ...done.values } });
      notify("Baza potwierdziła ustawienia.");
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  function field(f: WheelField) {
    const raw = value(f.key);
    const changed = mine[f.key] !== undefined;
    const shown = (v: number) => (v * f.scale).toFixed(f.decimals);
    if (f.kind === "toggle")
      return (
        <label key={f.key} className="check-row">
          <input
            type="checkbox"
            checked={raw === 1}
            disabled={!canEdit}
            onChange={(e) => set(f.key, e.target.checked ? 1 : 0)}
          />
          {f.label}
        </label>
      );
    if (f.options.length)
      return (
        <label key={f.key} className={changed ? "controls-own" : ""}>
          {f.label}
          <select
            value={raw}
            disabled={!canEdit}
            onChange={(e) => set(f.key, Number(e.target.value))}
          >
            {f.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
      );
    return (
      <label
        key={f.key}
        className={changed ? "controls-own" : ""}
        title={f.description}
      >
        <span className="wheel-label">
          {f.label}
          <strong>
            {shown(raw)} {f.unit}
          </strong>
        </span>
        <input
          type="range"
          min={f.sliderMin}
          max={Math.min(f.sliderMax, f.max)}
          step={f.step}
          value={raw}
          disabled={!canEdit}
          onChange={(e) => set(f.key, Number(e.target.value))}
        />
      </label>
    );
  }

  return (
    <section className="panel controls-section">
      <h2>Baza kierownicy (jak w DD Control)</h2>
      <p className="muted">
        Moc i kąt obrotu samej bazy oraz efekty: tłumienie, tarcie, bezwładność,
        sprężyna, blokada. Działają niezależnie od siły FFB w grze.
      </p>
      <div className="controls-actions">
        <Button
          secondary
          disabled={!online || busy}
          onClick={() => void load()}
        >
          <RefreshCw size={15} />
          {schema ? "Odczytaj ponownie" : "Odczytaj ustawienia bazy"}
        </Button>
        {schema && (
          <Button disabled={!canEdit || busy} onClick={() => void applyNow()}>
            <Zap size={15} />
            Zastosuj teraz
          </Button>
        )}
        {schema && own && (
          <button
            className="text-button"
            disabled={!canEdit}
            onClick={() => onChange(undefined)}
          >
            {mode === "trainee"
              ? "Przywróć ustawienia stanowiska"
              : "Wyczyść zapisane ustawienia bazy"}
          </button>
        )}
      </div>
      {!online && <p className="muted">Stanowisko jest offline.</p>}
      {problem && (
        <div className="notice error" role="alert">
          {problem}. Na stanowisku potrzebny jest folder wheel-control
          (START-Stanowisko.bat wykryje go obok folderu racecoach) i zamknięty
          program DD Control.
        </div>
      )}
      {schema && (
        <>
          <p className="muted">
            {schema.name} · moc ograniczona na tym stanowisku do{" "}
            {schema.max_strength}%. „Zapisz” u góry zapamiętuje ustawienia na
            kolejne jazdy, „Zastosuj teraz” zmienia bazę od razu, żeby można
            było ją poczuć.
          </p>
          {schema.sections.map((s) => (
            <div key={s.title} className="controls-axis">
              <div className="controls-row">
                <strong>{s.title}</strong>
                <span className="muted">{s.subtitle}</span>
              </div>
              <div className="form-grid">{s.fields.map(field)}</div>
            </div>
          ))}
        </>
      )}
    </section>
  );
}
