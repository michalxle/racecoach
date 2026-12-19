/** Sterowanie Assetto Corsa: osie, przyciski i siła zwrotna jak w Content Managerze.
 *  Instruktor edytuje profil stanowiska (sprzęt), kursant – swoje ustawienia nakładane na profil stanowiska. */
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  Activity,
  ArrowLeftRight,
  Download,
  Gamepad2,
  Keyboard,
  RefreshCw,
  Save,
  X,
} from "lucide-react";
import { api, post } from "./api";
import {
  assign,
  AXES,
  BUTTONS,
  SESSION_BUTTONS,
  duplicates,
  GEARS,
  gearName,
  sameBinding,
} from "./bindings";
import type { Sections, Use } from "./bindings";
import { confirmDialog } from "./dialogs";
import { PedalPreview } from "./pedalpreview";
import type { Data } from "./types";
import { WheelBase } from "./wheelbase";
import type { Wheel } from "./wheelbase";
import { WheelGate } from "./wheelaccess";
import { Button, Empty, PageIntro } from "./ui";

type Device = { name: string; product_guid: string };
type Profile = { devices: Device[]; sections: Sections; wheel?: Wheel };
type StationItem = {
  id: string;
  name: string;
  online: boolean;
  simulated: boolean;
  controllers: Device[] | null;
};
type LiveDevice = Device & {
  state: { axes: number[]; buttons: number[] } | null;
};

const AXIS_NAMES = ["X", "Y", "Z", "RX", "RY", "RZ", "suwak 1", "suwak 2"];

/** Pola liczbowe: wartość w pliku (AC) ↔ wartość w panelu (percent = ×100). */
type Field = {
  section: string;
  key: string;
  label: string;
  percent?: boolean;
  min: number;
  max: number;
  step: number;
  def: number;
  hint?: string;
};
const STEER_FIELDS: Field[] = [
  {
    section: "STEER",
    key: "LOCK",
    label: "Kąt obrotu kierownicy (°)",
    min: 40,
    max: 1440,
    step: 10,
    def: 900,
  },
  {
    section: "STEER",
    key: "SCALE",
    label: "Czułość skrętu (%)",
    percent: true,
    min: 0,
    max: 100,
    step: 1,
    def: 1,
  },
  {
    section: "STEER",
    key: "STEER_GAMMA",
    label: "Gamma skrętu",
    min: 0.2,
    max: 4,
    step: 0.05,
    def: 1,
  },
  {
    section: "STEER",
    key: "STEER_FILTER",
    label: "Wygładzanie skrętu (%)",
    percent: true,
    min: 0,
    max: 100,
    step: 1,
    def: 0,
  },
  {
    section: "STEER",
    key: "SPEED_SENSITIVITY",
    label: "Czułość zależna od prędkości (%)",
    percent: true,
    min: 0,
    max: 100,
    step: 1,
    def: 0,
  },
  {
    section: "STEER",
    key: "DEBOUNCING_MS",
    label: "Opóźnienie przycisków (ms)",
    min: 0,
    max: 500,
    step: 5,
    def: 50,
  },
];
const FFB_FIELDS: Field[] = [
  {
    section: "STEER",
    key: "FF_GAIN",
    label: "Siła FFB (%)",
    percent: true,
    min: 0,
    max: 300,
    step: 1,
    def: 1,
    hint: "ujemna wartość w pliku = odwrócone FFB",
  },
  {
    section: "STEER",
    key: "FILTER_FF",
    label: "Filtr FFB (%)",
    percent: true,
    min: 0,
    max: 99,
    step: 1,
    def: 0,
  },
  {
    section: "FF_TWEAKS",
    key: "MIN_FF",
    label: "Minimalna siła (%)",
    percent: true,
    min: 0,
    max: 50,
    step: 1,
    def: 0.05,
  },
  {
    section: "FF_TWEAKS",
    key: "CENTER_BOOST_GAIN",
    label: "Wzmocnienie przy środku (%)",
    percent: true,
    min: 0,
    max: 2000,
    step: 1,
    def: 0,
  },
  {
    section: "FF_TWEAKS",
    key: "CENTER_BOOST_RANGE",
    label: "Zakres wzmocnienia (%)",
    percent: true,
    min: 0,
    max: 2000,
    step: 1,
    def: 0.1,
  },
  {
    section: "FF_ENHANCEMENT",
    key: "CURBS",
    label: "Tarki (%)",
    percent: true,
    min: 0,
    max: 2000,
    step: 1,
    def: 0.4,
  },
  {
    section: "FF_ENHANCEMENT",
    key: "ROAD",
    label: "Nawierzchnia (%)",
    percent: true,
    min: 0,
    max: 2000,
    step: 1,
    def: 0.5,
  },
  {
    section: "FF_ENHANCEMENT",
    key: "SLIPS",
    label: "Poślizgi (%)",
    percent: true,
    min: 0,
    max: 2000,
    step: 1,
    def: 0,
  },
  {
    section: "FF_ENHANCEMENT",
    key: "ABS",
    label: "ABS (%)",
    percent: true,
    min: 0,
    max: 2000,
    step: 1,
    def: 0.25,
  },
  {
    section: "FF_SKIP_STEPS",
    key: "VALUE",
    label: "Pomijanie kroków FFB",
    min: 0,
    max: 1000,
    step: 1,
    def: 0,
  },
];
const PEDAL_FIELDS = (s: string): Field[] => [
  {
    section: s,
    key: "MIN",
    label: "Początek zakresu (%)",
    min: 0,
    max: 100,
    step: 1,
    def: -1,
  },
  {
    section: s,
    key: "MAX",
    label: "Koniec zakresu (%)",
    min: 0,
    max: 100,
    step: 1,
    def: 1,
  },
  {
    section: s,
    key: "GAMMA",
    label: "Gamma",
    min: 0.2,
    max: 20,
    step: 0.05,
    def: 1,
  },
];

