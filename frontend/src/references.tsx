/** Wzorzec do porównania: udostępnianie okrążenia przez instruktora i wybór kursanta. */
import { useEffect, useState } from "react";
import { Share2 } from "lucide-react";
import { api, lapTime } from "./api";
import { Button, Dialog } from "./ui";
import type { Attempt, Trainee } from "./types";

type Notify = (text: string, error?: boolean) => void;
type Shared = {
  attempt_id: string;
  lap: number;
  name: string;
  time_ms: number | null;
};
type State = {
  choice: { source: string; attempt_id?: string | null };
  shared: Shared[];
};

/** Z czym porównujemy następne jazdy na tym torze i w tym aucie (delta, duch, wskazówki). */
export function ReferencePick({
  track,
  layout,
  car,
  notify,
}: {
  track: string;
  layout: string;
  car: string;
  notify: Notify;
}) {
  const [state, setState] = useState<State | null>(null);
  const query = new URLSearchParams({ track, layout, car }).toString();
  useEffect(() => {
    let active = true;
    setState(null);
    api<State>(`/references?${query}`)
      .then((s) => active && setState(s))
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [query]);
  if (!state) return null;
  const value =
    state.choice.source === "shared"
      ? `shared:${state.choice.attempt_id}`
      : state.choice.source;
  async function choose(next: string) {
    const [source, attempt_id = null] = next.split(":");
    try {
      await api("/references", {
        method: "PUT",
        body: JSON.stringify({ track, layout, car, source, attempt_id }),
      });
      setState((s) => s && { ...s, choice: { source, attempt_id } });
      notify("Zapisano. Wzorzec zadziała od następnej jazdy.");
    } catch (e) {
      notify((e as Error).message, true);
    }
  }
  return (
    <label className="reference-pick">
      W następnej jeździe porównuj mnie z
      <select value={value} onChange={(e) => void choose(e.target.value)}>
        <option value="auto">
          Wzorzec scenariusza, a bez niego mój rekord
        </option>
        <option value="own">Mój rekord</option>
        {state.shared.map((s) => (
          <option key={s.attempt_id} value={`shared:${s.attempt_id}`}>
            Instruktor {s.name}
            {s.time_ms ? ` · ${lapTime(s.time_ms / 1000)}` : ""}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Instruktor wybiera kursantów, którzy dostaną okrążenie z jego przejazdu. */
export function ShareLap({
  attempt,
  lap,
  trainees,
  notify,
}: {
  attempt: Attempt;
  lap: number;
  trainees: Trainee[];
  notify: Notify;
}) {
  const [open, setOpen] = useState(false),
    [chosen, setChosen] = useState<string[]>([]),
    [error, setError] = useState("");
  useEffect(() => {
    if (!open) return;
    setError("");
    api<{ trainee_ids: string[] }>(`/attempts/${attempt.id}/shares`)
      .then((r) => setChosen(r.trainee_ids))
      .catch((e: Error) => setError(e.message));
  }, [open, attempt.id]);
  async function save() {
    try {
      await api(`/attempts/${attempt.id}/shares`, {
        method: "PUT",
        body: JSON.stringify({ lap, trainee_ids: chosen }),
      });
      setOpen(false);
      notify(
        chosen.length
          ? `Udostępniono okrążenie ${lap + 1}. Kursanci mogą wybrać je do porównania.`
          : "Nikt nie ma już dostępu do tego przejazdu.",
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <>
      <Button secondary onClick={() => setOpen(true)}>
        <Share2 size={16} />
        Udostępnij kursantom
      </Button>
      {open && (
        <Dialog
          title={`Udostępnij okrążenie ${lap + 1}`}
          subtitle="Wybrani kursanci obejrzą je w analizie i mogą jechać z nim jako wzorcem."
          onClose={() => setOpen(false)}
        >
          <button
            type="button"
            className="text-button"
            onClick={() =>
              setChosen(
                chosen.length === trainees.length
                  ? []
                  : trainees.map((t) => t.id),
              )
            }
          >
            {chosen.length === trainees.length
              ? "Odznacz wszystkich"
              : "Zaznacz wszystkich"}
          </button>
          <div className="share-list">
            {trainees.map((t) => (
              <label className="check-row" key={t.id}>
                <input
                  type="checkbox"
                  checked={chosen.includes(t.id)}
                  onChange={(e) =>
                    setChosen(
                      e.target.checked
                        ? [...chosen, t.id]
                        : chosen.filter((id) => id !== t.id),
                    )
                  }
                />
                {t.name}
              </label>
            ))}
          </div>
          {error && (
            <div className="notice error" role="alert">
              {error}
            </div>
          )}
          <div className="dialog-actions">
            <Button secondary onClick={() => setOpen(false)}>
              Anuluj
            </Button>
            <Button onClick={() => void save()}>Zapisz</Button>
          </div>
        </Dialog>
      )}
    </>
  );
}
