import { useEffect, useMemo, useState } from "react";
import { Check } from "lucide-react";
import type { FormEvent, ReactNode } from "react";
import { api, post } from "./api";
import { Tip } from "./dialogs";
import type {
  CarSettings,
  Data,
  Drill,
  Exercise,
  SectionResult,
} from "./types";
import { TrackMap } from "./visuals";
import { SearchSelect } from "./picker";
import type { Option } from "./picker";

export { SearchSelect };
export type { Option };

export type ContentCar = {
  id: string;
  name: string;
  brand: string;
  class: string;
  skins: number;
};
export type ContentTrack = {
  id: string;
  layout: string;
  name: string;
  track_name: string;
  length_m: number | null;
  country: string;
  has_ai: boolean;
  has_map: boolean;
  online: boolean;
  track_id: string | null;
};
export type Content = {
  cars: ContentCar[];
  tracks: ContentTrack[];
  weather: { id: string; name: string }[];
};
const weatherNames: Record<string, string> = {
  "1_heavy_fog": "Gęsta mgła",
  "2_light_fog": "Lekka mgła",
  "3_clear": "Bezchmurnie",
  "4_mid_clear": "Prawie bezchmurnie",
  "5_light_clouds": "Lekkie zachmurzenie",
  "6_mid_clouds": "Umiarkowane zachmurzenie",
  "7_heavy_clouds": "Duże zachmurzenie",
};
export const weatherLabel = (id: string, fallback?: string) =>
  weatherNames[id] ?? fallback ?? id;

/** Dane scenariusza z formularza (tworzenie, edycja, szybki przejazd). */
export type ScenarioBody = {
  title: string;
  track_id: string;
  car: string;
  mode: string;
  duration: number;
  hardware_profile: { degrees: number; strength: number } | null;
  car_settings: CarSettings | null;
  drill?: Drill | null;
  conditions: {
    weather: string;
    air_temp: number;
    road_temp: number;
    grip: number;
    rain: number;
    time: string;
  };
};

const assistNames = { off: "wył.", factory: "fabr.", on: "wł." } as const;