/** MIN/MAX pedałów w pliku: −1..1, w panelu: 0..100 % (jak w Content Managerze). */
const isRange = (f: Field) => f.key === "MIN" || f.key === "MAX";
function toPanel(f: Field, raw: string | undefined) {
  const v = raw == null || raw === "" ? f.def : Number(raw);
  if (!Number.isFinite(v)) return "";
  if (isRange(f)) return String(Math.round(v * 50 + 50));
  return String(f.percent ? Math.round(v * 1000) / 10 : v);
}
function toFile(f: Field, shown: string) {
  const v = Number(shown);
  if (!Number.isFinite(v)) return undefined;
  if (isRange(f)) return String(Math.round((v / 50 - 1) * 1000) / 1000);
  return String(f.percent ? Math.round(v * 10) / 1000 : v);
}

function merge(base: Profile | null, extra: Profile | null): Profile {
  const sections: Sections = {};
  for (const [n, v] of Object.entries(base?.sections ?? {}))
    sections[n] = { ...v };
  for (const [n, v] of Object.entries(extra?.sections ?? {}))
    sections[n] = { ...(sections[n] ?? {}), ...v };
  const devices = [...(base?.devices ?? [])];
  for (const d of extra?.devices ?? [])
    if (!devices.some((x) => x.product_guid === d.product_guid))
      devices.push(d);
  return { devices, sections };
}

async function runCommand(path: string, body: unknown = {}) {
  const { command_id } = await post<{ command_id: string }>(path, body);
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 500));
    const state = await api<{
      status: string;
      result: Record<string, unknown>;
    }>(`/commands/${command_id}`);
    if (state.status === "succeeded") return state.result;
    if (["failed", "rejected", "unknown", "expired"].includes(state.status))
      throw new Error(
        String(state.result?.error ?? "Stanowisko nie wykonało polecenia"),
      );
  }
  throw new Error("Stanowisko nie odpowiedziało – sprawdź, czy agent działa");
}

const BUTTON_GROUPS: [string, string, [string, string][]][] = [
  ["Przyciski", "", BUTTONS],
  [
    "Pauza i sesja",
    "Zakończenie jazdy zatrzymuje grę i pyta o potwierdzenie: drugie naciśnięcie kończy, pauza wraca do jazdy. W sesji grupowej pauzuje i kończy instruktor. Potrzebny jest Custom Shaders Patch.",
    SESSION_BUTTONS,
  ],
];

