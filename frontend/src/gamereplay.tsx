/** Odtwarzanie przejazdu w Assetto Corsie na stanowisku: auto samo przejeżdża zapisaną trasę. */
import { useCallback, useEffect, useState } from "react";
import { Clapperboard, Square } from "lucide-react";
import { api, post } from "./api";
import { Dialog } from "./ui";

type ReplayStation = {
  id: string;
  name: string;
  blocked: string;
  can_stop: boolean;
  cameras?: boolean;
  attempt_id: string | null;
};

/** Co odtworzyć: cały przejazd, jedno okrążenie albo od wskazanej chwili (np. przed incydentem). */
export type ReplayTarget = {
  attemptId: string;
  title: string;
  lap?: number | null;
  startS?: number;
  moment?: string;
};

// Powód z centrali → co to znaczy i co z tym zrobić.
const why: Record<string, string> = {
  offline:
    "wyłączone albo bez połączenia – uruchom na nim START-Stanowisko.bat",
  "trwa jazda": "ktoś właśnie jeździ – poczekaj na koniec jazdy",
  "odtwarza przejazd": "odtwarza już inny przejazd",
  zajęte: "gra jest uruchomiona albo się włącza – poczekaj chwilę",
  "trwa instalacja": "właśnie się aktualizuje – poczekaj chwilę",
  "czeka kolejka": "następna osoba z kolejki ma pierwszeństwo",
  "brak Custom Shaders Patch":
    "brakuje dodatku Custom Shaders Patch – poproś instruktora o instalację",
};

const CAMERAS = [
  ["cockpit", "Kokpit"],
  ["bonnet", "Maska"],
  ["bumper", "Zderzak"],
  ["chase", "Za autem"],
  ["track", "Przy torze"],
  ["air", "Z powietrza"],
  ["film", "Film"],
] as const;

/** Kamera w grze i zakończenie odtwarzania. */
export function ReplayControls({
  stationId,
  cameras,
  onStopped,
}: {
  stationId: string;
  cameras?: boolean;
  onStopped?: () => void;
}) {
  const [stopping, setStopping] = useState(false),
    [error, setError] = useState("");
  return (
    <div className="replay-controls-row">
      {cameras && (
        <div className="replay-cameras" role="group" aria-label="Kamera w grze">
          {CAMERAS.map(([view, label]) => (
            <button
              key={view}
              type="button"
              className="button secondary small"
              onClick={() => {
                setError("");
                void post(`/stations/${stationId}/replay/camera`, {
                  view,
                }).catch((e: Error) => setError(e.message));
              }}
            >
              {label}
            </button>
          ))}
        </div>
      )}
      <button
        type="button"
        className="button secondary small"
        disabled={stopping}
        onClick={() => {
          setStopping(true);
          void post(`/stations/${stationId}/replay/stop`)
            .catch((e: Error) => {
              setStopping(false);
              setError(e.message);
            })
            .then(onStopped);
        }}
      >
        <Square size={13} />
        {stopping ? "Zamykanie gry…" : "Zakończ odtwarzanie"}
      </button>
      {error && (
        <span className="bad" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}

function useStations() {
  const [stations, setStations] = useState<ReplayStation[] | null>(null),
    [error, setError] = useState("");
  const load = useCallback(
    () =>
      api<ReplayStation[]>("/replay/stations")
        .then((list) => {
          setStations(list);
          setError("");
        })
        .catch((e) => setError((e as Error).message)),
    [],
  );
  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 3000);
    return () => clearInterval(timer);
  }, [load]);
  return { stations, error, load };
}

/** Pasek „stanowisko odtwarza przejazd” z przyciskiem zakończenia – widoczny przy przejazdach i analizie. */
export function ReplayBar() {
  const { stations, load } = useStations();
  const playing = stations?.filter((s) => s.can_stop) ?? [];
  return (
    <>
      {playing.map((s) => (
        <div className="notice replay-bar no-print" key={s.id} role="status">
          <Clapperboard size={16} />
          <span>
            <strong>{s.name}</strong> odtwarza przejazd w grze.
          </span>
          <ReplayControls
            stationId={s.id}
            cameras={s.cameras}
            onStopped={() => void load()}
          />
        </div>
      ))}
    </>
  );
}

