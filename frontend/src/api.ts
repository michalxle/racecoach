export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}
const fieldNames: Record<string, string> = {
  name: "Nazwa",
  email: "E-mail",
  password: "Hasło",
  current: "Obecne hasło",
  nickname: "Nick",
  title: "Nazwa",
  goal: "Cel sesji",
  text: "Wiadomość",
  duration: "Długość sesji",
  max_strength: "Limit mocy",
};
type Invalid = {
  type?: string;
  msg: string;
  loc?: (string | number)[];
  ctx?: Record<string, unknown>;
};
/** Błąd walidacji centrali po polsku, z nazwą pola. */
function invalid({ type = "", msg, loc = [], ctx = {} }: Invalid) {
  const field = String(loc[loc.length - 1] ?? "");
  const label = fieldNames[field] ?? field;
  const texts: Record<string, string> = {
    string_too_short: `co najmniej ${ctx.min_length} znaków`,
    string_too_long: `najwyżej ${ctx.max_length} znaków`,
    greater_than_equal: `co najmniej ${ctx.ge}`,
    less_than_equal: `najwyżej ${ctx.le}`,
    missing: "pole jest wymagane",
    string_pattern_mismatch: "zawiera niedozwolone znaki",
    int_parsing: "podaj liczbę całkowitą",
    int_from_float: "podaj liczbę całkowitą",
    float_parsing: "podaj liczbę",
  };
  // Własne komunikaty centrali są już pełnymi zdaniami po polsku.
  if (type === "value_error") return msg.replace(/^Value error, /, "");
  return `${label}: ${texts[type] ?? msg}`;
}

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch("/api" + path, {
    ...options,
    // X-RaceCoach: ekran stanowiska u agenta przyjmuje zmiany tylko z tym nagłówkiem (ochrona przed innymi stronami).
    headers: {
      "Content-Type": "application/json",
      "X-RaceCoach": "1",
      ...options.headers,
    },
  });
  if (!response.ok) {
    const data = await response
      .json()
      .catch(() => ({ detail: response.statusText }));
    const message =
      typeof data.detail === "string"
        ? data.detail
        : Array.isArray(data.detail)
          ? data.detail.map(invalid).join("; ")
          : "Nie udało się wykonać operacji";
    throw new ApiError(message, response.status);
  }
  return response.json();
}
export const post = <T>(path: string, body: unknown = {}) =>
  api<T>(path, { method: "POST", body: JSON.stringify(body) });
export function lapTime(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return "—";
  const milliseconds = Math.round(value * 1000);
  const mins = Math.floor(milliseconds / 60000);
  return `${mins}:${((milliseconds % 60000) / 1000).toFixed(3).padStart(6, "0")}`;
}
export function delta(value: number | null | undefined) {
  if (value == null) return "—";
  const rounded =
    (Math.sign(value) * Math.round(Math.abs(value) * 1000)) / 1000;
  return `${rounded > 0 ? "+" : ""}${rounded.toFixed(3)} s`;
}
export function date(value: number) {
  return new Intl.DateTimeFormat("pl-PL", {
    timeZone: "Europe/Warsaw",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value * 1000));
}
export const statusNames: Record<string, string> = {
  idle: "Gotowe",
  live: "W trakcie jazdy",
  paused: "Pauza",
  replay: "Analiza przejazdu",
  done: "Zrealizowany, do oceny",
  cut: "Przerwany przed czasem",
  waiting: "Czeka",
  skipped_training: "Pominięty",
  break: "Przerwa",
  error: "Wymaga uwagi",
  preparing: "Przygotowanie",
  ready: "Gotowe do startu",
  starting: "Uruchamianie",
  running: "W trakcie",
  stopping: "Zatrzymywanie",
  completed: "Zakończona",
  interrupted: "Przerwana",
  failed: "Błąd",
  attention: "Wymaga uwagi",
  planned: "Zaplanowana",
  passed: "Zaliczona",
  repeat: "Do powtórzenia",
  skipped: "Pominięta",
  queued: "Zlecono",
  accepted: "Przyjęto",
  succeeded: "Potwierdzono",
  rejected: "Odrzucono",
  expired: "Wygasło",
  unknown: "Wynik nieznany",
};
