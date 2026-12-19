/** Kiedy okrążenie się liczy: dwa czasy (zaliczony i najszybszy niezaliczony) oraz zasady instruktora. */
import { useEffect, useState } from "react";
import { ListChecks } from "lucide-react";
import { api, lapTime } from "./api";
import { Tip } from "./dialogs";
import type { LapTimeRow } from "./types";

const reasons: Record<string, string> = {
  "poza torem": "wyjazd poza tor",
  boks: "wyjazd z boksu albo pit stop",
  dane: "niepełne nagranie",
};
export const reasonText = (reason?: string | null) =>
  (reason && (reasons[reason] ?? reason)) || "wyjazd poza tor";

/** Czas zaliczony, a pod nim szybszy, ale niezaliczony – w innym kolorze i z powodem. */
export function LapTimes({
  best,
  uncounted,
}: {
  best?: LapTimeRow | null;
  uncounted?: LapTimeRow | null;
}) {
  const faster =
    uncounted && (!best || uncounted.time_ms < best.time_ms) ? uncounted : null;
  return (
    <span className="lap-times">
      <span className={best ? "counted" : "muted"}>
        {best ? lapTime(best.time_ms / 1000) : "brak zaliczonego"}
      </span>
      {faster && (
        <span
          className="uncounted"
          title={`Szybsze okrążenie, które się nie liczy: ${reasonText(faster.reason)}`}
        >
          {lapTime(faster.time_ms / 1000)}
          <small>{reasonText(faster.reason)}</small>
        </span>
      )}
    </span>
  );
}

type Rules = {
  offtrack: boolean;
  tyres_out: number;
  wall: boolean;
  car: boolean;
  kerb: boolean;
  kerb_limit: number;
};

const wheels = [
  "żadne koło",
  "najwyżej 1 koło",
  "najwyżej 2 koła",
  "najwyżej 3 koła",
];

/** Jednym zdaniem: co unieważnia okrążenie. */
export function rulesText(r: Rules) {
  const list = [
    r.offtrack && "wyjazd poza tor",
    r.wall && "uderzenie w barierę",
    r.car && "kontakt z innym autem",
    r.kerb &&
      (r.kerb_limit
        ? `ponad ${r.kerb_limit} najazdów na tarki`
        : "najazd na tarkę"),
  ].filter(Boolean);
  return list.length
    ? `Okrążenia nie zalicza: ${list.join(", ")}. Nigdy nie liczą się też okrążenia z boksem.`
    : "Liczy się każde pełne okrążenie oprócz okrążeń z boksem.";
}

export function LapRulesPanel({
  privileged,
  onSaved,
}: {
  privileged: boolean;
  onSaved: (text: string) => void;
}) {
  const [saved, setSaved] = useState<Rules | null>(null),
    [rules, setRules] = useState<Rules | null>(null),
    [open, setOpen] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  useEffect(() => {
    api<Rules>("/lap-rules")
      .then((r) => {
        setSaved(r);
        setRules(r);
      })
      .catch(() => {});
  }, []);
  if (!saved || !rules) return null;
  const set = (patch: Partial<Rules>) => setRules({ ...rules, ...patch });
  const toggle = (
    key: "offtrack" | "wall" | "car" | "kerb",
    title: string,
    hint: string,
  ) => (
    <label className="check-row">
      <input
        type="checkbox"
        checked={rules[key]}
        onChange={(e) => set({ [key]: e.target.checked })}
      />
      <span>
        {title}
        <small>{hint}</small>
      </span>
    </label>
  );
  async function save() {
    setBusy(true);
    setError("");
    try {
      const result = await api<Rules & { changed: number }>("/lap-rules", {
        method: "PUT",
        body: JSON.stringify(rules),
      });
      const { changed, ...now } = result;
      setSaved(now);
      setRules(now);
      setOpen(false);
      onSaved(
        changed
          ? `Zasady zapisane. Zmieniło się zaliczenie okrążeń: ${changed}.`
          : "Zasady zapisane. Żadne dotychczasowe okrążenie nie zmieniło wyniku.",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel lap-rules">
      <div className="panel-heading">
        <div>
          <span className="eyebrow">ZASADY</span>
          <h2>
            Kiedy okrążenie się liczy{" "}
            <Tip>
              Te zasady obowiązują wszędzie: w rankingu, rekordach, historii,
              analizie i na ekranie w trakcie jazdy. Zmiana przelicza także
              wcześniejsze okrążenia.
            </Tip>
          </h2>
        </div>
        {privileged && !open && (
          <button
            className="button secondary small"
            onClick={() => setOpen(true)}
          >
            <ListChecks size={14} />
            Zmień zasady
          </button>
        )}
      </div>
      <div className="panel-body">
        {!open ? (
          <p className="muted">{rulesText(saved)}</p>
        ) : (
          <>
            <p className="muted">Zaznacz, co unieważnia okrążenie:</p>
            {toggle(
              "offtrack",
              "Wyjazd poza tor",
              "Wyjazd mierzy gra: koło, które nie dotyka nawierzchni toru.",
            )}
            {rules.offtrack && (
              <label className="rule-detail">
                Poza torem może się znaleźć naraz
                <select
                  value={rules.tyres_out}
                  onChange={(e) => set({ tyres_out: Number(e.target.value) })}
                >
                  {wheels.map((w, n) => (
                    <option key={n} value={n}>
                      {w}
                      {n === 2 ? " (zasada gry)" : ""}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {toggle(
              "wall",
              "Uderzenie w barierę",
              "Tylko wyraźne uderzenie, nie otarcie o krawężnik.",
            )}
            {toggle(
              "car",
              "Kontakt z innym autem",
              "Ważne w sesjach grupowych z włączonymi kolizjami.",
            )}
            {toggle(
              "kerb",
              "Jazda po tarkach",
              "Do ćwiczeń precyzji. W zwykłej jeździe po tarkach się jeździ.",
            )}
            {rules.kerb && (
              <label className="rule-detail">
                Dozwolone najazdy na okrążenie
                <input
                  type="number"
                  min={0}
                  max={200}
                  value={rules.kerb_limit}
                  onChange={(e) => set({ kerb_limit: Number(e.target.value) })}
                />
              </label>
            )}
            <p className="muted small">
              Bariery, kontakty i tarki rozpoznaje stanowisko z Custom Shaders
              Patch. Najazdy na tarki są liczone od tej wersji stanowiska, więc
              starszych okrążeń ta zasada nie zmieni.
            </p>
            {error && (
              <div className="notice error" role="alert">
                {error}
              </div>
            )}
            <div className="dialog-actions">
              <button
                className="button secondary"
                onClick={() => {
                  setRules(saved);
                  setOpen(false);
                }}
              >
                Anuluj
              </button>
              <button
                className="button"
                disabled={busy}
                onClick={() => void save()}
              >
                {busy ? "Przeliczanie…" : "Zapisz i przelicz wyniki"}
              </button>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