/** Krótki opis ustawień auta do listy scenariuszy, np. „opony SM · zużycie opon 300% · ABS wył.”. */
export function carSettingsSummary(s?: CarSettings | null): string {
  if (!s) return "";
  const parts = [
    s.tyres ? `opony ${s.tyres}` : "",
    s.tyre_wear !== 100 ? `zużycie opon ${s.tyre_wear}%` : "",
    s.fuel_rate !== 100 ? `paliwo ${s.fuel_rate}%` : "",
    s.damage !== 100 ? `uszkodzenia ${s.damage}%` : "",
    s.abs !== "factory" ? `ABS ${assistNames[s.abs]}` : "",
    s.tc !== "factory" ? `TC ${assistNames[s.tc]}` : "",
    s.stability ? `stabilizacja ${s.stability}%` : "",
    s.auto_clutch ? "autosprzęgło" : "",
    s.tyre_blankets ? "koce grzewcze" : "",
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : "jak w grze (wymuszone)";
}

export const defaultCarSettings: CarSettings = {
  tyres: "",
  tyre_wear: 100,
  fuel_rate: 100,
  damage: 100,
  abs: "factory",
  tc: "factory",
  stability: 0,
  auto_clutch: false,
  tyre_blankets: false,
};

const assistOptions: [string, string][] = [
  ["factory", "Fabrycznie (jak w aucie)"],
  ["off", "Wyłączone"],
  ["on", "Włączone"],
];

/** Pola ustawień auta – w scenariuszu i jako własne ustawienia kierowcy w sesji. */
export function CarSettingsFields({
  value,
  onChange,
}: {
  value: CarSettings;
  onChange: (value: CarSettings) => void;
}) {
  const set = <K extends keyof CarSettings>(key: K, v: CarSettings[K]) =>
    onChange({ ...value, [key]: v });
  const number = (
    key: "tyre_wear" | "fuel_rate" | "damage" | "stability",
    label: string,
    max: number,
  ) => (
    <label>
      {label}
      <input
        type="number"
        required
        min={0}
        max={max}
        value={value[key]}
        onChange={(e) => set(key, Number(e.target.value))}
      />
    </label>
  );
  const assist = (key: "abs" | "tc", label: string) => (
    <SearchSelect
      label={label}
      value={value[key]}
      onChange={(v) => set(key, v as CarSettings["abs"])}
      options={assistOptions.map(([v, text]) => ({ value: v, label: text }))}
    />
  );
  const toggle = (
    key: "auto_clutch" | "tyre_blankets",
    label: string,
    off: string,
  ) => (
    <SearchSelect
      label={label}
      value={value[key] ? "on" : "off"}
      onChange={(v) => set(key, v === "on")}
      options={[
        { value: "off", label: off },
        { value: "on", label: "Włączone" },
      ]}
    />
  );
  return (
    <div className="form-grid">
      <label>
        Mieszanka opon (skrót, np. SM, S, M, H)
        <input
          maxLength={10}
          pattern="[A-Za-z0-9_+\-]*"
          title="Skrót mieszanki z danych auta (SHORT_NAME), bez spacji i średników"
          placeholder="Dowolna"
          value={value.tyres}
          onChange={(e) => set("tyres", e.target.value.trim())}
        />
      </label>
      {number("tyre_wear", "Tempo zużycia opon (%)", 500)}
      {number("fuel_rate", "Zużycie paliwa (%)", 500)}
      {number("damage", "Uszkodzenia (%)", 100)}
      {assist("abs", "ABS")}
      {assist("tc", "Kontrola trakcji")}
      {number("stability", "Kontrola stabilności (%)", 100)}
      {toggle(
        "auto_clutch",
        "Automatyczne sprzęgło",
        "Wyłączone (bez pedału sprzęgła włączy się samo)",
      )}
      {toggle("tyre_blankets", "Koce grzewcze opon", "Wyłączone (zimne opony)")}
    </div>
  );
}

/** Wybór „bez zmian / wymuś” i pola ustawień auta. */
export function CarSettingsSection({
  value,
  onChange,
  base,
  label = "Ustawienia auta",
  offLabel = "Zostaw ustawienia gry na stanowisku",
  onLabel = "Wymuś opony, zużycie, paliwo, uszkodzenia i asysty",
  hint,
}: {
  value: CarSettings | null;
  onChange: (value: CarSettings | null) => void;
  base?: CarSettings | null;
  label?: string;
  offLabel?: string;
  onLabel?: string;
  hint?: ReactNode;
}) {
  return (
    <>
      <SearchSelect
        label={label}
        value={value ? "on" : "off"}
        onChange={(v) =>
          onChange(v === "on" ? { ...(base ?? defaultCarSettings) } : null)
        }
        options={[
          { value: "off", label: offLabel },
          { value: "on", label: onLabel },
        ]}
      />
      {value && (
        <>
          <CarSettingsFields value={value} onChange={onChange} />
          <p className="muted">
            {hint ??
              "100% = jak w grze. Opony zużywają się w trakcie jazdy – wyższe tempo zużycia szybciej doprowadza je do stanu „zużyte”; gra nie pozwala wyjechać na już zużytych oponach. Mieszankę wymusza serwer w sesji grupowej; w jeździe indywidualnej agent sprawdza ją po starcie, a kursant zmienia ją w garażu. Każdy kierowca może mieć własne ustawienia – ustawia się je przy uczestniku sesji."}
          </p>
        </>
      )}
    </>
  );
}

export function useContent(enabled = true) {
  const [content, setContent] = useState<Content | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!enabled) return;
    api<Content>("/content")
      .then(setContent)
      .catch((e: Error) => setError(e.message));
  }, [enabled]);
  return { content, error };
}

export const carOptions = (cars: ContentCar[]): Option[] =>
  cars.map((c) => ({
    value: c.id,
    label: c.name,
    detail: [c.brand, c.class, c.id].filter(Boolean).join(" · "),
    car: c.id,
  }));

