/** Odtwarzanie przejazdu w Assetto Corsie na stanowisku: auto samo przejeżdża zapisaną trasę. */
import { useCallback, useEffect, useState } from "react";
import { Clapperboard, Square } from "lucide-react";
import { api } from "./api";

type ReplayStation = {
  id: string;
  name: string;
  blocked: string;
  can_stop: boolean;
  attempt_id: string | null;
};

export function GameReplay({
  attemptId,
  lap,
}: {
  attemptId: string;
  lap: number | null;
}) {
  const [stations, setStations] = useState<ReplayStation[] | null>(null);
  const [chosen, setChosen] = useState("");
  const [whole, setWhole] = useState(lap === null);
  const [command, setCommand] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const load = useCallback(
    () =>
      api<ReplayStation[]>("/replay/stations")
        .then(setStations)
        .catch((e) => setError(String(e.message ?? e))),
    [],
  );
  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 3000);
    return () => clearInterval(timer);
  }, [load]);
  useEffect(() => {
    if (!command) return;
    const timer = setInterval(() => {
      api<{ status: string; error: string | null }>(
        `/replay/commands/${command}`,
      )
        .then((r) => {
          if (["queued", "accepted", "running"].includes(r.status)) return;
          setCommand("");
          if (r.status === "succeeded")
            setMessage("Przejazd odtwarza się w grze na stanowisku.");
          else {
            setMessage("");
            setError(r.error || "Stanowisko nie uruchomiło odtwarzania.");
          }
        })
        .catch(() => undefined);
    }, 1500);
    return () => clearInterval(timer);
  }, [command]);

  const free = stations?.filter((s) => !s.blocked) ?? [];
  const station = free.find((s) => s.id === chosen) ?? free[0];
  const playing = stations?.filter((s) => s.can_stop) ?? [];

  function send(path: string, body: unknown, text: string) {
    setError("");
    setMessage(text);
    return api<{ command_id: string }>(path, {
      method: "POST",
      body: JSON.stringify(body),
    }).catch((e) => {
      setMessage("");
      setError(String(e.message ?? e));
      return null;
    });
  }

  return (
    <section className="panel game-replay no-print">
      <div className="panel-heading">
        <div>
          <span className="eyebrow">ODTWARZANIE W GRZE</span>
          <h2>Przejazd w Assetto Corsie</h2>
        </div>
      </div>
      <p className="muted">
        Stanowisko uruchomi grę, a auto samo przejedzie zapisaną trasę z
        kamerami filmowymi. Sterowanie na stanowisku: spacja – pauza, strzałki
        ←→ – przewijanie, ↑↓ – tempo, C – kamera.
      </p>
      {playing.map((s) => (
        <div className="notice" key={s.id}>
          {s.name}:{" "}
          {s.attempt_id === attemptId
            ? "odtwarza ten przejazd"
            : "odtwarza inny przejazd"}{" "}
          <button
            className="button secondary small"
            onClick={() =>
              void send(
                `/stations/${s.id}/replay/stop`,
                {},
                "Kończenie odtwarzania – stanowisko zamyka grę.",
              )
            }
          >
            <Square size={13} />
            Zakończ odtwarzanie
          </button>
        </div>
      ))}
      {stations && !free.length && !playing.length && (
        <p className="muted">
          Żadne stanowisko nie może teraz odtworzyć przejazdu:{" "}
          {stations.map((s) => `${s.name} – ${s.blocked}`).join(", ") ||
            "brak stanowisk"}
          .
        </p>
      )}
      {station && (
        <div className="replay-start">
          <label>
            Stanowisko
            <select
              value={station.id}
              onChange={(e) => setChosen(e.target.value)}
            >
              {free.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          {lap !== null && (
            <label>
              Zakres
              <select
                value={whole ? "all" : "lap"}
                onChange={(e) => setWhole(e.target.value === "all")}
              >
                <option value="lap">Okrążenie {lap + 1}</option>
                <option value="all">Cały przejazd</option>
              </select>
            </label>
          )}
          <button
            className="button"
            disabled={!!command}
            onClick={() =>
              void send(
                `/attempts/${attemptId}/replay`,
                { station_id: station.id, lap: whole ? null : lap },
                "Stanowisko uruchamia grę – to trwa kilkanaście sekund.",
              ).then((r) => r && setCommand(r.command_id))
            }
          >
            <Clapperboard size={15} />
            Odtwórz w grze
          </button>
        </div>
      )}
      {message && <p className="muted">{message}</p>}
      {error && <div className="notice warning">{error}</div>}
    </section>
  );
}
