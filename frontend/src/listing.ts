/** Wyszukiwanie, filtry i sortowanie list w panelu oraz treningi z planu według dni. Bez Reacta, żeby dało się to testować. */

/** Tekst do porównań: małe litery, bez polskich znaków. */
export const fold = (text: string) =>
  text
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/ł/g, "l");

/** Każde słowo zapytania musi wystąpić w tekście (w dowolnej kolejności). */
export const matches = (query: string, text: string) => {
  const hay = fold(text);
  return fold(query)
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => hay.includes(word));
};

export type ScenarioLike = {
  id: string;
  title: string;
  track_id: string;
  track_name: string;
  car: string;
  mode: string;
  duration: number;
  archived?: boolean;
  created?: number | null;
  last_used?: number | null;
  conditions: { rain: number };
  drill?: { name: string } | null;
};

export type ScenarioSort = "newest" | "used" | "name" | "track";
export type ScenarioFilter = {
  track: string;
  car: string;
  /** "" wszystkie, "dry" sucho, "rain" deszcz */
  weather: "" | "dry" | "rain";
  /** "" wszystkie, "laps" całe okrążenia, "drill" ćwiczenie odcinka */
  kind: "" | "laps" | "drill";
  sort: ScenarioSort;
};
export const noFilter: ScenarioFilter = {
  track: "",
  car: "",
  weather: "",
  kind: "",
  sort: "newest",
};

export const sortNames: Record<ScenarioSort, string> = {
  newest: "Najnowsze",
  used: "Ostatnio używane",
  name: "Nazwa A–Z",
  track: "Tor",
};

export function filterScenarios<T extends ScenarioLike>(
  list: T[],
  f: ScenarioFilter,
): T[] {
  const kept = list.filter(
    (e) =>
      (!f.track || e.track_id === f.track) &&
      (!f.car || e.car === f.car) &&
      (!f.weather || (f.weather === "rain") === e.conditions.rain > 0) &&
      (!f.kind || (f.kind === "drill") === !!e.drill),
  );
  const byName = (a: T, b: T) => a.title.localeCompare(b.title, "pl");
  const order: Record<ScenarioSort, (a: T, b: T) => number> = {
    newest: (a, b) => (b.created ?? 0) - (a.created ?? 0) || byName(a, b),
    used: (a, b) => (b.last_used ?? 0) - (a.last_used ?? 0) || byName(a, b),
    name: byName,
    track: (a, b) =>
      a.track_name.localeCompare(b.track_name, "pl") || byName(a, b),
  };
  return [...kept].sort(order[f.sort]);
}

/** Ile filtrów (bez sortowania) zawęża listę. */
export const activeFilters = (f: ScenarioFilter) =>
  [f.track, f.car, f.weather, f.kind].filter(Boolean).length;

// ---------------------------------------------------------------- treningi z planu według dni

export type PlanItemLike = {
  id: string;
  title: string;
  exercise_id: string;
  mode: string;
  status: string;
  scheduled: string | null;
  sequence: number;
};

/** Do zrobienia: nie przejechane, nie zaliczone i nie pominięte. */
export const OPEN_STATUSES = ["planned", "ready", "repeat", "cut"];

/** Data w formacie z planu (RRRR-MM-DD) według czasu lokalnego. */
export const isoDay = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Treningi z planu na dzień: najpierw do zrobienia, w kolejności planu. */
export function itemsOn<T extends PlanItemLike>(
  items: T[],
  day: string | null,
) {
  return items
    .filter((i) => i.scheduled === day)
    .sort(
      (a, b) =>
        Number(!OPEN_STATUSES.includes(a.status)) -
          Number(!OPEN_STATUSES.includes(b.status)) || a.sequence - b.sequence,
    );
}

/** Podpowiedź na dzień zajęć: treningi do zrobienia z tego dnia (sesje grupowe odpadają). */
export const planForDay = <T extends PlanItemLike>(items: T[], day: string) =>
  itemsOn(items, day).filter(
    (i) => OPEN_STATUSES.includes(i.status) && i.mode !== "multiplayer",
  );

/** Znaczniki do kalendarza: ile treningów do zrobienia i ile już przejechanych w każdym dniu. */
export function dayMarks(items: PlanItemLike[]) {
  const marks = new Map<string, { open: number; done: number }>();
  for (const i of items) {
    if (!i.scheduled) continue;
    const m = marks.get(i.scheduled) ?? { open: 0, done: 0 };
    if (OPEN_STATUSES.includes(i.status)) m.open += 1;
    else m.done += 1;
    marks.set(i.scheduled, m);
  }
  return marks;
}

/** Siatka miesiąca od poniedziałku: 6 tygodni po 7 dni, dni spoza miesiąca to null. */
export function monthGrid(year: number, month: number) {
  const first = new Date(year, month, 1);
  const offset = (first.getDay() + 6) % 7;
  const days = new Date(year, month + 1, 0).getDate();
  const cells: (string | null)[] = [];
  for (let i = 0; i < 42; i++) {
    const day = i - offset + 1;
    cells.push(
      day >= 1 && day <= days ? isoDay(new Date(year, month, day)) : null,
    );
  }
  while (cells.length > 28 && cells.slice(-7).every((c) => c === null))
    cells.splice(-7);
  return cells;
}

/** Czas mm:ss do odliczania. */
export const clock = (seconds: number) =>
  `${Math.floor(Math.max(0, seconds) / 60)}:${String(Math.floor(Math.max(0, seconds) % 60)).padStart(2, "0")}`;
