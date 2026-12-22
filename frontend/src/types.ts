export type User = {
  id: string;
  name: string;
  email: string;
  role: "instructor" | "trainee" | "service";
  nickname?: string;
};
export type Trainee = User & { notes: string; created: number };
export type Section = { id: string; name: string; start: number; end: number };
export type Track = {
  id: string;
  game_id: string;
  name: string;
  layout: string;
  length: number;
  geometry: number[][];
  sections: Section[];
  version: string;
  source: string;
};
export type Conditions = {
  weather: string;
  air_temp: number;
  road_temp: number;
  grip: number;
  rain: number;
  time: string;
};
/** Ustawienia auta wymuszane na czas sesji (opony, tempo zużycia, uszkodzenia, asysty). */
export type CarSettings = {
  tyres: string;
  tyre_wear: number;
  fuel_rate: number;
  damage: number;
  abs: "off" | "factory" | "on";
  tc: "off" | "factory" | "on";
  stability: number;
  auto_clutch: boolean;
  tyre_blankets: boolean;
};
/** Kryterium zaliczenia z liczb (backend/racecoach/targets.py). */
export type Target =
  | { kind: "consistent"; laps: number; ms: number }
  | { kind: "clean"; laps: number }
  | { kind: "time"; ms: number }
  | { kind: "gap"; ms: number }
  | { kind: "offtracks" | "contacts"; max: number };
