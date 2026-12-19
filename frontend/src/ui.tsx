/** Wspólne elementy panelu: typy nawigacji, nazwy, przyciski, nagłówki i okna dialogowe. */
import { createContext, useContext, useEffect, useId, useRef } from "react";
import type { ReactNode } from "react";
import {
  Activity,
  ClipboardList,
  Flag,
  LayoutDashboard,
  Monitor,
  Settings,
  Target,
  Timer,
  Trophy,
  Gamepad2,
  Users,
  X,
} from "lucide-react";
import { statusNames } from "./api";
import type { Data, Station, WeatherValues } from "./types";

export type Page =
  | "overview"
  | "stations"
  | "trainees"
  | "plans"
  | "exercises"
  | "attempts"
  | "analysis"
  | "rankings"
  | "controls"
  | "settings";

export type Modal = {
  kind:
    | "trainee"
    | "plan"
    | "item"
    | "exercise"
    | "run"
    | "quick"
    | "profile"
    | "pair"
    | "import"
    | "review"
    | "weather"
    | "message";
  id?: string;
  /** Edycja istniejącego planu albo pozycji planu zamiast tworzenia nowej. */
  edit?: string;
};

/** Niezaczęta pozycja planu, którą instruktor może przenieść na nowszą wersję scenariusza. */
export type OpenItem = {
  id: string;
  title: string;
  status: string;
  sequence: number;
  plan_title: string;
  trainee_name: string;
};

export type Migration = { from: string; to: string; items: OpenItem[] };

export const empty: Data = {
  trainees: [],
  plans: [],
  stations: [],
  exercises: [],
  tracks: [],
  attempts: [],
  runs: [],
  commands: [],
  carNames: {},
};

export const navigation = [
  { id: "overview", name: "Przegląd", icon: LayoutDashboard },
  { id: "stations", name: "Stanowiska", icon: Monitor },
  { id: "trainees", name: "Kursanci", icon: Users },
  { id: "plans", name: "Plany szkolenia", icon: ClipboardList },
  { id: "exercises", name: "Scenariusze", icon: Flag },
  { id: "attempts", name: "Przejazdy", icon: Timer },
  { id: "analysis", name: "Analiza przejazdu", icon: Activity },
  { id: "rankings", name: "Rankingi", icon: Trophy },
  { id: "controls", name: "Sterowanie i sprzęt", icon: Gamepad2 },
  { id: "settings", name: "Integracje i dziennik", icon: Settings },
] as const;

export const modeName = (value: string) =>
  value === "individual"
    ? "Indywidualna"
    : value === "multiplayer"
      ? "Grupowa"
      : "Oba tryby";

export const weatherNames: Record<string, string> = {
  "1_heavy_fog": "Gęsta mgła",
  "2_light_fog": "Lekka mgła",
  "3_clear": "Bezchmurnie",
  "4_mid_clear": "Prawie bezchmurnie",
  "5_light_clouds": "Lekkie zachmurzenie",
  "6_mid_clouds": "Umiarkowane zachmurzenie",
  "7_heavy_clouds": "Duże zachmurzenie",
};

/** Czytelna nazwa pakietu pogody AC (np. 3_clear → Bezchmurnie). */
export const weatherName = (id: string) =>
  weatherNames[id] ??
  (id
    .replace(/^(sol|pure)_?\d*_?/i, "")
    .replace(/_/g, " ")
    .trim() ||
    id);

export function Badge({ status, label }: { status: string; label?: string }) {
  return (
    <span className={`badge badge-${status}`}>
      <i />
      {label || statusNames[status] || status}
    </span>
  );
}

export function Initials({ name }: { name: string }) {
  return (
    <span className="avatar">
      {name
        .split(" ")
        .slice(0, 2)
        .map((x) => x[0])
        .join("")}
    </span>
  );
}

export function Empty({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <Target size={30} />
      <h3>{title}</h3>
      <p>{children}</p>
    </div>
  );
}

export function Button({
  children,
  onClick,
  secondary = false,
  disabled = false,
}: {
  children: ReactNode;
  onClick: () => void;
  secondary?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      className={secondary ? "button secondary" : "button"}
      disabled={disabled}
      onClick={onClick}
    >
      {children}
    </button>
  );
}

/** Czy strona jest pokazywana w próbnym nowym wyglądzie (newlook.tsx). */
export const LookContext = createContext(false);

export function PageIntro({
  eyebrow,
  title,
  short,
  description,
  children,
}: {
  eyebrow: string;
  title: string;
  /** Krótki nagłówek nowego wyglądu: bez nadtytułu i opisu. */
  short?: string;
  description: string;
  children?: ReactNode;
}) {
  const look = useContext(LookContext);
  if (look && short)
    return (
      <div className="page-intro">
        <h1>{short}</h1>
        <div className="intro-actions">{children}</div>
      </div>
    );
  return (
    <div className="page-intro">
      <div>
        <div className="eyebrow">{eyebrow}</div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      <div className="intro-actions">{children}</div>
    </div>
  );
}

/** Czy gra na stanowisku pokaże deszcz (publiczny Custom Shaders Patch go nie ma). */
export const canRain = (station: Station) =>
  !!station.simulated || !!station.state.capabilities?.includes("weather.rain");
export const NO_RAIN =
  "to stanowisko nie obsługuje deszczu (w grze brakuje modułu RainFX)";

export const weatherText = (v?: WeatherValues | null) =>
  v
    ? `deszcz ${Math.round(v.rain * 100)}% · mokrość ${Math.round(v.wetness * 100)}% · woda ${Math.round(v.water * 100)}%`
    : "—";

export const changeLabels: Record<string, string> = {
  applied: "potwierdzona w grze",
  transitioning: "w trakcie",
  partial: "częściowo potwierdzona",
  uncertain: "niepewna",
  failed: "nieudana",
};

export function Dialog({
  title,
  subtitle,
  children,
  onClose,
}: {
  title: string;
  subtitle?: string;
  children: ReactNode;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    ref.current?.showModal();
    return () => ref.current?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className="dialog"
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose();
      }}
    >
      <div className="dialog-heading">
        <div>
          <h2 id={titleId}>{title}</h2>
          {subtitle && <p>{subtitle}</p>}
        </div>
        <button
          className="icon-button"
          aria-label="Zamknij okno"
          onClick={onClose}
        >
          <X size={20} />
        </button>
      </div>
      <div className="dialog-body">{children}</div>
    </dialog>
  );
}
