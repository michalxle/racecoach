/** Listy wyboru z wyszukiwarką: jedno pole do wszystkich list, które rosną razem z ośrodkiem (scenariusze, kursanci, stanowiska…). */
import { CarThumb } from "./cars";
import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { Check, ChevronDown, Search, SlidersHorizontal } from "lucide-react";
import { date } from "./api";
import {
  activeFilters,
  filterScenarios,
  matches,
  noFilter,
  sortNames,
} from "./listing";
import type { ScenarioFilter, ScenarioSort } from "./listing";
import type { Data, Exercise } from "./types";

export type Option = {
  value: string;
  label: string;
  detail?: string;
  disabled?: boolean;
  /** Identyfikator auta: przy pozycji pojawia się jego miniatura. */
  car?: string;
  /** Dodatkowy tekst do wyszukiwania (np. tor i auto), niewidoczny na liście. */
  keywords?: string;
};

const MAX_SHOWN = 300;
/** Do tylu pozycji lista nie ma wyszukiwarki: wygląda tak samo, ale nie ma czego szukać. */
const SHORT = 6;
/** Otwarta lista jest co najmniej tak szeroka, żeby opisy przy wąskich polach się mieściły. */
const MIN_WIDTH = 260;
const EDGE = 8;

/** Widoczny obszar pola: ekran przycięty przez przewijane rodzicielskie bloki (okno, tabela, lista). */
function visibleArea(el: HTMLElement) {
  const area = {
    top: 0,
    left: 0,
    bottom: innerHeight,
    right: document.documentElement.clientWidth,
  };
  for (let p = el.parentElement; p; p = p.parentElement) {
    const style = getComputedStyle(p);
    if (!/(auto|scroll|hidden)/.test(style.overflowX + style.overflowY))
      continue;
    const r = p.getBoundingClientRect();
    area.top = Math.max(area.top, r.top);
    area.left = Math.max(area.left, r.left);
    area.bottom = Math.min(area.bottom, r.bottom);
    area.right = Math.min(area.right, r.right);
  }
  return area;
}

/** Rozwijana lista z wyszukiwaniem (wiele słów, bez polskich znaków), obsługą klawiatury i ograniczoną wysokością.
 *  ``label`` pusty = samo pole (np. w wierszu tabeli); wtedy podaj ``ariaLabel``. */
