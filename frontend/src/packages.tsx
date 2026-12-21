/** Gotowość stanowisk i pakiety: co działa, czego brakuje, instalacja jednym przyciskiem, serwer grupowy, deszcz, tory i auta. */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  CloudRain,
  Download,
  MapPin,
  Minus,
  Package,
  RefreshCw,
  RotateCcw,
  Server,
  Trash2,
  Upload,
  Wrench,
} from "lucide-react";
import { api, post } from "./api";
import { confirmDialog, Tip } from "./dialogs";
import type { ReadinessItem, Station } from "./types";
import { Dialog } from "./ui";
import { SearchSelect } from "./picker";

type Notify = (text: string, error?: boolean) => void;
type CspFile = {
  sha256: string;
  version: string;
  rain: boolean;
  custom: boolean;
  ready: boolean;
  name?: string;
};
type ModFile = {
  sha256: string;
  name: string;
  size: number;
  items: { kind: "car" | "track"; id: string; name: string }[];
};
type ServerInfo = {
  installed: boolean;
  enabled: boolean;
  configured: boolean;
  kind: string;
  external: boolean;
  version: string;
  host: string;
  job: null | {
    state: "running" | "done" | "failed";
    text: string;
    percent: number | null;
    error: string;
  };
};
type Overview = {
  csp: CspFile[];
  csp_page: string;
  mods: ModFile[];
  voice_pack: { ready: boolean; count: number };
  server: ServerInfo;
};
type DdVersion = {
  commit: string;
  label: string;
  date: string;
  newest: boolean;
};

const stateNames: Record<ReadinessItem["state"], string> = {
  ok: "działa",
  missing: "brak",
  outdated: "wymaga aktualizacji",
  error: "błąd",
  unknown: "sprawdzam",
};
const installLabel = (item: ReadinessItem) =>
  item.state === "missing"
    ? "Zainstaluj"
    : item.state === "outdated"
      ? "Zaktualizuj"
      : "Napraw";

const idle = (s: Station) =>
  s.online &&
  s.state.game === "idle" &&
  !s.attempt &&
  s.install?.state !== "running";

function StateIcon({ state }: { state: string }) {
  if (state === "ok" || state === "ready") return <Check size={14} />;
  if (state === "unknown") return <Minus size={14} />;
  return <AlertTriangle size={14} />;
}

function Progress({
  text,
  percent,
}: {
  text: string;
  percent?: number | null;
}) {
  return (
    <div className="install-progress" role="status">
      <span>
        {text}
        {percent != null && ` · ${percent}%`}
      </span>
      <div className={percent == null ? "bar waiting" : "bar"}>
        <i style={{ width: percent == null ? "40%" : `${percent}%` }} />
      </div>
    </div>
  );
}

/** Wysyła zlecenie instalacji; bez listy pakietów centrala wybiera wszystko, czego brakuje. */
async function install(
  stations: Station[],
  notify: Notify,
  options: {
    items?: string[];
    csp?: string;
    ddcontrol?: string;
    mods?: string[];
    weather?: "weatherfx" | "rainfx";
  } = {},
) {
  try {
    const result = await post<{
      stations: number;
      skipped: string[];
      items: Record<string, string[]>;
    }>("/packages/install", {
      station_ids: stations.map((s) => s.id),
      items: options.items ?? null,
      csp: options.csp ?? null,
      ddcontrol: options.ddcontrol ?? null,
      mods: options.mods ?? null,
      weather: options.weather ?? null,
    });
    const what = [...new Set(Object.values(result.items).flat())].join(", ");
    notify(
      `Zlecono: ${what}. Postęp widać przy stanowisku${result.skipped.length ? `. Pominięto – ${result.skipped.join("; ")}` : ""}.`,
    );
  } catch (e) {
    notify((e as Error).message, true);
  }
}