function trackDetail(t: ContentTrack) {
  const map = t.track_id
    ? "mapa w systemie"
    : t.has_ai
      ? "mapa pobierze się sama"
      : "niedostępny – tor nie ma zapisanej linii jazdy";
  return [
    t.country,
    t.length_m ? `${(t.length_m / 1000).toFixed(2)} km` : "",
    map,
  ]
    .filter(Boolean)
    .join(" · ");
}

/** Kreator scenariusza: auto, tor z wariantem i pogoda wybierane z gry stanowisk.
 *
 * `initial` - edycja istniejącego scenariusza; `quick` - szybki przejazd (bez nazwy, trybu i profilu DD,
 * a `extra` dokłada uczestników sesji).
 */
/** Wyższe temperatury gra po cichu obcina (backend: TEMP_MAX_C). */
const TEMP_MAX = 36;

/** Ćwiczenie jednego zakrętu: gotowa sekcja toru albo własny odcinek zaznaczony na mapie. */
function DrillSection({
  value,
  onChange,
  track,
}: {
  value: Drill | null;
  onChange: (v: Drill | null) => void;
  track?: Data["tracks"][number];
}) {
  const sections = track?.sections ?? [];
  const same = (s: Drill) =>
    s.name === value?.name && s.start === value.start && s.end === value.end;
  const picked = value ? sections.findIndex(same) : -1;
  const percent = (key: "start" | "end", label: string) => (
    <label>
      {label}
      <input
        type="number"
        required
        min={0}
        max={100}
        step={0.1}
        value={
          Number.isNaN(value![key]) ? "" : Math.round(value![key] * 1000) / 10
        }
        onChange={(e) =>
          onChange({ ...value!, [key]: e.target.valueAsNumber / 100 })
        }
      />
    </label>
  );
  return (
    <>
      <SearchSelect
        label={
          <>
            <span>
              Co ćwiczymy{" "}
              <Tip>
                Przy jednym zakręcie auto po każdej próbie samo wraca przed
                niego, a kursant dostaje ocenę od 1 do 5. Gdy gra nie pozwoli
                cofnąć auta, jedzie się całe okrążenia, a oceniany jest tylko
                ten odcinek. Działa w jeździe indywidualnej.
              </Tip>
            </span>
          </>
        }
        value={!value ? "" : picked >= 0 ? String(picked) : "own"}
        onChange={(v) =>
          onChange(
            v === ""
              ? null
              : v === "own"
                ? { name: "Zakręt", start: 0.1, end: 0.2 }
                : {
                    name: sections[Number(v)].name,
                    start: sections[Number(v)].start,
                    end: sections[Number(v)].end,
                  },
          )
        }
        options={[
          { value: "", label: "Całe okrążenia" },
          ...sections.flatMap((s, i) =>
            s.end - s.start <= 0.6
              ? [{ value: String(i), label: `Odcinek: ${s.name}` }]
              : [],
          ),
          { value: "own", label: "Własny odcinek (jeden zakręt)" },
        ]}
      />
      {value && picked < 0 && (
        <div className="form-grid">
          <label>
            Nazwa odcinka
            <input
              required
              maxLength={100}
              value={value.name}
              onChange={(e) => onChange({ ...value, name: e.target.value })}
            />
          </label>
          {percent("start", "Początek (% okrążenia)")}
          {percent("end", "Koniec (% okrążenia)")}
        </div>
      )}
      {value &&
        (track ? (
          <TrackMap
            track={track}
            compact
            className="drill-map"
            selected="drill"
            caption={`Ćwiczony odcinek: ${value.name}`}
            sections={
              value.end > value.start
                ? [
                    {
                      id: "drill",
                      ...value,
                      current_time: 0,
                      reference_time: 0,
                      delta: -1,
                    } as unknown as SectionResult,
                  ]
                : []
            }
          />
        ) : (
          <p className="muted">
            Mapa toru pojawi się po zapisaniu scenariusza. Wtedy najłatwiej
            poprawić granice odcinka.
          </p>
        ))}
    </>
  );
}