export function ControlsPage({
  data,
  privileged,
  selfId,
  notify,
  onDirty,
  screen,
}: {
  data: Data;
  privileged: boolean;
  selfId: string;
  notify: (text: string, error?: boolean) => void;
  onDirty: (dirty: boolean) => void;
  /** Ekran stanowiska: sterowanie w grze tego stanowiska bez logowania, a własne i baza DD po zalogowaniu. */
  screen?: { user: { id: string; name: string } | null; login: ReactNode };
}) {
  // Sterowanie w grze na stanowisku jest otwarte; tylko baza DD czeka na zgodę instruktora.
  const choosing = privileged || !!screen;
  const [hardware, setHardware] = useState(false);
  const [stations, setStations] = useState<StationItem[]>([]);
  const [stationId, setStationId] = useState("");
  const [mode, setMode] = useState<"station" | "trainee">(
    choosing ? "station" : "trainee",
  );
  const [traineeId, setTraineeId] = useState(
    screen ? (screen.user?.id ?? "") : privileged ? "" : selfId,
  );
  const [base, setBase] = useState<Profile | null>(null);
  const [own, setOwn] = useState<Profile>({ devices: [], sections: {} });
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState("");
  const [live, setLive] = useState<LiveDevice[] | null>(null);
  const [preview, setPreview] = useState(false);

  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  useEffect(() => {
    // Stanowisko może zostać włączone już po otwarciu strony, więc stan odświeżamy na bieżąco.
    const load = () =>
      api<StationItem[]>("/controls/stations")
        .then((rows) => {
          const real = rows.filter((r) => !r.simulated);
          setStations(real);
          setStationId((current) => current || real[0]?.id || "");
        })
        .catch(() => {});
    void load();
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, []);
  // Zmiana stanowiska lub kursanta wczytuje inny profil – najpierw pytamy o niezapisane zmiany.
  const leave = (change: () => void) => {
    if (!dirty) return change();
    void confirmDialog({
      title: "Porzucić zmiany?",
      text: "Zmian sterowania jeszcze nie zapisano.",
      confirm: "Porzuć zmiany",
      danger: true,
    }).then((yes) => yes && change());
  };
  useEffect(() => {
    if (!stationId) return setBase(null);
    api<{ profile: Profile | null }>(
      `/stations/${encodeURIComponent(stationId)}/controls`,
    )
      .then((r) => {
        setBase(r.profile);
        if (mode === "station")
          setOwn(r.profile ?? { devices: [], sections: {} });
        setDirty(false);
      })
      .catch(() => setBase(null));
    setLive(null);
    setPreview(false);
  }, [stationId, mode]);
  useEffect(() => {
    if (mode !== "trainee" || !traineeId) return;
    api<{ overrides: Profile | null }>(
      `/trainees/${encodeURIComponent(traineeId)}/controls`,
    )
      .then((r) => {
        setOwn(r.overrides ?? { devices: [], sections: {} });
        setDirty(false);
      })
      .catch(() => setOwn({ devices: [], sections: {} }));
  }, [mode, traineeId]);

  const shown = useMemo(
    () => (mode === "station" ? own : merge(base, own)),
    [mode, own, base],
  );
  const latest = useRef(shown);
  latest.current = shown;
  const deviceName = (guid?: string) =>
    shown.devices.find((d) => d.product_guid === guid)?.name ??
    (guid ? "urządzenie spoza profilu" : "");

  function set(
    section: string,
    values: Record<string, string | undefined>,
    device?: Device,
  ) {
    setOwn((p) => {
      const sections = {
        ...p.sections,
        [section]: { ...(p.sections[section] ?? {}) },
      };
      for (const [k, v] of Object.entries(values)) {
        if (v === undefined) delete sections[section][k];
        else sections[section][k] = v;
      }
      const devices =
        device && !p.devices.some((d) => d.product_guid === device.product_guid)
          ? [...p.devices, device]
          : p.devices;
      return { ...p, devices, sections };
    });
    setDirty(true);
  }

  /** Przypisanie przycisku, klawisza albo osi. Zajęte można tylko przenieść – jedna rzecz ma jedną funkcję. */
  async function bind(
    section: string,
    label: string,
    values: Record<string, string>,
    device?: Device,
  ) {
    const { sections, others } = assign(
      latest.current.sections,
      section,
      values,
    );
    if (others.length) {
      const names = others.map((o) => `„${o.label}”`).join(", ");
      const what = describe(others[0], sections);
      const move = await confirmDialog({
        title: `${what} jest już w użyciu`,
        text: `Przypisano do: ${names}. Jedno przypisanie może mieć tylko jedną funkcję.`,
        confirm: `Przenieś na „${label}”`,
      });
      if (!move) return;
      for (const o of others) set(o.section, { [o.field]: "-1" });
    }
    const old = latest.current.sections[section] ?? {};
    const changed = Object.fromEntries(
      Object.entries(sections[section]).filter(([k, v]) => old[k] !== v),
    );
    set(section, { ...changed, ...values }, device);
  }
  const describe = (u: Use, sections: Sections) => {
    const s = sections[u.section];
    if (u.kind === "key") return `Klawisz ${keyName(s.KEY)}`;
    if (u.kind === "axis") return `Oś ${AXIS_NAMES[Number(s.AXLE)] ?? s.AXLE}`;
    return `Przycisk ${Number(s[u.field]) + 1}`;
  };

  async function capture(
    kind: "button" | "axis" | "pedal",
    apply: (r: Record<string, unknown>) => void,
  ) {
    if (!stationId)
      return notify("Wybierz stanowisko, przy którym siedzisz", true);
    setBusy(
      kind === "axis"
        ? "Skręć kierownicą co najmniej pół obrotu…"
        : kind === "pedal"
          ? "Wciśnij pedał do końca i puść…"
          : "Naciśnij i puść przycisk na kierownicy (skrzynia H: włóż bieg i wróć na luz)…",
    );
    try {
      apply(
        await runCommand(
          `/stations/${encodeURIComponent(stationId)}/controls/capture`,
          { kind },
        ),
      );
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy("");
    }
  }

  async function importFromGame() {
    setBusy("Wczytuję ustawienia sterowania z gry na stanowisku…");
    try {
      const result = (await runCommand(
        `/stations/${encodeURIComponent(stationId)}/controls/import`,
      )) as { profile: Profile };
      // Import z gry nie dotyczy bazy kierownicy – jej ustawienia zostają.
      setBase((p) => ({ ...result.profile, wheel: p?.wheel }));
      setOwn((p) => ({ ...result.profile, wheel: p.wheel }));
      setDirty(false);
      notify("Wczytano sterowanie z controls.ini stanowiska.");
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy("");
    }
  }

  async function refreshDevices() {
    setBusy("Odczytuję urządzenia stanowiska…");
    try {
      setLive(
        (
          (await runCommand(
            `/stations/${encodeURIComponent(stationId)}/controls/devices`,
          )) as { devices: LiveDevice[] }
        ).devices,
      );
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy("");
    }
  }

  // Kursant odpowiada za swoje przypisania, nie za powtórzenia w profilu stanowiska.
  const repeated = duplicates(shown.sections).filter(
    (group) =>
      mode === "station" ||
      group.some((u) => own.sections[u.section]?.[u.field] !== undefined),
  );
  const repeatedText = repeated
    .map(
      (g) =>
        `${describe(g[0], shown.sections)}: ${g.map((u) => u.label).join(", ")}`,
    )
    .join("; ");

  async function save() {
    if (repeated.length)
      return notify(
        `Nie zapisano. Jeden przycisk lub klawisz może mieć tylko jedną funkcję. ${repeatedText}`,
        true,
      );
    try {
      const path =
        mode === "station"
          ? `/stations/${encodeURIComponent(stationId)}/controls`
          : `/trainees/${encodeURIComponent(traineeId)}/controls`;
      await api(path, { method: "PUT", body: JSON.stringify(own) });
      setDirty(false);
      if (mode === "station") setBase(own);
      notify(
        "Zapisano. Sterowanie trafi do gry przy następnym uruchomieniu sesji.",
      );
    } catch (e) {
      notify((e as Error).message, true);
    }
  }

  const station = stations.find((s) => s.id === stationId);
  const boundAxis = (id: string) => {
    const s = shown.sections[id] ?? {};
    return s.JOY && s.JOY !== "-1" && s.AXLE && s.AXLE !== "-1"
      ? `${s.JOY}/${s.AXLE}`
      : "";
  };
  /** Dlaczego przypisana oś nie zadziała: urządzenia nie ma w komputerze albo steruje nią coś innego. */
  function axisProblem(id: string) {
    const bound = boundAxis(id);
    if (!bound) return "";
    const same = AXES.filter(([o]) => o !== id && boundAxis(o) === bound);
    if (same.length)
      return `Ta sama oś steruje też: ${same.map(([, l]) => l).join(", ")}. Ustaw ją ponownie.`;
    const guid = shown.sections[id].JOY.toUpperCase();
    if (
      station?.online &&
      station.controllers &&
      !station.controllers.some((c) => c.product_guid.toUpperCase() === guid)
    )
      return "To urządzenie nie jest teraz podłączone do stanowiska.";
    return "";
  }

  const isOwn = (section: string, key: string) =>
    mode === "trainee" && own.sections[section]?.[key] !== undefined;
  const value = (section: string, key: string) =>
    shown.sections[section]?.[key];

  function numberField(f: Field) {
    return (
      <label
        key={f.section + f.key}
        className={isOwn(f.section, f.key) ? "controls-own" : ""}
      >
        {f.label}
        <input
          type="number"
          min={f.min}
          max={f.max}
          step={f.step}
          value={toPanel(f, value(f.section, f.key))}
          onChange={(e) =>
            set(f.section, { [f.key]: toFile(f, e.target.value) })
          }
          title={f.hint}
        />
      </label>
    );
  }

  /** Baza DD: instruktor bez ograniczeń, kursant po zgodzie instruktora. */
  const wheelBase = (settings: ReactNode) =>
    privileged ? (
      settings
    ) : (
      <WheelGate key={traineeId} traineeId={traineeId} notify={notify}>
        {settings}
      </WheelGate>
    );
  // Zalogowanie i wylogowanie na stanowisku: własne ustawienia należą do konta.
  const account = screen?.user?.id;
  useEffect(() => {
    if (!screen) return;
    setTraineeId(account ?? "");
    if (!account) setMode("station");
  }, [account]);

  const canEdit = mode === "station" ? choosing && !!stationId : !!traineeId;
  return (
    <>
      <PageIntro
        eyebrow="STEROWANIE ASSETTO CORSA"
        title="Kierownica, pedały i przyciski."
        description={
          screen
            ? hardware
              ? "Moc, kąt obrotu i efekty samej kierownicy. Ustawienia należą do Twojego konta i działają na każdym stanowisku z taką bazą."
              : "Kierownica, pedały i przyciski w grze. Trafiają do gry przy następnym uruchomieniu jazdy."
            : privileged
              ? "Przypisz osie i przyciski stanowiska albo popraw ustawienia kursanta. Trafiają do gry przed każdą jazdą, a po niej wraca poprzedni stan."
              : "Ustaw kierownicę pod siebie. Twoje ustawienia działają na każdym stanowisku i włączają się same przy Twojej jeździe."
        }
      >
        <Button disabled={!dirty || !canEdit} onClick={() => void save()}>
          <Save size={16} />
          Zapisz
        </Button>
      </PageIntro>
      {screen && (
        <div className="tabs" role="tablist" aria-label="Rodzaj ustawień">
          {(
            [
              [false, "Sterowanie w grze"],
              [true, "Ustawienia kierownicy (sprzęt)"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={label}
              type="button"
              role="tab"
              aria-selected={hardware === id}
              className={hardware === id ? "active" : ""}
              onClick={() =>
                leave(() => {
                  setHardware(id);
                  // Baza DD zapisuje się na koncie, nie w profilu stanowiska.
                  if (screen.user) setMode(id ? "trainee" : "station");
                })
              }
            >
              {label}
            </button>
          ))}
        </div>
      )}
      {screen && hardware && !screen.user && screen.login}
      {!hardware && (
        <section className="panel controls-head">
          <div className="form-grid">
            {choosing && (
              <label>
                Edytujesz
                <select
                  value={mode}
                  onChange={(e) => {
                    const next = e.target.value as "station" | "trainee";
                    leave(() => setMode(next));
                  }}
                >
                  <option value="station">
                    {screen
                      ? "To stanowisko (dla wszystkich)"
                      : "Profil stanowiska (sprzęt, wspólny)"}
                  </option>
                  {(!screen || screen.user) && (
                    <option value="trainee">
                      {screen
                        ? `Moje ustawienia: ${screen.user?.name} (na każdym stanowisku)`
                        : "Ustawienia kursanta (nakładane przy jego jeździe)"}
                    </option>
                  )}
                </select>
              </label>
            )}
            {privileged && mode === "trainee" && (
              <label>
                Kursant
                <select
                  value={traineeId}
                  onChange={(e) => {
                    const next = e.target.value;
                    leave(() => setTraineeId(next));
                  }}
                >
                  <option value="">Wybierz kursanta</option>
                  {data.trainees.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {!screen && (
              <label>
                Stanowisko{" "}
                {mode === "trainee" ? "(do mapowania i podglądu)" : ""}
                <select
                  value={stationId}
                  onChange={(e) => {
                    const next = e.target.value;
                    leave(() => setStationId(next));
                  }}
                >
                  {stations.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                      {s.online ? "" : " · offline"}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          <div className="controls-actions">
            {choosing && mode === "station" && (
              <Button
                secondary
                disabled={!stationId || !!busy}
                onClick={() => void importFromGame()}
              >
                <Download size={15} />
                Wczytaj z gry na stanowisku
              </Button>
            )}
            <Button
              secondary
              disabled={!stationId || !!busy}
              onClick={() => void refreshDevices()}
            >
              <RefreshCw size={15} />
              Urządzenia stanowiska
            </Button>
          </div>
          {mode === "trainee" && (
            <p className="muted">
              {screen
                ? "Pola zaznaczone kolorem to Twoje ustawienia; pozostałe pochodzą ze stanowiska. Zapisane wczytają się same na każdym stanowisku, na którym pojedziesz."
                : privileged
                  ? "Pola zaznaczone kolorem to własne ustawienia kursanta; pozostałe pochodzą ze stanowiska."
                  : "Pola zaznaczone kolorem to Twoje ustawienia; pozostałe pochodzą ze stanowiska. Żeby przypisać przycisk albo pedał, usiądź przy wybranym stanowisku, kliknij „Ustaw” i poruszaj nim."}
            </p>
          )}
          {repeated.length > 0 && (
            <div className="notice warning">
              Powtórzone przypisania – popraw je przed zapisem. {repeatedText}
            </div>
          )}
          {busy && <div className="notice">{busy}</div>}
          {live && (
            <p className="muted">
              Urządzenie pokazuje prawdziwe wartości dopiero po pierwszym ruchu.
            </p>
          )}
          {live && (
            <ul className="controls-devices">
              {live.length === 0 && (
                <li>Agent nie widzi żadnej kierownicy ani pedałów.</li>
              )}
              {live.map((d) => (
                <li key={d.product_guid + d.name}>
                  <strong>{d.name}</strong>{" "}
                  <span className="muted">
                    osie{" "}
                    {(d.state?.axes ?? [])
                      .map((v) => Math.round(v * 100) + "%")
                      .join(" · ")}{" "}
                    · wciśnięte: {(d.state?.buttons ?? []).join(", ") || "—"}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {!stationId ? (
        <section className="panel">
          <Empty title="Brak stanowiska">
            Zarejestruj stanowisko z grą, żeby mapować sterowanie.
          </Empty>
        </section>
      ) : (
        <>
          {!hardware && (
            <section className="panel controls-section">
              <div className="controls-title">
                <h2>Osie</h2>
                <Button
                  secondary
                  disabled={!station?.online || !!busy}
                  onClick={() => setPreview((p) => !p)}
                >
                  <Activity size={15} />
                  {preview ? "Zamknij podgląd" : "Sprawdź pedały"}
                </Button>
              </div>
              {preview && !busy && (
                <PedalPreview
                  sections={shown.sections}
                  read={async () =>
                    (
                      (await runCommand(
                        `/stations/${encodeURIComponent(stationId)}/controls/devices`,
                      )) as { devices: LiveDevice[] }
                    ).devices
                  }
                  onClose={(error) => {
                    setPreview(false);
                    if (error) notify(error, true);
                  }}
                />
              )}
              {AXES.map(([id, label]) => {
                const s = shown.sections[id] ?? {};
                const bound =
                  s.JOY && s.JOY !== "-1" && s.AXLE && s.AXLE !== "-1";
                const problem = axisProblem(id);
                return (
                  <div key={id} className="controls-axis">
                    <div className="controls-row">
                      <strong>{label}</strong>
                      <span
                        className={isOwn(id, "AXLE") ? "controls-own" : "muted"}
                      >
                        {bound
                          ? `${deviceName(s.JOY)} · oś ${AXIS_NAMES[Number(s.AXLE)] ?? s.AXLE}`
                          : "nieprzypisana"}
                      </span>
                      <button
                        className="text-button"
                        disabled={!canEdit || !!busy}
                        onClick={() =>
                          void capture(
                            id === "STEER" ? "axis" : "pedal",
                            (r) => {
                              const d = r.device as Device;
                              const values: Record<string, string> = {
                                JOY: d.product_guid,
                                AXLE: String(r.axis),
                              };
                              if (id !== "STEER") {
                                const from = Number(r.from),
                                  to = Number(r.to);
                                // Oś w spoczynku → wciśnięta do końca: odwrócona, gdy maleje (jak w CM: zamiana MIN/MAX).
                                values.MIN = to >= from ? "-1" : "1";
                                values.MAX = to >= from ? "1" : "-1";
                                if (r.calibrated) {
                                  // Zakres z pomiaru, z zapasem: pedał w spoczynku nie hamuje, a wciśnięty daje 100%.
                                  const file = (v: number) =>
                                    String(
                                      Math.round((v * 2 - 1) * 1000) / 1000,
                                    );
                                  values.MIN = file(from + (to - from) * 0.04);
                                  values.MAX = file(to - (to - from) * 0.03);
                                }
                              }
                              void bind(id, label, values, d);
                              if (id !== "STEER") setPreview(true);
                            },
                          )
                        }
                      >
                        <Gamepad2 size={14} />
                        {id === "STEER"
                          ? "Ustaw (skręć)"
                          : "Ustaw (wciśnij i puść)"}
                      </button>
                      {id !== "STEER" && bound && (
                        <button
                          className="text-button"
                          disabled={!canEdit}
                          title="Gdy pedał działa na odwrót, np. auto hamuje po puszczeniu hamulca"
                          onClick={() =>
                            set(id, { MIN: s.MAX ?? "1", MAX: s.MIN ?? "-1" })
                          }
                        >
                          <ArrowLeftRight size={14} />
                          Odwróć
                        </button>
                      )}
                      <button
                        className="text-button"
                        disabled={!canEdit}
                        onClick={() => set(id, { JOY: "-1", AXLE: "-1" })}
                      >
                        <X size={14} />
                        Wyczyść
                      </button>
                    </div>
                    {problem && <div className="notice warning">{problem}</div>}
                    <div className="form-grid">
                      {(id === "STEER"
                        ? STEER_FIELDS
                        : PEDAL_FIELDS(id).filter(
                            (f) =>
                              f.key !== "GAMMA" ||
                              id === "BRAKES" ||
                              id === "THROTTLE",
                          )
                      ).map(numberField)}
                    </div>
                  </div>
                );
              })}
            </section>
          )}

          {(screen ? hardware && !!screen.user : true) &&
            wheelBase(
              <WheelBase
                stationId={stationId}
                online={!!stations.find((s) => s.id === stationId)?.online}
                base={base?.wheel}
                own={own.wheel}
                mode={mode}
                canEdit={canEdit}
                run={runCommand}
                notify={notify}
                onChange={(wheel) => {
                  setOwn((p) => ({ ...p, wheel }));
                  setDirty(true);
                }}
              />,
            )}

          {!hardware && (
            <>
              <section className="panel controls-section">
                <h2>Siła zwrotna w grze (FFB)</h2>
                <div className="form-grid">{FFB_FIELDS.map(numberField)}</div>
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={value("FF_ENHANCEMENT_2", "UNDERSTEER") === "1"}
                    onChange={(e) =>
                      set("FF_ENHANCEMENT_2", {
                        UNDERSTEER: e.target.checked ? "1" : "0",
                      })
                    }
                  />
                  Efekt podsterowności (lżejsza kierownica, gdy przód traci
                  przyczepność)
                </label>
              </section>

              {BUTTON_GROUPS.map(([title, hint, buttons]) => (
                <section className="panel controls-section" key={title}>
                  <h2>{title}</h2>
                  {hint && <p className="muted">{hint}</p>}
                  <div className="table-wrap">
                    <table>
                      <tbody>
                        {buttons.map(([id, label]) => {
                          const s = shown.sections[id] ?? {};
                          const same = sameBinding(shown.sections, id, [
                            "BUTTON",
                            "KEY",
                          ]);
                          const button =
                            s.BUTTON && s.BUTTON !== "-1"
                              ? `${deviceName(s.JOY)} · przycisk ${Number(s.BUTTON) + 1}`
                              : "";
                          const key =
                            s.KEY && s.KEY !== "-1"
                              ? `klawisz ${keyName(s.KEY)}`
                              : "";
                          return (
                            <tr key={id}>
                              <td>{label}</td>
                              <td
                                className={
                                  isOwn(id, "BUTTON") || isOwn(id, "KEY")
                                    ? "controls-own"
                                    : "muted"
                                }
                              >
                                {[button, key].filter(Boolean).join(" · ") ||
                                  "—"}
                                {same.length > 0 && (
                                  <div className="controls-clash">
                                    To samo steruje:{" "}
                                    {same.map((u) => u.label).join(", ")}
                                  </div>
                                )}
                              </td>
                              <td className="controls-buttons">
                                <button
                                  className="text-button"
                                  disabled={!canEdit || !!busy}
                                  onClick={() =>
                                    void capture("button", (r) => {
                                      const d = r.device as Device;
                                      void bind(
                                        id,
                                        label,
                                        {
                                          JOY: d.product_guid,
                                          BUTTON: String(r.button),
                                        },
                                        d,
                                      );
                                    })
                                  }
                                >
                                  <Gamepad2 size={14} />
                                  Ustaw
                                </button>
                                <KeyCapture
                                  disabled={!canEdit}
                                  onKey={(code) =>
                                    void bind(id, label, { KEY: code })
                                  }
                                />
                                <button
                                  className="text-button"
                                  disabled={!canEdit}
                                  onClick={() =>
                                    set(id, {
                                      JOY: "-1",
                                      BUTTON: "-1",
                                      KEY: "-1",
                                    })
                                  }
                                >
                                  <X size={14} />
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </section>
              ))}

              <section className="panel controls-section">
                <h2>Skrzynia H</h2>
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={value("SHIFTER", "ACTIVE") === "1"}
                    onChange={(e) =>
                      set("SHIFTER", { ACTIVE: e.target.checked ? "1" : "0" })
                    }
                  />
                  Używaj skrzyni H (biegi przyciskami skrzyni)
                </label>
                {value("SHIFTER", "ACTIVE") === "1" && (
                  <div className="controls-gears">
                    {GEARS.map((g) => (
                      <div key={g}>
                        <span>{gearName(g)}</span>
                        <strong>
                          {value("SHIFTER", g) && value("SHIFTER", g) !== "-1"
                            ? `przycisk ${Number(value("SHIFTER", g)) + 1}`
                            : "—"}
                        </strong>
                        <button
                          className="text-button"
                          disabled={!canEdit || !!busy}
                          onClick={() =>
                            void capture("button", (r) => {
                              const d = r.device as Device;
                              void bind(
                                "SHIFTER",
                                gearName(g),
                                { JOY: d.product_guid, [g]: String(r.button) },
                                d,
                              );
                            })
                          }
                        >
                          Ustaw
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </>
          )}
        </>
      )}
    </>
  );
}

function keyName(code: string) {
  const n = parseInt(code, 16);
  if (!Number.isFinite(n)) return code;
  if ((n >= 0x30 && n <= 0x39) || (n >= 0x41 && n <= 0x5a))
    return String.fromCharCode(n);
  if (n >= 0x70 && n <= 0x87) return `F${n - 0x6f}`;
  return code;
}

/** Klawisz z klawiatury komputera, przy którym ktoś siedzi (kod Windows, zapis jak w CM: 0x..). */
function KeyCapture({
  disabled,
  onKey,
}: {
  disabled: boolean;
  onKey: (code: string) => void;
}) {
  const [waiting, setWaiting] = useState(false);
  return (
    <button
      className="text-button"
      disabled={disabled}
      onClick={() => setWaiting(true)}
      onBlur={() => setWaiting(false)}
      onKeyDown={(e) => {
        if (!waiting) return;
        e.preventDefault();
        setWaiting(false);
        if (e.key === "Escape") return;
        onKey("0x" + e.keyCode.toString(16).toUpperCase());
      }}
      title="Kliknij i naciśnij klawisz"
    >
      <Keyboard size={14} />
      {waiting ? "Naciśnij klawisz…" : "Klawisz"}
    </button>
  );
}