/** Wysyła plik do centrali. XMLHttpRequest, bo fetch nie podaje postępu, a pliki mają od 100 MB do kilku GB. */
function useUpload(
  path: string,
  onAdded: (body: Record<string, unknown>) => void,
  onError: (text: string) => void,
) {
  const [percent, setPercent] = useState<number | null>(null);
  const input = useRef<HTMLInputElement>(null);
  function upload(file: File) {
    const request = new XMLHttpRequest();
    request.open("POST", `${path}?name=${encodeURIComponent(file.name)}`);
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.setRequestHeader("X-RaceCoach", "1");
    request.upload.onprogress = (e) =>
      e.lengthComputable && setPercent(Math.round((e.loaded * 100) / e.total));
    request.onloadend = () => {
      setPercent(null);
      let body: Record<string, unknown> = {};
      try {
        body = JSON.parse(request.responseText) as Record<string, unknown>;
      } catch {
        /* brak odpowiedzi – komunikat niżej */
      }
      if (request.status === 201) onAdded(body);
      else
        onError(
          typeof body.detail === "string"
            ? body.detail
            : "Nie udało się wysłać pliku. Sprawdź połączenie z centralą.",
        );
    };
    setPercent(0);
    request.send(file);
  }
  const field = (
    <input
      ref={input}
      type="file"
      accept=".zip"
      hidden
      onChange={(e) => {
        const file = e.target.files?.[0];
        e.target.value = "";
        if (file) upload(file);
      }}
    />
  );
  const progress = percent !== null && (
    <Progress
      text={percent < 100 ? "Wysyłanie pliku" : "Sprawdzanie pliku"}
      percent={percent < 100 ? percent : null}
    />
  );
  return {
    field,
    progress,
    busy: percent !== null,
    pick: () => input.current?.click(),
  };
}

/** Dodanie wersji Custom Shaders Patch z dysku instruktora, np. z deszczem. */
function AddCsp({
  label,
  notify,
  onAdded,
}: {
  label: string;
  notify: Notify;
  onAdded?: () => void;
}) {
  const file = useUpload(
    "/api/packages/csp",
    (body) => {
      notify(
        body.rain
          ? `Dodano Custom Shaders Patch ${String(body.version)} z deszczem. Od teraz centrala wgrywa tę wersję – kliknij „Zainstaluj” przy deszczu albo „Przygotuj stanowisko”.`
          : `Dodano Custom Shaders Patch ${String(body.version)}, ale ta wersja nie ma deszczu. Potrzebny jest plik z Patreona autora.`,
        !body.rain,
      );
      onAdded?.();
    },
    (text) => notify(text, true),
  );
  return (
    <>
      {file.progress || (
        <button
          className="button secondary small"
          onClick={async () => {
            if (
              await confirmDialog({
                title: "Dodać plik Custom Shaders Patch?",
                text: "Deszcz mają tylko wersje z Patreona autora (Ilja Jusupov); publiczne go nie mają, także te pobierane przez Content Managera. Wskaż plik .zip pobrany z Twojego konta. Centrala sprawdzi budowę paczki, ale nie potwierdzi jej pochodzenia. Używaj jej zgodnie z warunkami autora.",
                confirm: "Wybierz plik",
              })
            )
              file.pick();
          }}
        >
          <Upload size={14} />
          {label}
        </button>
      )}
      {file.field}
    </>
  );
}

