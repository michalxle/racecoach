/** Zgoda instruktora na ustawienia bazy DD: prośba kursanta i decyzja w panelu instruktora. Zgoda należy do osoby, nie do stanowiska. */
import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Check, Lock, LockOpen, X } from "lucide-react";
import { api, post } from "./api";
import { askText } from "./dialogs";
import { Button } from "./ui";

type Notify = (text: string, error?: boolean) => void;
type Access = {
  status: "open" | "pending" | "rejected" | "locked";
  until: number | null;
  reason: string;
};
type Row = Access & {
  trainee_id: string;
  trainee_name: string;
  place: string;
  updated: number;
};

const until = (t: number | null) =>
  t
    ? new Intl.DateTimeFormat("pl-PL", {
        hour: "2-digit",
        minute: "2-digit",
      }).format(new Date(t * 1000))
    : "";

function usePoll<T>(path: string, ms = 3000) {
  const [value, setValue] = useState<T | null>(null);
  const load = useCallback(
    () =>
      api<T>(path)
        .then(setValue)
        .catch(() => undefined),
    [path],
  );
  useEffect(() => {
    setValue(null);
    void load();
    const timer = setInterval(() => void load(), ms);
    return () => clearInterval(timer);
  }, [load, ms]);
  return [value, setValue, load] as const;
}

/** Ustawienia bazy DD widoczne dopiero po zgodzie instruktora dla tej osoby. */
export function WheelGate({
  traineeId,
  notify,
  children,
}: {
  traineeId: string;
  notify: Notify;
  children: ReactNode;
}) {
  const path = `/trainees/${encodeURIComponent(traineeId)}/wheel-access`;
  const [access, setAccess] = usePoll<Access>(path);
  const [busy, setBusy] = useState(false);
  async function ask() {
    setBusy(true);
    try {
      setAccess(await post<Access>(path));
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  if (access?.status === "open")
    return (
      <>
        <div className="notice wheel-open" role="status">
          <LockOpen size={16} />
          Instruktor odblokował ustawienia bazy DD do {until(access.until)}.
        </div>
        {children}
      </>
    );
  return (
    <section className="panel controls-section">
      <h2>Baza kierownicy (jak w DD Control)</h2>
      <p className="muted">
        Moc, kąt obrotu i efekty samej bazy. Zmienisz je za zgodą instruktora,
        bo zbyt duża siła może zrobić krzywdę. Zapisane ustawienia zostają Twoje
        i działają na każdym stanowisku z taką samą bazą.
      </p>
      {access?.status === "rejected" && (
        <div className="notice warning">
          Instruktor odmówił{access.reason ? `: ${access.reason}` : "."}
        </div>
      )}
      <Button
        disabled={!access || busy || access.status === "pending"}
        onClick={() => void ask()}
      >
        <Lock size={15} />
        {access?.status === "pending"
          ? "Czekamy na zgodę instruktora…"
          : "Poproś o odblokowanie"}
      </Button>
    </section>
  );
}

/** Baner instruktora: prośby o odblokowanie bazy DD i zgody, które jeszcze trwają. */
export function WheelRequests({
  notify,
  onNew,
}: {
  notify: Notify;
  /** Sygnał dźwiękowy nowej prośby. */
  onNew: () => void;
}) {
  const [rows, , load] = usePoll<Row[]>("/wheel-access");
  const [minutes, setMinutes] = useState<Record<string, string>>({}),
    [busy, setBusy] = useState("");
  const seen = useRef(new Set<string>());
  useEffect(() => {
    const pending = (rows ?? []).filter((r) => r.status === "pending");
    if (pending.some((r) => !seen.current.has(r.trainee_id + r.updated)))
      onNew();
    seen.current = new Set(pending.map((r) => r.trainee_id + r.updated));
  }, [rows, onNew]);
  async function decide(row: Row, what: string, body: unknown, done: string) {
    setBusy(row.trainee_id);
    try {
      await post(
        `/trainees/${encodeURIComponent(row.trainee_id)}/wheel-access/${what}`,
        body,
      );
      notify(done);
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy("");
      await load();
    }
  }
  async function reject(row: Row) {
    const reason = await askText({
      title: "Odmów zmiany ustawień bazy",
      text: `${row.trainee_name} zobaczy powód przy ustawieniach bazy.`,
      confirm: "Odmów",
      input: {
        label: "Powód dla kursanta (opcjonalnie)",
        suggestions: ["Ustawimy to razem", "Najpierw przejazd próbny"],
      },
    });
    if (reason !== null)
      void decide(row, "reject", { reason }, "Odmówiono zmiany ustawień bazy.");
  }
  if (!rows?.length) return null;
  return (
    <section className="panel ride-requests" aria-live="polite">
      {rows.map((r) => {
        const time = minutes[r.trainee_id] ?? "60",
          valid = Number(time) >= 5 && Number(time) <= 1440;
        return r.status === "pending" ? (
          <div className="ride-row" key={r.trainee_id}>
            <Lock size={18} />
            <span>
              <strong>{r.trainee_name}</strong> prosi o odblokowanie ustawień
              bazy DD
              <small>
                {r.place ? `Przy stanowisku: ${r.place}. ` : ""}Zgoda działa dla
                tej osoby na każdym stanowisku.
              </small>
            </span>
            <label className="wheel-minutes">
              Na ile minut
              <input
                type="number"
                min={5}
                max={1440}
                step={5}
                value={time}
                onChange={(e) =>
                  setMinutes({ ...minutes, [r.trainee_id]: e.target.value })
                }
              />
            </label>
            <button
              className="button small"
              disabled={!!busy || !valid}
              title={valid ? undefined : "Od 5 do 1440 minut"}
              onClick={() =>
                void decide(
                  r,
                  "grant",
                  { minutes: Math.round(Number(time)) },
                  `Odblokowano ustawienia bazy: ${r.trainee_name}, ${time} min.`,
                )
              }
            >
              <Check size={14} /> Zezwól
            </button>
            <button
              className="button secondary small"
              disabled={!!busy}
              onClick={() => void reject(r)}
            >
              <X size={14} /> Odmów
            </button>
          </div>
        ) : (
          <div className="ride-row" key={r.trainee_id}>
            <LockOpen size={18} />
            <span>
              <strong>{r.trainee_name}</strong> może zmieniać ustawienia bazy DD
              do {until(r.until)}
            </span>
            <button
              className="button secondary small"
              disabled={!!busy}
              onClick={() =>
                void decide(r, "revoke", {}, "Ustawienia bazy zablokowane.")
              }
            >
              <Lock size={14} /> Zablokuj
            </button>
          </div>
        );
      })}
    </section>
  );
}