export function GameReplayDialog({
  target,
  onClose,
}: {
  target: ReplayTarget;
  onClose: () => void;
}) {
  const { stations, error: loadError } = useStations();
  const [chosen, setChosen] = useState(""),
    [whole, setWhole] = useState(target.lap == null),
    [command, setCommand] = useState(""),
    [state, setState] = useState<"idle" | "starting" | "playing">("idle"),
    [error, setError] = useState("");
  const free = stations?.filter((s) => !s.blocked) ?? [];
  const station = free.find((s) => s.id === chosen) ?? free[0];
  useEffect(() => {
    if (!command) return;
    const timer = setInterval(() => {
      api<{ status: string; error: string | null }>(
        `/replay/commands/${command}`,
      )
        .then((r) => {
          if (["queued", "accepted", "running"].includes(r.status)) return;
          setCommand("");
          if (r.status === "succeeded") setState("playing");
          else {
            setState("idle");
            setError(
              r.status === "expired"
                ? "Stanowisko nie odpowiedziało na czas. Sprawdź, czy działa, i spróbuj ponownie."
                : r.error || "Stanowisko nie uruchomiło odtwarzania.",
            );
          }
        })
        .catch(() => undefined);
    }, 1000);
    return () => clearInterval(timer);
  }, [command]);
  async function start() {
    if (!station) return;
    setError("");
    setState("starting");
    try {
      const sent = await post<{ command_id: string }>(
        `/attempts/${target.attemptId}/replay`,
        {
          station_id: station.id,
          lap: target.startS != null || whole ? null : target.lap,
          start_s: target.startS ?? null,
        },
      );
      setCommand(sent.command_id);
    } catch (e) {
      setState("idle");
      setError((e as Error).message);
    }
  }
  return (
    <Dialog
      title="Odtwórz w Assetto Corsie"
      subtitle={target.title}
      onClose={onClose}
    >
      {state === "playing" ? (
        <>
          <p>
            <strong>Przejazd odtwarza się na ekranie stanowiska.</strong> Leci w
            kółko, dopóki go nie zakończysz.
          </p>
          <ul className="key-list">
            <li>
              <kbd>Spacja</kbd> pauza
            </li>
            <li>
              <kbd>←</kbd> <kbd>→</kbd> 5 sekund wstecz lub naprzód
            </li>
            <li>
              <kbd>↑</kbd> <kbd>↓</kbd> szybciej lub wolniej
            </li>
            <li>
              <kbd>C</kbd> następna kamera
            </li>
          </ul>
          <p className="muted">
            Klawisze działają na klawiaturze stanowiska. Kamerę zmienisz też
            przyciskami na pasku odtwarzania.
          </p>
        </>
      ) : (
        <>
          <p>
            Stanowisko uruchomi grę na tym samym torze, a auto samo przejedzie
            zapisaną trasę. Obraz zaczyna się z kokpitu, a kamerę zmienisz w
            każdej chwili.
            {target.moment && (
              <>
                {" "}
                Start 10 sekund przed: <strong>{target.moment}</strong>.
              </>
            )}
          </p>
          {station ? (
            <div className="form-grid">
              <label>
                Na którym stanowisku
                <select
                  value={station.id}
                  onChange={(e) => setChosen(e.target.value)}
                  disabled={state === "starting"}
                >
                  {free.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </label>
              {target.lap != null && target.startS == null && (
                <label>
                  Co odtworzyć
                  <select
                    value={whole ? "all" : "lap"}
                    onChange={(e) => setWhole(e.target.value === "all")}
                    disabled={state === "starting"}
                  >
                    <option value="lap">Okrążenie {target.lap + 1}</option>
                    <option value="all">Cały przejazd</option>
                  </select>
                </label>
              )}
            </div>
          ) : stations ? (
            <div className="notice warning">
              {stations.length
                ? "Żadne stanowisko nie jest teraz wolne:"
                : "Nie ma jeszcze żadnego prawdziwego stanowiska. Odtwarzanie działa w grze, więc stanowiska demonstracyjne go nie obsługują."}
              {stations.length > 0 && (
                <ul>
                  {stations.map((s) => (
                    <li key={s.id}>
                      <strong>{s.name}</strong>: {why[s.blocked] ?? s.blocked}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : (
            !loadError && <p className="muted">Sprawdzam stanowiska…</p>
          )}
        </>
      )}
      {(error || loadError) && (
        <div className="notice error" role="alert">
          {error || loadError}
        </div>
      )}
      <div className="dialog-actions">
        <button className="button secondary" onClick={onClose}>
          {state === "idle" ? "Anuluj" : "Zamknij okno"}
        </button>
        {state !== "playing" && (
          <button
            className="button"
            disabled={!station || state === "starting"}
            onClick={() => void start()}
          >
            <Clapperboard size={15} />
            {state === "starting"
              ? "Gra się uruchamia (ok. 15 s)…"
              : "Odtwórz w grze"}
          </button>
        )}
      </div>
    </Dialog>
  );
}