/** Tory i auta: plik raz w centrali, instalacja tam, gdzie ich brakuje. */
function Mods({
  files,
  stations,
  reload,
  notify,
}: {
  files: ModFile[];
  stations: Station[];
  reload: () => Promise<void>;
  notify: Notify;
}) {
  const file = useUpload(
    "/api/packages/mods",
    (body) => {
      notify(`Dodano: ${String(body.name)}. Teraz zainstaluj na stanowiskach.`);
      void reload();
    },
    (text) => {
      notify(text, true);
      void reload();
    },
  );
  const state = (s: Station, sha: string) =>
    s.mods?.find((m) => m.sha256 === sha)?.state;
  return (
    <section className="package-block">
      <h3>
        <MapPin size={16} /> Tory i auta{" "}
        <Tip>
          Dodaj plik .zip z torem albo autem raz, a centrala wgra go tam, gdzie
          go brakuje. Torów i aut dodanych na stanowisku ręcznie nie zmienia.
          Nowy tor pojawi się w scenariuszach po instalacji.
        </Tip>
      </h3>
      {files.map((f) => {
        const lacking = stations.filter((s) =>
          ["missing", "outdated"].includes(state(s, f.sha256) ?? ""),
        );
        const ready = lacking.filter(idle);
        return (
          <div className="package-file package-mod" key={f.sha256}>
            <span>
              <strong>{f.name}</strong>
              <small className="muted">
                {" · "}
                {f.items.some((i) => i.kind === "track")
                  ? "tor"
                  : "auto"} · {Math.max(1, Math.round(f.size / 1e6))} MB
              </small>
              <small className="mod-where">
                {!stations.length
                  ? "Brak stanowisk"
                  : lacking.length
                    ? `Brakuje na: ${lacking.map((s) => s.name + (s.online ? "" : " (offline)")).join(", ")}`
                    : "Jest na wszystkich stanowiskach"}
              </small>
            </span>
            <span className="mod-actions">
              {lacking.length > 0 && (
                <button
                  className="button secondary small"
                  disabled={!ready.length}
                  title={
                    ready.length
                      ? undefined
                      : "Stanowiska są offline albo zajęte"
                  }
                  onClick={() =>
                    void install(ready, notify, { mods: [f.sha256] })
                  }
                >
                  <Download size={14} />
                  Zainstaluj{ready.length > 1 ? ` (${ready.length})` : ""}
                </button>
              )}
              <button
                className="icon-button"
                aria-label={`Usuń ${f.name} z centrali`}
                title="Usuń z centrali (na stanowiskach zostaje)"
                onClick={() =>
                  void api(`/packages/mods/${f.sha256}`, { method: "DELETE" })
                    .then(reload)
                    .catch((e: Error) => notify(e.message, true))
                }
              >
                <Trash2 size={15} />
              </button>
            </span>
          </div>
        );
      })}
      {file.progress || (
        <button className="button secondary small" onClick={file.pick}>
          <Upload size={14} />
          Dodaj tor albo auto (.zip)
        </button>
      )}
      {file.field}
    </section>
  );
}

/** Krótki stan na karcie stanowiska: dwie gotowości, postęp i jeden przycisk. */
export function StationReadiness({
  station,
  notify,
}: {
  station: Station;
  notify: Notify;
}) {
  const [open, setOpen] = useState(false);
  const r = station.readiness;
  if (station.simulated || !r) return null;
  const job = station.install;
  return (
    <div className="readiness">
      {(
        [
          ["Sesja indywidualna", r.individual],
          ["Sesja grupowa", r.group],
        ] as const
      ).map(([name, value]) => (
        <div key={name} className={`readiness-row r-${value.state}`}>
          <StateIcon state={value.state} />
          <span>
            <strong>{name}</strong>
            <small>{value.text}</small>
          </span>
        </div>
      ))}
      {job?.state === "running" && (
        <Progress text={job.text} percent={job.percent} />
      )}
      {job?.state === "failed" && (
        <div className="notice error">
          Instalacja nie powiodła się. {job.error}
        </div>
      )}
      <div className="readiness-actions">
        {r.missing.length > 0 && job?.state !== "running" && (
          <button
            className="button small"
            disabled={!idle(station)}
            title={
              idle(station)
                ? "Instaluje wszystko, czego brakuje"
                : station.online
                  ? "Poczekaj na koniec jazdy"
                  : "Stanowisko jest offline"
            }
            onClick={() => void install([station], notify)}
          >
            <Download size={14} />
            Przygotuj stanowisko
          </button>
        )}
        <button className="text-button" onClick={() => setOpen(true)}>
          <Package size={14} />
          Co działa, a co nie
        </button>
      </div>
      {open && (
        <StationPackages
          station={station}
          notify={notify}
          onClose={() => setOpen(false)}
        />
      )}
    </div>
  );
}

function useOverview(poll = 2000) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const load = useCallback(
    () =>
      api<Overview>("/packages")
        .then(setOverview)
        .catch(() => {}),
    [],
  );
  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), poll);
    return () => clearInterval(timer);
  }, [load, poll]);
  return [overview, load] as const;
}

