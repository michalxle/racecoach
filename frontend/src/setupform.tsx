/** Ustawienia auta zmieniane przy postoju w boksie: ciśnienia opon i pozostałe pozycje menu setupu. */
import type { SetupItem } from "./types";

export type SetupValues = Record<string, number>;

// Te pozycje mają w panelu osobne pola albo przyciski.
const ELSEWHERE = ["COMPOUND", "FUEL", "ABS", "TRACTION_CONTROL"];
const WHEELS: Record<string, string> = {
  LF: "lewe przednie",
  RF: "prawe przednie",
  LR: "lewe tylne",
  RR: "prawe tylne",
};
const NAMES: [RegExp, string][] = [
  [/^PRESSURE$/, "Ciśnienie"],
  [/^CAMBER$/, "Pochylenie koła"],
  [/^TOE_OUT$/, "Zbieżność"],
  [/^BRAKE_POWER_MULT$/, "Siła hamowania"],
  [/^FRONT_BIAS$/, "Balans hamulców (przód)"],
  [/^WING_\d+$/, "Skrzydło"],
  [/^ARB_FRONT$/, "Stabilizator przedni"],
  [/^ARB_REAR$/, "Stabilizator tylny"],
  [/^SPRING_RATE$/, "Sprężyna"],
  [/^ROD_LENGTH$/, "Wysokość zawieszenia"],
  [/^DIFF_POWER$/, "Dyferencjał – gaz"],
  [/^DIFF_COAST$/, "Dyferencjał – hamowanie"],
  [/^DIFF_PRELOAD$/, "Dyferencjał – napięcie wstępne"],
  [/^FINAL_RATIO$|^FINAL_GEAR_RATIO$/, "Przełożenie główne"],
  [/^(INTERNAL_)?GEAR_1$/, "Przełożenie 1. biegu"],
  [/^(INTERNAL_)?GEAR_2$/, "Przełożenie 2. biegu"],
  [/^(INTERNAL_)?GEAR_3$/, "Przełożenie 3. biegu"],
  [/^(INTERNAL_)?GEAR_4$/, "Przełożenie 4. biegu"],
  [/^(INTERNAL_)?GEAR_5$/, "Przełożenie 5. biegu"],
  [/^(INTERNAL_)?GEAR_6$/, "Przełożenie 6. biegu"],
  [/^(INTERNAL_)?GEAR_7$/, "Przełożenie 7. biegu"],
  [/^GEARSET$/, "Zestaw przełożeń"],
  [/^DAMP_FAST_BUMP$/, "Amortyzator – szybkie ugięcie"],
  [/^DAMP_FAST_REBOUND$/, "Amortyzator – szybkie odbicie"],
  [/^DAMP_BUMP$/, "Amortyzator – ugięcie"],
  [/^DAMP_REBOUND$/, "Amortyzator – odbicie"],
  [/^PACKER_RANGE$/, "Ogranicznik ugięcia"],
  [/^BUMP_STOP_RATE$/, "Twardość odbojnika"],
  [/^ENGINE_LIMITER$/, "Ogranicznik obrotów"],
];

export function setupLabel(item: SetupItem) {
  const wheel = item.name.match(/_(LF|RF|LR|RR)$/)?.[1];
  const base = wheel ? item.name.slice(0, -3) : item.name;
  const name = NAMES.find(([pattern]) => pattern.test(base))?.[1];
  if (!name) return item.label || item.name;
  return wheel ? `${name} – ${WHEELS[wheel]}` : name;
}

const shown = (item: SetupItem, value: number) =>
  item.items?.[value - item.min] ??
  `${(value * (item.mult || 1)).toLocaleString("pl-PL", { maximumFractionDigits: 2 })}${item.units ? ` ${item.units}` : ""}`;

function Field({
  item,
  value,
  onChange,
}: {
  item: SetupItem;
  value: number | undefined;
  onChange: (value: number | undefined) => void;
}) {
  const current = value ?? item.value;
  const set = (v: number) => {
    const next = Math.min(item.max, Math.max(item.min, v));
    onChange(next === item.value ? undefined : next);
  };
  const label = setupLabel(item);
  return (
    <div className={`setup-item ${value === undefined ? "" : "changed"}`}>
      <span>{label}</span>
      <button
        type="button"
        className="icon-button"
        aria-label={`${label}: mniej`}
        disabled={current <= item.min}
        onClick={() => set(current - (item.step || 1))}
      >
        −
      </button>
      <strong
        className="mono"
        title={`Zakres: ${shown(item, item.min)} – ${shown(item, item.max)}`}
      >
        {shown(item, current)}
      </strong>
      <button
        type="button"
        className="icon-button"
        aria-label={`${label}: więcej`}
        disabled={current >= item.max}
        onClick={() => set(current + (item.step || 1))}
      >
        +
      </button>
    </div>
  );
}

export function SetupForm({
  items,
  values,
  onChange,
}: {
  items: SetupItem[];
  values: SetupValues;
  onChange: (values: SetupValues) => void;
}) {
  const usable = items.filter(
    (i) => !i.readonly && !ELSEWHERE.includes(i.name) && i.max > i.min,
  );
  const group = (list: SetupItem[]) =>
    list.map((item) => (
      <Field
        key={item.name}
        item={item}
        value={values[item.name]}
        onChange={(v) => {
          const { [item.name]: _, ...rest } = values;
          onChange(v === undefined ? rest : { ...rest, [item.name]: v });
        }}
      />
    ));
  const pressures = usable.filter((i) => i.name.startsWith("PRESSURE_"));
  const others = usable.filter((i) => !i.name.startsWith("PRESSURE_"));
  const changed = (list: SetupItem[]) =>
    list.filter((i) => values[i.name] !== undefined).length;
  return (
    <>
      {pressures.length > 0 && (
        <details className="wide setup-group">
          <summary>
            Ciśnienie opon
            {changed(pressures) > 0 && ` · zmiany: ${changed(pressures)}`}
          </summary>
          {group(pressures)}
        </details>
      )}
      {others.length > 0 && (
        <details className="wide setup-group">
          <summary>
            Inne ustawienia auta
            {changed(others) > 0 && ` · zmiany: ${changed(others)}`}
          </summary>
          {group(others)}
        </details>
      )}
    </>
  );
}