export type TargetResult = { text: string; value: string; done: boolean };
/** Ćwiczony odcinek toru jako część okrążenia (0–1). */
export type Drill = { name: string; start: number; end: number };
/** Podsumowanie jazdy ze stanowiska razem z kryteriami sesji. */
export type RideResult = {
  laps: number;
  vs: string;
  corners: { corner: number; s: number; loss_ms: number; text: string }[];
  drill: {
    name: string;
    vs_reference: boolean;
    reps: {
      n: number;
      time_ms: number;
      offtrack: boolean;
      score: number | null;
      delta_ms: number | null;
      text: string;
    }[];
  } | null;
  goal: string;
  goal_edited: boolean;
  targets: TargetResult[];
  met: boolean | null;
  race: RaceResult | null;
  note: string;
};
export type Exercise = {
  id: string;
  title: string;
  track_id: string;
  track_name: string;
  car: string;
  conditions: Conditions;
  duration: number;
  mode: string;
  revision: number;
  hardware_profile?: { degrees: number; strength: number } | null;
  car_settings?: CarSettings | null;
  drill?: Drill | null;
  reference?: { attempt_id: string; lap: number } | null;
  archived?: boolean;
  runs?: number;
  successor_id?: string | null;
  /** Kiedy dodano scenariusz i kiedy ostatnio z niego jeżdżono (sekundy od 1970). */
  created?: number | null;
  last_used?: number | null;
};
export type PlanItem = {
  id: string;
  plan_id: string;
  exercise_id: string;
  title: string;
  goal: string;
  criteria: string;
  targets: (Target & { text: string })[];
  mode: string;
  sequence: number;
  scheduled: string | null;
  status: string;
  revision: number;
  /** Uwaga instruktora przy ostatniej zmianie statusu */
  note?: string /** Ile razy i kiedy ostatnio przejechano ten trening (termin w planie się nie zmienia). */;
  rides?: number;
  last_ride?: number | null;
};
export type Plan = {
  id: string;
  trainee_id: string;
  trainee_name: string;
  title: string;
  items: PlanItem[];
};
export type Sample = {
  seq: number;
  t: number;
  lap: number;
  progress: number;
  x: number;
  y: number;
  z: number;
  speed: number;
  throttle: number;
  brake: number;
  steer: number;
  gear: number;
  rpm: number;
  valid: boolean;
};
export type Hardware = {
  connected: boolean;
  firmware?: string;
  degrees?: number;
  strength?: number;
  error?: string;
  max_strength?: number;
  /** Zatrzymanie awaryjne w firmware bazy – bez momentu do skasowania w DD Control. */
  estop?: boolean;
  live?: { position: number; torque: number; clipping: boolean };
  controllers?: { id: number; name: string; axes: number[]; buttons: number }[];
  /** Kierownice, pedały i pady, które widzi gra (DirectInput). */
  game_controllers?: { name: string; product_guid: string }[];
};
/** ABS/TC i wezwanie do boksu w trakcie jazdy (sygnał życia agenta). */
export type AssistResult = {
  state: string;
  action: "off" | "down" | "up";
  before?: number | null;
  after?: number | null;
  reason?: string;
};
export type PitState = {
  status:
    | "none"
    | "called"
    | "pitlane"
    | "service"
    | "stopped"
    | "done"
    | "failed"
    | "cancelled";
  request: null | {
    tyres: string;
    refuel: boolean;
    repair: boolean;
    note: string;
    fuel?: number | null;
    setup?: Record<string, number>;
    auto?: boolean;
    manual_reason?: string;
  };
  reminders: number;
  /** Obsługa skończona – kursant może wyjeżdżać */
  ready?: boolean;
  problem?: string;
  result: null | { tyres: string; compound: string; reason?: string };
};
/** Ustawienie z menu setupu auta podane przez grę (zakres i bieżąca wartość). */
export type SetupItem = {
  name: string;
  label: string;
  min: number;
  max: number;
  step: number;
  value: number;
  mult?: number;
  units?: string;
  items?: string[];
  readonly?: boolean;
};
export type CarLive = {
  setup?: SetupItem[];
  simulated?: boolean;
  fuel?: number | null;
  max_fuel?: number | null;
  focus_lost?: boolean;
  pedal_problem?: string;
  conditions?: { issues: string[] } | null;
  compound: string;
  compounds?: { short: string; name: string }[];
  assists: {
    available: boolean;
    reason: string;
    locked: Partial<Record<"abs" | "tc", string>>;
    values: Record<"abs" | "tc", number | null>;
    expected: Record<"abs" | "tc", number | null>;
    manual: Partial<Record<"abs" | "tc", { value: number; expected: number }>>;
    results: Partial<Record<"abs" | "tc", AssistResult>>;
    busy: "abs" | "tc" | null;
    queued: ("abs" | "tc")[];
    waiting: string;
  };
  pit: PitState;
};
/** Jedna funkcja stanowiska: czy działa, dlaczego nie i co przez to nie zadziała. */
export type ReadinessItem = {
  id: string;
  name: string;
  state: "ok" | "missing" | "outdated" | "error" | "unknown";
  reason: string;
  affects: string;
  install: string;
  version: string;
  note: string;
  scope: "both" | "group";
};
export type Verdict = {
  state: "ready" | "limited" | "not_ready" | "unknown";
  text: string;
};
export type StationMod = {
  sha256: string;
  name: string;
  state: "ok" | "missing" | "outdated" | "unknown";
};
export type Station = {
  /** Tory i auta z magazynu centrali na tym stanowisku. */
  mods?: StationMod[];
  readiness?: {
    individual: Verdict;
    group: Verdict;
    items: ReadinessItem[];
    /** Pakiety, które zainstaluje „Przygotuj stanowisko” */
    missing: string[];
    checked: number | null;
    supported: boolean;
  };
  install?: null | {
    state: "running" | "done" | "failed";
    text: string;
    percent: number | null;
    error: string;
  };
  id: string;
  name: string;
  description?: string;
  token_stored?: boolean;
  /** Limit mocy bazy ustawiony w panelu; null = limit podany przy starcie stanowiska. */
  max_strength?: number | null;
  online: boolean;
  /** Wersja agenta względem centrali ("" = nieznana) */
  version?: "" | "current" | "different";
  simulated: number;
  last_seen: number | null;
  /** Pogoda wybrana dla stanowiska: sam WeatherFX albo wersja z RainFX; null = bez wyboru. */
  weather_choice?: "weatherfx" | "rainfx" | null;
  state: {
    game: string;
    /** Przejazd odtwarzany teraz w grze. */
    replay?: {
      attempt_id: string;
      title: string;
      driver: string;
      cameras?: boolean;
    } | null;
    hardware: Hardware;
    telemetry?: Sample;
    error?: string;
    capabilities?: string[];
    catalog?: string[];
    coach?: import("./coaching").CoachState | null;
    car_live?: CarLive | null;
    voice?: { engine: string; problem: string; microphone?: boolean } | null;
  };
  /** Kursant zalogowany na ekranie stanowiska. */
  session?: {
    trainee_id: string;
    trainee_name: string;
    role: User["role"];
    since: number;
  } | null;
  queue?: QueueEntry[];
  attempt: null | {
    id: string;
    trainee_id: string;
    trainee_name: string;
    run_id: string;
  };
};
export type Scenario = {
  exercise_id: string;
  track_key: string;
  track: Track;
  track_id: string;
  layout: string;
  car: string;
  conditions: Conditions;
  duration: number;
  mode: string;
  race_laps?: number | null;
  collisions?: boolean;
  show_rivals?: boolean;
  quick?: boolean;
  virtual_race?: boolean;
  title?: string;
  ghost?: boolean;
  voice?: boolean;
  grid_start?: boolean;
  auto_start?: boolean;
  pit_time_s?: number;
  qualify_min?: number | null;
  required_stop?: boolean;
};
export type QueueEntry = {
  id: string;
  trainee_id: string;
  trainee_name: string;
  exercise_id: string;
  exercise_title: string;
  created: number;
};
export type RaceStage = "practice" | "qualify" | "race";
export type Penalty = {
  id: string;
  attempt_id: string;
  name: string;
  /** Kontakt: drugi uczestnik zdarzenia. */
  other_id: string | null;
  other_name: string | null;
  kind: "jump_start" | "cut" | "contact" | "no_stop" | "own";
  title: string;
  seconds: number;
  status: "proposed" | "approved" | "rejected";
  lap: number | null;
  reason: string;
};
export type RaceInfo = {
  stage: RaceStage | null;
  penalties: Penalty[];
  /** Są propozycje kar bez decyzji. */
  provisional: boolean;
  qualifying?: {
    attempt_id: string;
    name: string;
    position: number;
    laps: number;
    best_ms: number | null;
    gap_ms: number | null;
  }[];
  qualify_ends?: number | null;
  /** Kary nałożone przez samą grę, które jeszcze trwają. */
  game_penalties?: {
    attempt_id: string;
    name: string;
    type: string;
    param: number;
    /** Czy da się ją zdjąć z panelu (AssettoServer). */
    liftable: boolean;
    title: string;
  }[];
};
export type RaceResult = {
  position: number;
  drivers: number;
  finished: boolean;
  total_ms: number;
  penalty_s: number;
  penalties: {
    id: string;
    title: string;
    seconds: number;
    lap: number | null;
    reason: string;
  }[];
  provisional: boolean;
};
export type Standing = {
  attempt_id: string;
  name: string;
  station: string;
  position: number;
  laps: number;
  distance: number;
  gap_s: number | null;
  best_ms: number | null;
  penalty_s?: number;
  finished: boolean;
};
export type Incident = {
  kind: "offtrack" | "contact_car" | "contact_wall";
  lap_no: number;
  /** Numer okrążenia w telemetrii (od 0) */
  lap: number;
  progress: number;
  x: number;
  z: number;
  speed: number;
  other: string;
  t: number;
};
export type Replay = {
  duration: number;
  tracks: {
    attempt_id: string;
    name: string;
    station: string;
    /** [t, x, z, lap, progress, speed] */
    points: [number, number, number, number, number, number][];
  }[];
  incidents: (Incident & { name: string; at: number })[];
};
export type SessionTemplate = {
  id: string;
  name: string;
  mode: string;
  participants: {
    trainee_id: string;
    station_id: string;
    car_settings?: CarSettings | null;
  }[];
  options: Record<string, unknown>;
};
/** Okrążenie zmierzone przez grę: zaliczone albo najszybsze niezaliczone (z powodem). */
export type LapTimeRow = {
  lap: number;
  lap_no: number;
  time_ms: number;
  reason?: string;
};
export type Attempt = {
  best?: LapTimeRow | null;
  void?: LapTimeRow | null;
  id: string;
  run_id: string;
  trainee_id: string;
  trainee_name: string;
  station_id: string;
  station_name: string;
  plan_item_id: string | null;
  status: string;
  exercise_title: string;
  mode: string;
  created: number;
  sample_count: number;
  scenario: Scenario;
  note: string;
  config: Record<string, unknown>;
  result: { decision?: string };
  /** Przejazd instruktora – można go udostępnić kursantom. */
  by_instructor?: boolean;
  /** Cel na następną jazdę: instruktora albo z podsumowania. */
  next_goal?: string | null;
  /** Czy spełnione są wszystkie kryteria sesji; null = brak kryteriów albo już oceniony. */
  criteria_met?: boolean | null;
};
export type WeatherValues = { rain: number; wetness: number; water: number };
export type WeatherRow = {
  station_id: string | null;
  name: string;
  state: string;
  label: string;
  reason: string;
  sim?: WeatherValues | null;
  read_at?: number | null;
  updated: number;
};
export type WeatherChangeState = {
  change_id: string;
  target: WeatherValues;
  transition: number;
  created: number;
  state: string;
  rows: WeatherRow[];
};
export type Run = {
  id: string;
  mode: string;
  title: string;
  status: string;
  created: number;
  scenario: Scenario;
  weather_control?: boolean;
  weather?: {
    /** Co pokazuje gra; bez odczytu – wartości zlecone */
    current: WeatherValues;
    requested?: WeatherValues;
    confirmed?: boolean;
    readings?: { name: string; sim: WeatherValues }[];
    changes: WeatherChangeState[];
  };
  server?: {
    alive: boolean;
    kind: string;
    rain?: { state: string; error?: string } | null;
  };
  classification?: import("./coaching").ClassRow[];
  race_started?: boolean;
  race?: RaceInfo;
  standings?: Standing[];
  /** Ostatni problem każdego stanowiska (nieudane polecenie z powodem). */
  issues?: { station: string; step: string; status: string; error: string }[];
  participants: {
    id: string;
    status: string;
    station_id: string;
    trainee_id: string;
    trainee_name: string;
    station_name: string;
  }[];
};
export type Command = {
  id: string;
  station_name: string;
  kind: string;
  status: string;
  created: number;
  result: { error?: string; actual?: unknown };
};
export type Lap = {
  lap: number;
  duration: number;
  complete: boolean;
  usable: boolean;
  /** Zaliczone według zasad instruktora */
  counted: boolean;
  outlap: boolean;
  reason: string;
  /** "game" – oficjalny czas z gry (iLastTime), "telemetry" – przybliżony z telemetrii */
  time_source?: "game" | "telemetry";
  samples: number;
  max_gap: number;
};
export type Metrics = {
  duration: number;
  entry_speed: number;
  min_speed: number;
  exit_speed: number;
  brake_start: number | null;
  peak_brake: number;
};
export type SectionResult = Section & {
  current: Metrics;
  reference: Metrics;
  delta: number;
  accumulated: number;
  brake_difference_m: number | null;
};
export type Analysis = {
  track: Track;
  sections: SectionResult[];
  current: Sample[];
  reference: Sample[];
  duration: number;
  reference_duration: number;
  delta: number;
  telemetry_delta?: number;
  time_source?: "game" | "telemetry";
  lap: number;
  reference_lap: number;
  simulated: boolean;
  warnings: string[];
  /** Analiza jednego okrążenia (brak drugiego do porównania). */
  single?: boolean;
  partial?: boolean;
  valid?: boolean;
  outlap?: boolean;
  reason?: string;
  coverage?: [number, number];
  quality: {
    current_samples: number;
    reference_samples: number;
    max_gap: number;
  };
};
export type Data = {
  trainees: Trainee[];
  plans: Plan[];
  stations: Station[];
  exercises: Exercise[];
  tracks: Track[];
  attempts: Attempt[];
  runs: Run[];
  commands: Command[];
  carNames: Record<string, string>;
  /** Auta, które mają zdjęcie w grze na komputerze centrali. */
  carPreviews: CarPreviews;
};

export type CarPreviews = Record<
  string,
  { name: string; brand: string; class: string }
>;