/** Wybór wersji sterownika bazy z listy wheel-control na GitHubie. */
function DdVersionPick({
  stations,
  notify,
}: {
  stations: Station[];
  notify: Notify;
}) {
  const [list, setList] = useState<{
    versions: DdVersion[];
    error: string;
  } | null>(null);
  const [commit, setCommit] = useState("");
  useEffect(() => {
    api<{ versions: DdVersion[]; error: string }>("/packages/ddcontrol")
      .then((l) => {
        setList(l);
        setCommit(l.versions[0]?.commit ?? "");
      })
      .catch((e) => setList({ versions: [], error: (e as Error).message }));
  }, []);
  const day = (value: string) =>
    value
      ? ` · ${new Date(value).toLocaleDateString("pl-PL", { day: "numeric", month: "short" })}`
      : "";
  return (
    <div className="package-pick">
      <label>
        <span>
          Wersja sterownika bazy DD{" "}
          <Tip>
            Program wheel-control z GitHuba. Najnowsza wersja jest na górze;
            starszą wybierz, gdy nowa sprawia kłopoty z bazą.
          </Tip>
        </span>
        <SearchSelect
          compact
          label=""
          ariaLabel="Wersja sterownika bazy DD"
          placeholder={list ? "Brak wersji" : "Pobieram listę…"}
          value={commit}
          onChange={setCommit}
          disabled={!list?.versions.length}
          options={(list?.versions ?? []).map((v) => ({
            value: v.commit,
            label: `${v.label}${day(v.date)}`,
            detail: v.commit.slice(0, 7),
          }))}
        />
      </label>
      <button
        className="button secondary small"
        disabled={!commit || !stations.some(idle)}
        onClick={() =>
          void install(stations.filter(idle), notify, {
            items: ["ddcontrol"],
            ddcontrol: commit,
          })
        }
      >
        Zainstaluj tę wersję
      </button>
      {list?.error && <small className="muted">{list.error}</small>}
    </div>
  );
}

/** Pogoda w grze na wybranych stanowiskach: publiczny WeatherFX albo RainFX z pliku instruktora. */
function WeatherPick({
  files,
  stations,
  notify,
}: {
  files: CspFile[];
  stations: Station[];
  notify: Notify;
}) {
  const hasRain = (s: Station) =>
    !!s.state.capabilities?.includes("weather.rain");
  const same = new Set(
    stations.map(
      (s) => s.weather_choice ?? (hasRain(s) ? "rainfx" : "weatherfx"),
    ),
  );
  const [chosen, setChosen] = useState<"weatherfx" | "rainfx">(
    same.size === 1 ? [...same][0] : "weatherfx",
  );
  const file = files.some((f) => f.rain);
  const ready = stations.filter(idle);
  async function apply() {
    const replaced = ready.filter((s) => hasRain(s) !== (chosen === "rainfx"));
    if (
      replaced.length &&
      !(await confirmDialog({
        title: "Zmienić pogodę w grze?",
        text: `${replaced.map((s) => s.name).join(", ")}: Custom Shaders Patch zostanie zamieniony na wersję ${
          chosen === "rainfx"
            ? "z RainFX"
            : "z samym WeatherFX, bez kropel i mokrego toru"
        }. Dodatki dodane ręcznie zostają.`,
        confirm: "Zmień",
      }))
    )
      return;
    void install(ready, notify, { weather: chosen });
  }
  return (
    <fieldset className="weather-pick">
      <legend>Pogoda w grze</legend>
      <label>
        <input
          type="radio"
          name="weather-pick"
          checked={chosen === "weatherfx"}
          onChange={() => setChosen("weatherfx")}
        />
        <span>
          <strong>WeatherFX</strong>
          <small>
            Publiczna wersja. Przy deszczu zmienia się niebo i światło. Nie ma
            kropel, a tor zostaje suchy.
          </small>
        </span>
      </label>
      <label>
        <input
          type="radio"
          name="weather-pick"
          checked={chosen === "rainfx"}
          onChange={() => setChosen("rainfx")}
        />
        <span>
          <strong>RainFX</strong>
          <small>
            Pełny deszcz: krople, mokry tor i mniejsza przyczepność. Wymaga
            pliku .zip z Patreona autora dodatku.
          </small>
        </span>
      </label>
      {chosen === "rainfx" && !file ? (
        <AddCsp label="Dodaj plik z RainFX" notify={notify} />
      ) : (
        <button
          type="button"
          className="button secondary small"
          disabled={!ready.length}
          title={
            ready.length ? undefined : "Stanowisko musi być włączone, bez jazdy"
          }
          onClick={() => void apply()}
        >
          Zainstaluj {chosen === "rainfx" ? "RainFX" : "WeatherFX"}
        </button>
      )}
    </fieldset>
  );
}