export function ExerciseForm({
  data,
  onSubmit,
  onClose,
  initial,
  quick = false,
  extra,
  submitLabel,
  note,
  rainBlocked = "",
  rainNote = "",
}: {
  data: Data;
  onSubmit: (body: ScenarioBody) => Promise<unknown>;
  onClose: () => void;
  initial?: Exercise;
  quick?: boolean;
  extra?: ReactNode;
  submitLabel?: string;
  note?: ReactNode;
  /** Powód, dla którego wybrane stanowisko nie pokaże deszczu (pusty = pokaże). */
  rainBlocked?: string;
  /** Deszcz działa, ale z ograniczeniem. */
  rainNote?: string;
}) {
  const { content, error: loadError } = useContent();
  const [v, setV] = useState({
    title: initial?.title ?? "",
    car: initial?.car ?? "",
    track: initial ? `track:${initial.track_id}` : "",
    weather: initial?.conditions.weather ?? "3_clear",
    time: initial?.conditions.time ?? "13:00",
    duration: String(initial?.duration ?? (quick ? 20 : 15)),
    air_temp: String(Math.min(TEMP_MAX, initial?.conditions.air_temp ?? 22)),
    road_temp: String(Math.min(TEMP_MAX, initial?.conditions.road_temp ?? 29)),
    grip: String(Math.round((initial?.conditions.grip ?? 1) * 100)),
    rain: String(Math.round((initial?.conditions.rain ?? 0) * 100)),
    mode: initial?.mode ?? "either",
    profile: initial?.hardware_profile ? "on" : "off",
    degrees: String(initial?.hardware_profile?.degrees ?? 900),
    strength: String(initial?.hardware_profile?.strength ?? 15),
  });
  const [car, setCar] = useState<CarSettings | null>(
    initial?.car_settings ?? null,
  );
  const [drill, setDrill] = useState<Drill | null>(initial?.drill ?? null);
  // Przy edycji tor jest znany po identyfikatorze; po wczytaniu katalogu gry wybieramy jego wpis z listy.
  useEffect(() => {
    if (!initial || !content) return;
    const game = content.tracks.find((t) => t.track_id === initial.track_id);
    if (game)
      setV((old) =>
        old.track === `track:${initial.track_id}`
          ? { ...old, track: `game:${game.id}|${game.layout}` }
          : old,
      );
  }, [content, initial]);
  const [titleTouched, setTitleTouched] = useState(!!initial),
    [busy, setBusy] = useState(""),
    [error, setError] = useState("");
  const set = (key: keyof typeof v, value: string) =>
    setV((old) => ({ ...old, [key]: value }));
  const fromGame = !!content && content.tracks.length > 0;
  const trackOptions: Option[] = useMemo(() => {
    if (!content) return [];
    const options: Option[] = content.tracks.map((t) => ({
      value: `game:${t.id}|${t.layout}`,
      label: t.name,
      detail: trackDetail(t),
      disabled: !t.track_id && !t.has_ai,
    }));
    const known = new Set(content.tracks.map((t) => t.track_id));
    for (const t of data.tracks.filter((t) => t.source !== "demo" || !fromGame))
      if (!known.has(t.id))
        options.push({
          value: `track:${t.id}`,
          label: t.name,
          detail: `${t.layout || "pełna pętla"} · zaimportowany · ${t.version}`,
        });
    return options;
  }, [content, data.tracks, fromGame]);
  const cars = content?.cars ?? [];
  // Bez katalogu z gry: auta znane z nazw i dotychczasowych scenariuszy.
  const knownCars = useMemo(
    () =>
      Array.from(
        new Set([
          ...Object.keys(data.carNames),
          ...data.exercises.map((e) => e.car),
        ]),
      )
        .filter(Boolean)
        .sort((a, b) =>
          (data.carNames[a] ?? a).localeCompare(data.carNames[b] ?? b, "pl"),
        )
        .map((id) => ({
          value: id,
          label: data.carNames[id] ?? id,
          detail: data.carNames[id] ? id : undefined,
          car: id,
        })),
    [data.carNames, data.exercises],
  );
  const weather = (
    content?.weather.length
      ? content.weather
      : Object.keys(weatherNames).map((id) => ({ id, name: id }))
  ).map((w) => ({
    value: w.id,
    label: weatherLabel(w.id, w.name),
    detail: w.id,
  }));
  const pickedTrack = trackOptions.find((o) => o.value === v.track);
  const pickedCar = cars.find((c) => c.id === v.car);
  // Stanowisko bez deszczu: pole jest zablokowane, więc liczy się jak 0%.
  const rain = rainBlocked ? 0 : Number(v.rain);
  const suggested = [
    pickedTrack?.label,
    pickedCar?.name ?? v.car,
    rain > 0 ? "deszcz" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const title = titleTouched ? v.title : suggested;

  async function save(e: FormEvent) {
    e.preventDefault();
    setError("");
    if (!v.track) return setError("Wybierz tor.");
    if (!v.car) return setError("Wybierz samochód.");
    if (!quick && title.trim().length < 2)
      return setError("Podaj nazwę scenariusza.");
    try {
      let trackId = "";
      if (v.track.startsWith("track:")) trackId = v.track.slice(6);
      else {
        const [id, layout] = v.track.slice(5).split("|");
        const known = content?.tracks.find(
          (t) => t.id === id && t.layout === layout,
        )?.track_id;
        if (known) trackId = known;
        else {
          setBusy("Pobieranie mapy toru ze stanowiska…");
          trackId = (
            await post<{ id: string }>("/content/tracks", {
              track: id,
              layout,
            })
          ).id;
        }
      }
      setBusy(quick ? "Zlecanie przygotowania…" : "Zapisywanie…");
      await onSubmit({
        title: title.trim(),
        track_id: trackId,
        car: v.car,
        mode: drill ? "individual" : v.mode,
        duration: Number(v.duration),
        hardware_profile:
          v.profile === "on"
            ? { degrees: Number(v.degrees), strength: Number(v.strength) }
            : null,
        car_settings: car,
        ...(quick ? {} : { drill }),
        conditions: {
          weather: v.weather,
          air_temp: Number(v.air_temp),
          road_temp: Number(v.road_temp),
          grip: Number(v.grip) / 100,
          rain: rain / 100,
          time: v.time,
        },
      });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  }
  const num = (
    key: keyof typeof v,
    label: string,
    min: number,
    max: number,
    type = "number",
    tip?: string,
  ) => (
    <label>
      <span>
        {label} {tip && <Tip>{tip}</Tip>}
      </span>
      <input
        type={type}
        min={type === "number" ? min : type === "time" ? "08:00" : undefined}
        max={type === "number" ? max : type === "time" ? "18:00" : undefined}
        required
        disabled={key === "rain" && !!rainBlocked}
        value={key === "rain" && rainBlocked ? "0" : v[key]}
        onChange={(e) => set(key, e.target.value)}
      />
    </label>
  );
  return (
    <form onSubmit={save}>
      {loadError && <div className="notice warning">{loadError}</div>}
      {content && !fromGame && (
        <div className="notice">
          Żadne stanowisko nie przesłało jeszcze listy aut i torów z gry.
          Uruchom agenta na stanowisku albo wybierz tor zaimportowany ręcznie.
        </div>
      )}
      <SearchSelect
        label="Tor i wariant"
        value={v.track}
        options={trackOptions}
        onChange={(value) => {
          set("track", value);
          setDrill(null); // odcinek należy do toru
        }}
        placeholder={content ? "Wybierz tor…" : "Wczytywanie torów…"}
      />
      {fromGame ? (
        <SearchSelect
          key="car"
          label="Samochód"
          value={v.car}
          options={carOptions(cars)}
          onChange={(value) => set("car", value)}
          placeholder="Wybierz samochód…"
        />
      ) : (
        <SearchSelect
          key="car-id"
          label="Samochód"
          required
          value={v.car}
          options={knownCars}
          onChange={(value) => set("car", value)}
          placeholder="Wybierz albo wpisz identyfikator auta…"
          custom="Użyj identyfikatora"
          emptyText="Wpisz identyfikator auta z gry, np. abarth500"
          hint="Stanowisko nie przysłało listy aut. Wybierz auto z gry na serwerze albo wpisz nazwę jego folderu."
        />
      )}
      {!quick && (
        <label>
          Nazwa scenariusza
          <input
            required
            minLength={2}
            maxLength={150}
            value={title}
            placeholder="Uzupełni się po wyborze toru i auta"
            onChange={(e) => {
              setTitleTouched(true);
              set("title", e.target.value);
            }}
          />
        </label>
      )}
      <div className="form-grid">
        <SearchSelect
          label="Niebo (pakiet pogody z gry)"
          value={v.weather}
          options={weather}
          onChange={(value) => set("weather", value)}
        />
        {num(
          "rain",
          "Deszcz na starcie (%)",
          0,
          100,
          "number",
          rainBlocked ||
            "Pełny deszcz (krople, mokry tor) pokażą stanowiska z RainFX. Z samym WeatherFX zmieni się tylko niebo.",
        )}
        {num(
          "time",
          "Pora dnia",
          0,
          0,
          "time",
          "Od 08:00 do 18:00 – w innych godzinach gra nie uruchomi jazdy.",
        )}
        {num("duration", "Długość sesji (min)", 1, 180)}
        {num("air_temp", "Temperatura powietrza (°C)", 0, TEMP_MAX)}
        {num(
          "road_temp",
          "Temperatura toru (°C)",
          0,
          TEMP_MAX,
          "number",
          "Cieplejszy asfalt szybciej rozgrzewa opony. Gra ustawia od 0 do 36°C.",
        )}
        {num(
          "grip",
          "Przyczepność (%)",
          50,
          100,
          "number",
          "100% to nagumowany, czysty tor. Niższa wartość uczy delikatności.",
        )}
        {!quick && (
          <SearchSelect
            label={"Tryb"}
            value={drill ? "individual" : v.mode}
            onChange={(m) => set("mode", m)}
            options={[
              { value: "either", label: "Indywidualny i grupowy" },
              { value: "individual", label: "Indywidualny" },
              { value: "multiplayer", label: "Grupowy" },
            ]}
            disabled={!!drill}
          />
        )}
      </div>
      {rainBlocked && (
        <p className="muted">Deszcz wyłączony – {rainBlocked}.</p>
      )}
      {!rainBlocked && rainNote && rain > 0 && (
        <p className="muted">{rainNote}.</p>
      )}
      {!quick && (
        <DrillSection
          value={drill}
          onChange={setDrill}
          track={data.tracks.find(
            (t) =>
              `track:${t.id}` === v.track ||
              `game:${t.game_id}|${t.layout}` === v.track,
          )}
        />
      )}
      {!quick && (
        <SearchSelect
          label={
            <>
              <span>
                Siła i kąt kierownicy{" "}
                <Tip>
                  Zwykle każdy jeździ na swoich ustawieniach. Wymuś je tylko
                  wtedy, gdy wszyscy mają ćwiczyć na identycznej kierownicy.
                </Tip>
              </span>
            </>
          }
          value={v.profile}
          onChange={(p) => set("profile", p)}
          options={[
            { value: "off", label: "Jak ustawił kursant lub stanowisko" },
            { value: "on", label: "Takie same dla wszystkich" },
          ]}
        />
      )}
      {!quick && v.profile === "on" && (
        <div className="form-grid">
          {num("degrees", "Zakres obrotu (°)", 180, 1440)}
          {num("strength", "Siła (%)", 0, 100)}
        </div>
      )}
      <CarSettingsSection value={car} onChange={setCar} />
      {note}
      {extra}
      {error && (
        <div className="notice error" role="alert">
          {error}
        </div>
      )}
      <div className="dialog-actions">
        <button type="button" className="button secondary" onClick={onClose}>
          Anuluj
        </button>
        <button className="button" disabled={!!busy}>
          {busy || submitLabel || "Zapisz scenariusz"}
          <Check size={15} />
        </button>
      </div>
    </form>
  );
}