export function SearchSelect({
  label,
  value,
  options,
  onChange,
  placeholder = "Wybierz…",
  hint,
  ariaLabel,
  required,
  disabled,
  compact,
  toolbar,
  emptyText = "Brak wyników",
  className = "",
  custom,
}: {
  label: ReactNode;
  value: string;
  options: Option[];
  onChange: (value: string) => void;
  placeholder?: string;
  hint?: ReactNode;
  ariaLabel?: string;
  required?: boolean;
  disabled?: boolean;
  /** Węższe pole bez marginesu, do pasków narzędzi i wierszy list. */
  compact?: boolean;
  /** Filtry i sortowanie nad listą. */
  toolbar?: ReactNode;
  emptyText?: string;
  className?: string;
  /** Pozwala wpisać wartość spoza listy (np. identyfikator auta z gry); podpis opcji, np. „Użyj identyfikatora”. */
  custom?: string;
}) {
  const [open, setOpen] = useState(false),
    [query, setQuery] = useState(""),
    [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null),
    trigger = useRef<HTMLButtonElement>(null),
    input = useRef<HTMLInputElement>(null),
    list = useRef<HTMLUListElement>(null),
    popover = useRef<HTMLDivElement>(null);
  const id = useId();
  const selected =
    options.find((o) => o.value === value) ??
    (custom && value
      ? { value, label: value, detail: "spoza listy", car: undefined }
      : undefined);
  const searchable = options.length > SHORT || !!custom || !!toolbar;
  const found = useMemo(() => {
    const hits = options.filter((o) =>
      matches(query, `${o.label} ${o.detail ?? ""} ${o.keywords ?? ""}`),
    );
    const typed = query.trim();
    if (custom && typed && !options.some((o) => o.value === typed))
      hits.push({ value: typed, label: `${custom}: ${typed}` });
    return hits;
  }, [options, query, custom]);
  const shown = found.slice(0, MAX_SHOWN);
  const place = useRef<() => void>(() => {});
  // Otwarta lista leży na warstwie nad stroną i oknami (popover), przypięta do pola: nie rozpycha okna ani strony.
  useLayoutEffect(() => {
    const el = popover.current,
      field = trigger.current;
    if (!open || !el || !field) return;
    place.current = () => {
      const r = field.getBoundingClientRect(),
        area = visibleArea(field);
      if (r.bottom < area.top || r.top > area.bottom) {
        setOpen(false); // pole zniknęło z widoku po przewinięciu
        return;
      }
      const vw = document.documentElement.clientWidth;
      const width = Math.min(Math.max(r.width, MIN_WIDTH), vw - 2 * EDGE);
      el.style.width = `${width}px`;
      el.style.left = `${Math.min(Math.max(r.left, EDGE), vw - width - EDGE)}px`;
      el.style.maxHeight = "none";
      const natural = el.scrollHeight,
        below = innerHeight - r.bottom - 4 - EDGE,
        above = r.top - 4 - EDGE;
      // W dół, chyba że tam brakuje miejsca, a w górze jest go więcej.
      if (natural <= below || below >= above) {
        el.style.top = `${r.bottom + 4}px`;
        el.style.maxHeight = `${below}px`;
        el.dataset.side = "below";
      } else {
        el.style.top = `${r.top - 4 - Math.min(natural, above)}px`;
        el.style.maxHeight = `${above}px`;
        el.dataset.side = "above";
      }
    };
    try {
      el.showPopover();
    } catch {
      // przeglądarka bez warstwy popover: lista zostaje w miejscu jak dawniej
    }
    place.current();
    const follow = (e: Event) => {
      if (e.target instanceof Node && el.contains(e.target)) return; // przewijanie samej listy
      place.current();
    };
    const resize = () => place.current();
    window.addEventListener("scroll", follow, true);
    window.addEventListener("resize", resize);
    return () => {
      window.removeEventListener("scroll", follow, true);
      window.removeEventListener("resize", resize);
      try {
        if (el.matches(":popover-open")) el.hidePopover();
      } catch {
        // już zamknięta
      }
    };
  }, [open]);
  // Wyszukiwanie zmienia wysokość listy: lista otwarta w górę musi zostać przy polu.
  useLayoutEffect(() => {
    if (open) place.current();
  }, [open, shown.length]);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      // Powiększone zdjęcie auta leży nad listą; jego zamknięcie nie zamyka listy.
      if (e.target instanceof Element && e.target.closest(".car-photo")) return;
      // Ścieżka z chwili kliknięcia: wybrana pozycja zagnieżdżonej listy (filtr) mogła już zniknąć ze strony.
      if (root.current && !e.composedPath().includes(root.current))
        setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActive(
      Math.max(
        0,
        options.findIndex((o) => o.value === value),
      ),
    );
    setTimeout(
      () => (input.current ?? list.current)?.focus({ preventScroll: true }),
      0,
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  useEffect(() => {
    list.current
      ?.querySelector(`[data-index="${active}"]`)
      ?.scrollIntoView({ block: "nearest" });
  }, [active, open]);
  function choose(option?: Option) {
    if (!option || option.disabled) return;
    onChange(option.value);
    setOpen(false);
    trigger.current?.focus();
  }
  function keys(e: KeyboardEvent) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => Math.min(a + 1, shown.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(a - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      choose(shown[active]);
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation(); // Escape zamyka listę, a nie całe okno dialogowe
      setOpen(false);
      trigger.current?.focus();
    }
  }
  return (
    <div
      className={`search-select ${compact ? "compact" : ""} ${className}`}
      ref={root}
    >
      {label && <span className="ss-label">{label}</span>}
      <button
        ref={trigger}
        type="button"
        className="ss-trigger"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        disabled={disabled}
        onClick={() => setOpen(!open)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" && !open) {
            e.preventDefault();
            setOpen(true);
          }
        }}
      >
        {selected?.car && !compact && <CarThumb car={selected.car} still />}
        {selected ? (
          <span className="ss-value">
            <b>{selected.label}</b>
            {selected.detail && !compact && <small>{selected.detail}</small>}
          </span>
        ) : (
          <span className="ss-placeholder">{placeholder}</span>
        )}
        <ChevronDown size={15} />
      </button>
      {required && (
        // Pole wymagane jak zwykła lista: przeglądarka nie wyśle formularza bez wyboru.
        <input
          className="ss-required"
          tabIndex={-1}
          aria-hidden
          required
          value={selected ? value : ""}
          onChange={() => {}}
          onFocus={() => trigger.current?.focus()}
        />
      )}
      {hint && <span className="ss-hint">{hint}</span>}
      {open && (
        <div className="ss-popover" ref={popover} popover="manual">
          {searchable && (
            <div className="ss-search">
              <Search size={14} />
              <input
                ref={input}
                role="combobox"
                aria-expanded
                aria-controls={id}
                aria-activedescendant={
                  shown.length ? `${id}-${active}` : undefined
                }
                aria-label="Szukaj na liście"
                placeholder="Szukaj…"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setActive(0);
                }}
                onKeyDown={keys}
              />
            </div>
          )}
          {toolbar && <div className="ss-toolbar">{toolbar}</div>}
          <ul
            role="listbox"
            id={id}
            ref={list}
            tabIndex={-1}
            aria-activedescendant={
              !searchable && shown.length ? `${id}-${active}` : undefined
            }
            onKeyDown={searchable ? undefined : keys}
          >
            {shown.map((o, i) => (
              <li
                key={o.value}
                id={`${id}-${i}`}
                data-index={i}
                role="option"
                aria-selected={o.value === value}
                aria-disabled={o.disabled}
                className={`${i === active ? "active" : ""} ${o.disabled ? "disabled" : ""}`}
                onMouseDown={(e) => {
                  e.preventDefault();
                  choose(o);
                }}
                onMouseEnter={() => setActive(i)}
              >
                {o.car && <CarThumb car={o.car} />}
                <span>
                  {o.label}
                  {o.detail && <small>{o.detail}</small>}
                </span>
                {o.value === value && <Check size={14} />}
              </li>
            ))}
            {!shown.length && <li className="ss-empty">{emptyText}</li>}
          </ul>
          {searchable && (
            <div className="ss-count">
              {found.length > MAX_SHOWN
                ? `Pierwsze ${MAX_SHOWN} z ${found.length} – zawęź wyszukiwanie`
                : `${found.length} z ${options.length}`}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** Lista z polami wyboru i wyszukiwarką: gdy trzeba zaznaczyć kilka osób. */
export function PickList({
  legend,
  options,
  chosen,
  onToggle,
  limit,
}: {
  legend: ReactNode;
  options: Option[];
  chosen: string[];
  onToggle: (value: string) => void;
  /** Ile można zaznaczyć (np. liczba miejsc); kolejne pola są wtedy nieaktywne. */
  limit?: number;
}) {
  const [query, setQuery] = useState("");
  const shown = options.filter((o) =>
    matches(query, `${o.label} ${o.detail ?? ""} ${o.keywords ?? ""}`),
  );
  return (
    <fieldset className="pick-list searchable">
      <legend>{legend}</legend>
      {options.length > 5 && (
        <div className="ss-search">
          <Search size={14} />
          <input
            aria-label="Szukaj na liście"
            placeholder="Szukaj…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      )}
      <div className="pick-items">
        {shown.map((o) => {
          const on = chosen.includes(o.value);
          return (
            <label key={o.value}>
              <input
                type="checkbox"
                checked={on}
                disabled={
                  o.disabled ||
                  (!on && limit !== undefined && chosen.length >= limit)
                }
                onChange={() => onToggle(o.value)}
              />
              <span>
                {o.label}
                {o.detail && <small>{o.detail}</small>}
              </span>
            </label>
          );
        })}
        {!shown.length && <p className="muted">Brak wyników</p>}
      </div>
    </fieldset>
  );
}

// ---------------------------------------------------------------- gotowe listy

export const traineeOptions = (data: Data): Option[] =>
  data.trainees.map((t) => ({
    value: t.id,
    label: t.name,
    detail: t.email,
  }));

/** Stanowiska z powodem, dla którego nie da się ich teraz wybrać. */
export const stationOptions = <
  S extends {
    id: string;
    name: string;
    online?: boolean;
    description?: string;
  },
>(
  stations: S[],
  why: (s: S) => string = () => "",
): Option[] =>
  stations.map((s) => {
    const reason = why(s);
    return {
      value: s.id,
      label: s.name,
      detail:
        [reason, s.description].filter(Boolean).join(" · ") ||
        (s.online === undefined ? "" : s.online ? "online" : "offline"),
      disabled: !!reason,
    };
  });

const scenarioDetail = (e: Exercise, data: Data) =>
  [
    e.track_name,
    data.carNames[e.car] ?? e.car,
    `${e.duration} min`,
    e.conditions.rain ? `deszcz ${Math.round(e.conditions.rain * 100)}%` : "",
    e.drill ? `odcinek: ${e.drill.name}` : "",
    e.created ? `dodany ${date(e.created).split(",")[0]}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

const SORT_KEY = "racecoach.scenarioSort";

/** Wybór scenariusza z filtrami (tor, auto, warunki, rodzaj) i sortowaniem w rozwijanym panelu. */
export function ScenarioSelect({
  data,
  exercises,
  value,
  onChange,
  label = "Scenariusz",
  required,
  emptyOption,
  why,
}: {
  data: Data;
  /** Lista do wyboru (np. tylko pasujące do trybu); domyślnie wszystkie aktualne. */
  exercises?: Exercise[];
  value: string;
  onChange: (id: string) => void;
  label?: ReactNode;
  required?: boolean;
  /** Pierwsza pozycja bez scenariusza, np. „Wszystkie”. */
  emptyOption?: string;
  /** Powód, dla którego scenariusza nie da się wybrać. */
  why?: (e: Exercise) => string;
}) {
  const base = exercises ?? data.exercises.filter((e) => !e.archived);
  const [filter, setFilter] = useState<ScenarioFilter>(() => ({
    ...noFilter,
    sort: (localStorage.getItem(SORT_KEY) as ScenarioSort) || "newest",
  }));
  const set = (patch: Partial<ScenarioFilter>) => {
    if (patch.sort) localStorage.setItem(SORT_KEY, patch.sort);
    setFilter({ ...filter, ...patch });
  };
  const visible = filterScenarios(base, filter);
  const options: Option[] = [
    ...(emptyOption ? [{ value: "", label: emptyOption }] : []),
    ...visible.map((e) => {
      const reason = why?.(e) ?? "";
      return {
        value: e.id,
        label: e.title,
        detail: [reason, scenarioDetail(e, data)].filter(Boolean).join(" · "),
        car: e.car,
        disabled: !!reason,
      };
    }),
  ];
  // Wybrany scenariusz zostaje widoczny w polu także wtedy, gdy filtr go ukrył.
  const chosen = base.find((e) => e.id === value);
  if (chosen && !visible.includes(chosen))
    options.push({
      value: chosen.id,
      label: chosen.title,
      detail: scenarioDetail(chosen, data),
      car: chosen.car,
      disabled: true,
    });
  return (
    <SearchSelect
      label={label}
      value={value}
      onChange={onChange}
      options={options}
      required={required}
      placeholder="Wybierz scenariusz…"
      emptyText={
        activeFilters(filter)
          ? "Żaden scenariusz nie pasuje do filtrów"
          : "Brak scenariuszy"
      }
      toolbar={
        <ScenarioFilters
          data={data}
          list={base}
          value={filter}
          onChange={set}
        />
      }
    />
  );
}

/** Filtry i sortowanie scenariuszy: w rozwijanej liście i na stronie Scenariusze. */
export function ScenarioFilters({
  data,
  list,
  value,
  onChange,
}: {
  data: Data;
  list: Exercise[];
  value: ScenarioFilter;
  onChange: (patch: Partial<ScenarioFilter>) => void;
}) {
  const tracks = [...new Map(list.map((e) => [e.track_id, e.track_name]))].sort(
    (a, b) => a[1].localeCompare(b[1], "pl"),
  );
  const cars = [...new Set(list.map((e) => e.car))]
    .map((c) => [c, data.carNames[c] ?? c] as const)
    .sort((a, b) => a[1].localeCompare(b[1], "pl"));
  const count = activeFilters(value);
  return (
    <div className="scenario-filters">
      <SearchSelect
        compact
        label=""
        ariaLabel="Filtruj po torze"
        value={value.track}
        onChange={(track) => onChange({ track })}
        options={[
          { value: "", label: "Każdy tor" },
          ...tracks.map(([id, name]) => ({ value: id, label: name })),
        ]}
      />
      <SearchSelect
        compact
        label=""
        ariaLabel="Filtruj po aucie"
        value={value.car}
        onChange={(car) => onChange({ car })}
        options={[
          { value: "", label: "Każde auto" },
          ...cars.map(([id, name]) => ({ value: id, label: name, detail: id })),
        ]}
      />
      <SearchSelect
        compact
        label=""
        ariaLabel="Filtruj po warunkach"
        value={value.weather}
        onChange={(v) => onChange({ weather: v as ScenarioFilter["weather"] })}
        options={[
          { value: "", label: "Każde warunki" },
          { value: "dry", label: "Sucho" },
          { value: "rain", label: "Deszcz" },
        ]}
      />
      <SearchSelect
        compact
        label=""
        ariaLabel="Filtruj po rodzaju"
        value={value.kind}
        onChange={(v) => onChange({ kind: v as ScenarioFilter["kind"] })}
        options={[
          { value: "", label: "Każdy rodzaj" },
          { value: "laps", label: "Całe okrążenia" },
          { value: "drill", label: "Ćwiczenie odcinka" },
        ]}
      />
      <span className="sort-pick">
        <SlidersHorizontal size={13} />
        <SearchSelect
          compact
          label=""
          ariaLabel="Sortuj"
          value={value.sort}
          onChange={(v) => onChange({ sort: v as ScenarioSort })}
          options={Object.entries(sortNames).map(([id, name]) => ({
            value: id,
            label: name,
          }))}
        />
      </span>
      {count > 0 && (
        <button
          type="button"
          className="text-button"
          onClick={() =>
            onChange({ track: "", car: "", weather: "", kind: "" })
          }
        >
          Wyczyść filtry ({count})
        </button>
      )}
    </div>
  );
}