/** Wybór wersji Custom Shaders Patch: ustalona albo własny plik instruktora. */
function CspPick({
  files,
  stations,
  notify,
}: {
  files: CspFile[];
  stations: Station[];
  notify: Notify;
}) {
  const [sha, setSha] = useState(files[0]?.sha256 ?? "");
  const chosen = files.find((f) => f.sha256 === sha) ?? files[0];
  if (!chosen) return null;
  async function replace() {
    const ready = stations.filter(idle);
    const changed = ready.filter((s) => {
      const now = s.readiness?.items.find((i) => i.id === "csp")?.version;
      return now && now !== chosen.version;
    });
    if (
      changed.length &&
      !(await confirmDialog({
        title: "Zamienić działającą wersję?",
        text: `${changed.map((s) => s.name).join(", ")}: obecna wersja Custom Shaders Patch zostanie zastąpiona wersją ${chosen.version}${chosen.rain ? "" : ", która nie ma deszczu"}. Dodatki dodane ręcznie zostają.`,
        confirm: "Zamień wersję",
      }))
    )
      return;
    void install(ready, notify, { items: ["csp"], csp: chosen.sha256 });
  }
  return (
    <div className="package-pick">
      <SearchSelect
        label={
          <>
            <span>
              Wersja Custom Shaders Patch{" "}
              <Tip>
                Dodatek do gry, dzięki któremu działają: ustawienia auta w
                boksie, duch, strzałki do boksu, odtwarzanie i zmiana pogody.
                Działająca wersja na stanowisku zostaje, dopóki jej tu nie
                zamienisz.
              </Tip>
            </span>
          </>
        }
        value={chosen.sha256}
        onChange={setSha}
        options={files.map((f) => ({
          value: f.sha256,
          label: f.version,
          detail: [
            f.custom ? `Twój plik ${f.name}` : "ustalona",
            f.rain ? "z deszczem" : "",
          ]
            .filter(Boolean)
            .join(" · "),
        }))}
      />
      <button
        className="button secondary small"
        disabled={!stations.some(idle)}
        onClick={() => void replace()}
      >
        Zainstaluj tę wersję
      </button>
    </div>
  );
}

