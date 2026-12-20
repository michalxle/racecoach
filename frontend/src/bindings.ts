/** Przypisania sterowania: jeden przycisk albo klawisz steruje tylko jedną funkcją (te same zasady co backend/racecoach/controls.py). */
export type Sections = Record<string, Record<string, string>>;
export type Use = {
  section: string;
  /** Klucz w sekcji, który trzyma przypisanie (BUTTON, KEY, AXLE albo GEAR_n); "-1" je usuwa. */
  field: string;
  label: string;
  /** Co jest zajęte – równe u dwóch funkcji oznacza powtórzenie. */
  id: string;
  kind: "button" | "key" | "axis";
};

export const AXES: [string, string][] = [
  ["STEER", "Kierownica"],
  ["THROTTLE", "Gaz"],
  ["BRAKES", "Hamulec"],
  ["CLUTCH", "Sprzęgło"],
  ["HANDBRAKE", "Hamulec ręczny (oś)"],
];
export const BUTTONS: [string, string][] = [
  ["GEARUP", "Bieg w górę"],
  ["GEARDN", "Bieg w dół"],
  ["HANDBRAKE", "Hamulec ręczny (przycisk)"],
  ["ABSUP", "ABS +"],
  ["ABSDN", "ABS −"],
  ["TCUP", "Kontrola trakcji +"],
  ["TCDN", "Kontrola trakcji −"],
  ["BALANCEUP", "Balans hamulców +"],
  ["BALANCEDN", "Balans hamulców −"],
  ["TURBOUP", "Turbo +"],
  ["TURBODN", "Turbo −"],
  ["ENGINE_BRAKE_UP", "Hamowanie silnikiem +"],
  ["ENGINE_BRAKE_DN", "Hamowanie silnikiem −"],
  ["KERS", "KERS"],
  ["DRS", "DRS"],
  ["ACTION_HEADLIGHTS", "Światła"],
  ["ACTION_HEADLIGHTS_FLASH", "Mignięcie światłami"],
  ["ACTION_HORN", "Klakson"],
  ["GLANCELEFT", "Spojrzenie w lewo"],
  ["GLANCERIGHT", "Spojrzenie w prawo"],
  ["GLANCEBACK", "Spojrzenie do tyłu"],
  ["ACTION_CHANGE_CAMERA", "Zmiana kamery"],
];
/** Pauza i sesja: w grze obsługuje je aplikacja RaceCoach (Custom Shaders Patch). */
export const SESSION_BUTTONS: [string, string][] = [
  ["RACECOACH_PAUSE", "Pauza i powrót do jazdy"],
  ["RACECOACH_START", "Wyjazd na tor"],
  ["RACECOACH_PITS", "Powrót do boksu"],
  ["RACECOACH_RESTART", "Sesja od nowa"],
  ["RACECOACH_FINISH", "Zakończenie jazdy"],
  ["RACECOACH_TALK", "Rozmowa z instruktorem (przytrzymaj)"],
];
export const GEARS = [
  "GEAR_1",
  "GEAR_2",
  "GEAR_3",
  "GEAR_4",
  "GEAR_5",
  "GEAR_6",
  "GEAR_7",
  "GEAR_R",
];
export const gearName = (g: string) =>
  g === "GEAR_R" ? "Wsteczny" : `Bieg ${g.slice(5)}`;

const taken = (v: string | undefined): v is string => !!v && v !== "-1";

export function uses(sections: Sections): Use[] {
  const found: Use[] = [];
  const device = (s: Record<string, string>) => s.JOY.toUpperCase();
  for (const [section, label] of AXES) {
    const s = sections[section] ?? {};
    if (taken(s.JOY) && taken(s.AXLE))
      found.push({
        section,
        field: "AXLE",
        label,
        id: `a/${device(s)}/${s.AXLE}`,
        kind: "axis",
      });
  }
  for (const [section, label] of [...BUTTONS, ...SESSION_BUTTONS]) {
    const s = sections[section] ?? {};
    if (taken(s.JOY) && taken(s.BUTTON))
      found.push({
        section,
        field: "BUTTON",
        label,
        // Ten sam przycisk z innym przyciskiem pomocniczym (Content Manager) to inna kombinacja.
        id: `b/${device(s)}/${s.BUTTON}/${taken(s.BUTTON_MODIFICATOR) ? s.BUTTON_MODIFICATOR : ""}`,
        kind: "button",
      });
    const key = Number(s.KEY);
    if (s.KEY && key > 0)
      found.push({ section, field: "KEY", label, id: `k/${key}`, kind: "key" });
  }
  const shifter = sections.SHIFTER ?? {};
  if (shifter.ACTIVE === "1" && taken(shifter.JOY))
    for (const g of GEARS)
      if (taken(shifter[g]))
        found.push({
          section: "SHIFTER",
          field: g,
          label: gearName(g),
          id: `b/${device(shifter)}/${shifter[g]}/`,
          kind: "button",
        });
  return found;
}

/** Ile z osi widzi gra: 0 = puszczony, 1 = wciśnięty do końca. `raw` to odczyt urządzenia 0..1, MIN i MAX są w zakresie -1..1. */
export function pedalValue(raw: number, min = "-1", max = "1") {
  const from = Number(min),
    to = Number(max);
  if (from === to) return 0;
  return Math.min(1, Math.max(0, (raw * 2 - 1 - from) / (to - from)));
}

/** Inne funkcje na tym samym przycisku, klawiszu albo osi co podane pole. */
export function sameBinding(
  sections: Sections,
  section: string,
  fields: string[],
): Use[] {
  const all = uses(sections);
  const own = (u: Use) => u.section === section && fields.includes(u.field);
  const ids = new Set(all.filter(own).map((u) => u.id));
  return all.filter((u) => !own(u) && ids.has(u.id));
}

/** Powtórzone przyciski i klawisze: grupy funkcji, które trzeba rozdzielić przed zapisem. */
export function duplicates(sections: Sections): Use[][] {
  const groups = new Map<string, Use[]>();
  for (const u of uses(sections))
    if (u.kind !== "axis") groups.set(u.id, [...(groups.get(u.id) ?? []), u]);
  return [...groups.values()].filter((g) => g.length > 1);
}

/** Sekcje po nowym przypisaniu i funkcje, które już zajmują ten sam przycisk, klawisz albo oś. */
export function assign(
  sections: Sections,
  section: string,
  values: Record<string, string>,
): { sections: Sections; others: Use[] } {
  const old = sections[section] ?? {};
  const next = { ...old, ...values };
  if (values.JOY && taken(old.JOY) && values.JOY !== old.JOY)
    // Sekcja ma jedno urządzenie, więc jej pozostałe przypisania przeszłyby po cichu na nowe.
    for (const field of ["BUTTON", "AXLE", ...GEARS])
      if (taken(old[field]) && !(field in values)) next[field] = "-1";
  const result = { ...sections, [section]: next };
  return {
    sections: result,
    others: sameBinding(result, section, Object.keys(values)),
  };
}