function ItemList({ station, notify }: { station: Station; notify: Notify }) {
  const items = station.readiness?.items ?? [];
  const group = (scope: string) => items.filter((i) => i.scope === scope);
  const row = (i: ReadinessItem) => (
    <li key={i.id} className={`s-${i.state}`}>
      <span className="state-mark">
        <StateIcon state={i.state} />
      </span>
      <div>
        <strong>{i.name}</strong>{" "}
        <span className="state-name">{stateNames[i.state]}</span>
        {i.version && <small className="muted"> · {i.version}</small>}
        {i.state !== "ok" && i.reason && <p>{i.reason}.</p>}
        {i.affects && <p className="muted">{i.affects}.</p>}
        {i.note && <p className="muted">{i.note}.</p>}
      </div>
      {i.id === "rain" && i.state !== "ok" && !i.install && (
        <AddCsp label="Dodaj plik z deszczem" notify={notify} />
      )}
      {i.id === "server" && i.state !== "ok" && (
        <button
          className="button secondary small"
          onClick={() =>
            void post("/server/install")
              .then(() =>
                notify(
                  "Centrala instaluje AssettoServer. Postęp widać w „Pakiety i serwer”.",
                ),
              )
              .catch((e: Error) => notify(e.message, true))
          }
        >
          Zainstaluj AssettoServer
        </button>
      )}
      {i.install && i.install !== "server" && i.state !== "unknown" && (
        <button
          className="button secondary small"
          disabled={!idle(station)}
          onClick={() =>
            void install([station], notify, { items: [i.install] })
          }
        >
          {installLabel(i)}
        </button>
      )}
    </li>
  );
  return (
    <>
      <ul className="package-list">{group("both").map(row)}</ul>
      {(station.mods ?? []).some((m) => m.state !== "unknown") && (
        <>
          <h4>Tory i auta z centrali</h4>
          <ul className="package-list">
            {station.mods!.map((m) => (
              <li key={m.sha256} className={`s-${m.state}`}>
                <span className="state-mark">
                  <StateIcon state={m.state} />
                </span>
                <div>
                  <strong>{m.name}</strong>{" "}
                  <span className="state-name">
                    {m.state === "ok" ? "jest w grze" : stateNames[m.state]}
                  </span>
                </div>
                {(m.state === "missing" || m.state === "outdated") && (
                  <button
                    className="button secondary small"
                    disabled={!idle(station)}
                    onClick={() =>
                      void install([station], notify, { mods: [m.sha256] })
                    }
                  >
                    {m.state === "missing" ? "Zainstaluj" : "Zaktualizuj"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
      <h4>Dodatkowo do sesji grupowej</h4>
      <ul className="package-list">{group("group").map(row)}</ul>
    </>
  );
}

/** Pełna lista funkcji jednego stanowiska. */
function StationPackages({
  station,
  notify,
  onClose,
}: {
  station: Station;
  notify: Notify;
  onClose: () => void;
}) {
  const [overview] = useOverview(5000);
  const job = station.install;
  const order = (path: string, done: string) =>
    post(path)
      .then(() => notify(done))
      .catch((e: Error) => notify(e.message, true));
  return (
    <Dialog
      title={`Co działa na: ${station.name}`}
      subtitle="Stanowisko sprawdza to samo przy każdym uruchomieniu."
      onClose={onClose}
    >
      {job?.state === "running" && (
        <Progress text={job.text} percent={job.percent} />
      )}
      {job?.state === "failed" && (
        <div className="notice error">
          Ostatnia instalacja nie powiodła się. {job.error}
        </div>
      )}
      {job?.state === "done" && <div className="notice">{job.text}.</div>}
      {station.readiness?.supported === false && (
        <div className="notice warning">
          Ten komputer ma starszy program stanowiska, który nie podaje stanu
          pakietów. Zaktualizuj go, a reszta listy pojawi się sama.
        </div>
      )}
      <ItemList station={station} notify={notify} />
      <details className="more-options">
        <summary>
          Wybór wersji
          <span className="muted">pogoda, Custom Shaders Patch i baza DD</span>
        </summary>
        {overview && (
          <>
            <WeatherPick
              key={`${station.weather_choice}`}
              files={overview.csp}
              stations={[station]}
              notify={notify}
            />
            <CspPick
              files={overview.csp}
              stations={[station]}
              notify={notify}
            />
          </>
        )}
        <DdVersionPick stations={[station]} notify={notify} />
        <div className="package-pick">
          <span className="muted">
            Coś się psuje? Zainstaluj biblioteki od nowa: nakładki, głos,
            ściszanie gry i obsługa bazy.
          </span>
          <button
            className="button secondary small"
            disabled={!idle(station)}
            onClick={() =>
              void install([station], notify, { items: ["libraries"] })
            }
          >
            <Wrench size={13} />
            Napraw biblioteki
          </button>
        </div>
      </details>
      <div className="dialog-actions">
        <button
          className="button secondary"
          disabled={!idle(station)}
          onClick={() =>
            void order(
              `/stations/${station.id}/check`,
              "Stanowisko sprawdza pakiety jeszcze raz.",
            )
          }
        >
          <RefreshCw size={14} />
          Sprawdź ponownie
        </button>
        <button
          className="button secondary"
          disabled={!idle(station)}
          title="Zamyka i uruchamia program stanowiska; stanowisko wróci po kilku sekundach"
          onClick={() =>
            void order(
              `/stations/${station.id}/restart`,
              "Stanowisko uruchamia się ponownie i zaraz wróci.",
            )
          }
        >
          <RotateCcw size={14} />
          Uruchom ponownie
        </button>
        <button
          className="button"
          disabled={!idle(station) || !station.readiness?.missing.length}
          onClick={() => void install([station], notify)}
        >
          <Download size={14} />
          {station.readiness?.missing.length
            ? "Przygotuj stanowisko"
            : "Niczego nie brakuje"}
        </button>
      </div>
    </Dialog>
  );
}

function GroupServerCard({
  server,
  reload,
  notify,
}: {
  server: ServerInfo;
  reload: () => Promise<void>;
  notify: Notify;
}) {
  const [host, setHost] = useState<string | null>(null);
  const job = server.job;
  const save = (enabled: boolean, address = host ?? server.host) =>
    api("/server", {
      method: "PUT",
      body: JSON.stringify({ enabled, host: address }),
    })
      .then(reload)
      .then(() => {
        setHost(null);
        notify(
          enabled ? "Serwer sesji grupowych włączony." : "Serwer wyłączony.",
        );
      })
      .catch((e: Error) => notify(e.message, true));
  return (
    <section className="package-block">
      <h3>
        <Server size={16} /> Serwer sesji grupowych{" "}
        <Tip>
          Program AssettoServer działa na tym komputerze (centrali). Dzięki
          niemu kursanci jadą razem na jednym torze, a Ty zmieniasz pogodę i
          możesz wyłączyć kolizje.
        </Tip>
      </h3>
      {job?.state === "running" ? (
        <Progress text={job.text} percent={job.percent} />
      ) : (
        <>
          {job?.state === "failed" && (
            <div className="notice error">
              Instalacja nie powiodła się, poprzedni stan został. {job.error}
            </div>
          )}
          <p>
            {server.external
              ? `Działa serwer podany przy starcie centrali (${server.kind === "assettoserver" ? "AssettoServer" : "acServer – bez pogody i jazdy bez kolizji"}).`
              : !server.installed
                ? "Nie jest jeszcze zainstalowany. Pobierze się ok. 45 MB i centrala sprawdzi, czy serwer wstaje."
                : server.enabled
                  ? `Włączony. AssettoServer ${server.version}, adres dla stanowisk: ${server.host}.`
                  : "Zainstalowany, ale wyłączony – bez niego nie ma wspólnej jazdy."}
          </p>
          <div className="readiness-actions">
            {!server.installed ? (
              <button
                className="button small"
                onClick={() =>
                  void post("/server/install")
                    .then(reload)
                    .catch((e: Error) => notify(e.message, true))
                }
              >
                <Download size={14} />
                Zainstaluj i włącz
              </button>
            ) : (
              <>
                <button
                  className={`button small ${server.enabled ? "secondary" : ""}`}
                  onClick={() => void save(!server.enabled)}
                >
                  {server.enabled ? "Wyłącz" : "Włącz"}
                </button>
                <button
                  className="text-button"
                  onClick={() =>
                    void post("/server/install")
                      .then(reload)
                      .catch((e: Error) => notify(e.message, true))
                  }
                >
                  <Wrench size={13} />
                  Napraw
                </button>
              </>
            )}
          </div>
          {server.installed && (
            <details className="more-options">
              <summary>
                Adres centrali
                <span className="muted">{server.host}</span>
              </summary>
              <div className="package-pick">
                <label>
                  <span>
                    Adres dla stanowisk{" "}
                    <Tip>
                      Wykrywa się sam. Zmień go, gdy komputer ma kilka sieci, a
                      stanowiska nie łączą się z serwerem. Puste pole przywraca
                      wykrywanie.
                    </Tip>
                  </span>
                  <input
                    value={host ?? server.host}
                    onChange={(e) => setHost(e.target.value.trim())}
                  />
                </label>
                <button
                  className="button secondary small"
                  disabled={host === null || host === server.host}
                  onClick={() => void save(server.enabled)}
                >
                  Zapisz adres
                </button>
              </div>
            </details>
          )}
        </>
      )}
    </section>
  );
}

function CustomCsp({
  overview,
  reload,
  notify,
}: {
  overview: Overview;
  reload: () => Promise<void>;
  notify: Notify;
}) {
  const own = overview.csp.filter((f) => f.custom);
  const rain = own.some((f) => f.rain);
  return (
    <section className="package-block">
      <h3>
        <CloudRain size={16} /> Deszcz{" "}
        <Tip>
          Moduł deszczu (RainFX) mają tylko wersje Custom Shaders Patch z
          Patreona autora. Publiczne go nie mają, niezależnie od tego, czy
          pobiera je RaceCoach, czy Content Manager.
        </Tip>
      </h3>
      <p>
        {rain
          ? "Wersja z deszczem jest w centrali. „Przygotuj zaznaczone” wgra ją wszędzie, gdzie deszczu brakuje, oprócz stanowisk z wybranym WeatherFX."
          : "Pobierz plik .zip z Patreona autora i dodaj go tu raz. Centrala wgra go na każde stanowisko i nie zamieni na wersję bez deszczu."}
      </p>
      {own.map((f) => (
        <div className="package-file" key={f.sha256}>
          <span>
            <strong>{f.version}</strong>
            {f.rain ? " · z deszczem" : " · bez deszczu"}
            <small className="muted"> · {f.name}</small>
          </span>
          <button
            className="icon-button"
            aria-label={`Usuń plik ${f.name}`}
            title="Usuń z centrali (na stanowiskach zostaje)"
            onClick={() =>
              void api(`/packages/csp/${f.sha256}`, { method: "DELETE" })
                .then(reload)
                .catch((e: Error) => notify(e.message, true))
            }
          >
            <Trash2 size={15} />
          </button>
        </div>
      ))}
      <AddCsp
        label="Dodaj plik Custom Shaders Patch"
        notify={notify}
        onAdded={() => void reload()}
      />
    </section>
  );
}

/** Pakiety wszystkich stanowisk, serwer grupowy i własne pliki w jednym miejscu. */
export function PackagesDialog({
  stations,
  notify,
  onClose,
}: {
  stations: Station[];
  notify: Notify;
  onClose: () => void;
}) {
  const [overview, reload] = useOverview();
  const real = stations.filter((s) => !s.simulated);
  const [chosen, setChosen] = useState<string[] | null>(null);
  const ids = chosen ?? real.map((s) => s.id);
  const selected = real.filter((s) => ids.includes(s.id));
  const missing = selected.filter(
    (s) => idle(s) && s.readiness?.missing.length,
  );
  return (
    <Dialog
      title="Pakiety i serwer"
      subtitle="Wszystko, czego stanowiska potrzebują do jazdy. Centrala pobiera pliki raz i rozsyła je przez sieć lokalną."
      onClose={onClose}
    >
      <section className="package-block">
        <h3>
          <Package size={16} /> Stanowiska
        </h3>
        {!real.length && (
          <p className="muted">
            Dodaj stanowisko, a jego stan pojawi się tutaj.
          </p>
        )}
        {real.map((s) => (
          <label className="package-station" key={s.id}>
            <input
              type="checkbox"
              checked={ids.includes(s.id)}
              onChange={(e) =>
                setChosen(
                  e.target.checked
                    ? [...ids, s.id]
                    : ids.filter((id) => id !== s.id),
                )
              }
            />
            <span>
              <strong>{s.name}</strong>
              {s.install?.state === "running" ? (
                <Progress text={s.install.text} percent={s.install.percent} />
              ) : (
                <small>
                  {s.readiness?.individual.text}
                  {s.install?.state === "failed" && (
                    <em className="field-error"> {s.install.error}</em>
                  )}
                </small>
              )}
            </span>
          </label>
        ))}
        {real.length > 0 && (
          <button
            className="button"
            disabled={!missing.length}
            onClick={() => void install(missing, notify)}
          >
            <Download size={15} />
            {missing.length
              ? `Przygotuj zaznaczone (${missing.length})`
              : "Zaznaczonym niczego nie brakuje"}
          </button>
        )}
        {overview && selected.length > 0 && (
          <details className="more-options">
            <summary>
              Wybór wersji dla zaznaczonych
              <span className="muted">
                pogoda, Custom Shaders Patch i baza DD
              </span>
            </summary>
            <WeatherPick
              key={selected.map((s) => s.id).join()}
              files={overview.csp}
              stations={selected}
              notify={notify}
            />
            <CspPick files={overview.csp} stations={selected} notify={notify} />
            <DdVersionPick stations={selected} notify={notify} />
          </details>
        )}
      </section>
      {overview && (
        <>
          <CustomCsp overview={overview} reload={reload} notify={notify} />
          <Mods
            files={overview.mods}
            stations={real}
            reload={reload}
            notify={notify}
          />
          <GroupServerCard
            server={overview.server}
            reload={reload}
            notify={notify}
          />
        </>
      )}
    </Dialog>
  );
}
