/** Kopie bazy: lista, kopia na żądanie, drugi folder i odtwarzanie danych. */
import { useCallback, useEffect, useState } from "react";
import { DatabaseBackup, Download, RotateCcw, Trash2 } from "lucide-react";
import { api, date, post } from "./api";
import { askText, confirmDialog, Tip } from "./dialogs";
import { Button, Dialog, Empty } from "./ui";

type Notify = (text: string, error?: boolean) => void;
type Copy = {
  name: string;
  kind: "daily" | "update" | "manual" | "restore";
  places: ("main" | "second")[];
  size: number;
  created: number;
};
type State = {
  items: Copy[];
  second: string;
  folder: string;
  last: number | null;
  warning: string;
};
type Change = { name: string; lost: number; back: number };

const kinds: Record<Copy["kind"], string> = {
  daily: "Codzienna",
  update: "Przed aktualizacją",
  manual: "Ręczna",
  restore: "Przed odtworzeniem",
};
const megabytes = (bytes: number) =>
  `${(bytes / 1_000_000).toLocaleString("pl-PL", { maximumFractionDigits: 1 })} MB`;

/** Baner na każdej stronie instruktora, gdy ostatnia kopia się nie udała. */
export function BackupWarning({ onOpen }: { onOpen: () => void }) {
  const [warning, setWarning] = useState("");
  useEffect(() => {
    const load = () =>
      api<State>("/backups")
        .then((s) => setWarning(s.warning))
        .catch(() => {});
    void load();
    const timer = setInterval(load, 60_000);
    return () => clearInterval(timer);
  }, []);
  if (!warning) return null;
  return (
    <div className="notice warning backup-warning" role="alert">
      <span>
        <strong>Kopia danych:</strong> {warning}
      </span>
      <button className="text-button" onClick={onOpen}>
        Pokaż kopie
      </button>
    </div>
  );
}

export function Backups({ notify }: { notify: Notify }) {
  const [state, setState] = useState<State | null>(null),
    [second, setSecond] = useState(""),
    [busy, setBusy] = useState(false),
    [restoring, setRestoring] = useState<Copy | null>(null);
  const load = useCallback(async () => {
    const s = await api<State>("/backups");
    setState(s);
    setSecond(s.second);
  }, []);
  useEffect(() => {
    load().catch((e: Error) => notify(e.message, true));
  }, [load, notify]);
  async function run(action: () => Promise<string | void>) {
    setBusy(true);
    try {
      const text = await action();
      if (text) notify(text);
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
      await load().catch(() => {});
    }
  }
  async function remove(copy: Copy) {
    const yes = await confirmDialog({
      title: "Usunąć kopię?",
      text: `${kinds[copy.kind]} kopia z ${date(copy.created)} zniknie ze wszystkich folderów.`,
      confirm: "Usuń kopię",
      danger: true,
    });
    if (yes)
      await run(async () => {
        await api(`/backups/${copy.name}`, { method: "DELETE" });
        return "Kopia usunięta.";
      });
  }
  if (!state) return null;
  return (
    <section className="panel" id="kopie">
      <div className="panel-heading">
        <h2>
          Kopie danych{" "}
          <Tip>
            Centrala sama robi kopię raz dziennie i przed każdą aktualizacją.
            Zostaje 14 ostatnich dni i po jednej kopii z 8 wcześniejszych
            tygodni. Kopie ręczne usuwasz samodzielnie.
          </Tip>
        </h2>
        <Button
          disabled={busy}
          onClick={() =>
            void run(async () => {
              const made = await post<{ warning: string }>("/backups");
              return made.warning || "Kopia gotowa.";
            })
          }
        >
          <DatabaseBackup size={16} />
          Zrób kopię teraz
        </Button>
      </div>
      <form
        className="backup-folder"
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            await api("/backups/settings", {
              method: "PUT",
              body: JSON.stringify({ second }),
            });
            return second.trim()
              ? "Kolejne kopie trafią także do tego folderu."
              : "Kopie zostają tylko na centrali.";
          });
        }}
      >
        <label>
          Drugi folder na kopie (opcjonalnie)
          <input
            value={second}
            maxLength={400}
            placeholder="np. E:\Kopie RaceCoach"
            onChange={(e) => setSecond(e.target.value)}
          />
        </label>
        <button
          className="button secondary"
          disabled={busy || second === state.second}
        >
          Zapisz
        </button>
        <small className="muted">
          Pendrive, dysk sieciowy albo folder OneDrive – ścieżka na komputerze
          centrali. Chroni dane, gdy dysk centrali się zepsuje. Kopie na
          centrali: {state.folder}
        </small>
      </form>
      {state.warning && (
        <div className="notice warning backup-warning">{state.warning}</div>
      )}
      {state.items.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Dane z</th>
                <th>Rodzaj</th>
                <th>Gdzie</th>
                <th>Rozmiar</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {state.items.map((c) => (
                <tr key={c.name}>
                  <td>{date(c.created)}</td>
                  <td>{kinds[c.kind]}</td>
                  <td>
                    {c.places.length > 1
                      ? "Centrala i drugi folder"
                      : c.places[0] === "main"
                        ? "Centrala"
                        : "Drugi folder"}
                  </td>
                  <td>{megabytes(c.size)}</td>
                  <td>
                    <div className="row-actions">
                      <a
                        className="text-button"
                        href={`/api/backups/${c.name}/download`}
                      >
                        <Download size={14} />
                        Pobierz
                      </a>
                      <button
                        className="text-button"
                        disabled={busy}
                        onClick={() => setRestoring(c)}
                      >
                        <RotateCcw size={14} />
                        Odtwórz…
                      </button>
                      <button
                        className="icon-button"
                        aria-label={`Usuń kopię z ${date(c.created)}`}
                        disabled={busy}
                        onClick={() => void remove(c)}
                      >
                        <Trash2 size={16} />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty title="Nie ma jeszcze kopii">
          Pierwsza powstanie sama w ciągu kilku minut od uruchomienia centrali.
        </Empty>
      )}
      {restoring && (
        <Restore copy={restoring} onClose={() => setRestoring(null)} />
      )}
    </section>
  );
}

/** Co zniknie, potwierdzenie hasłem i powrót do logowania. */
function Restore({ copy, onClose }: { copy: Copy; onClose: () => void }) {
  const [changes, setChanges] = useState<Change[] | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    api<{ changes: Change[] }>(`/backups/${copy.name}`)
      .then((r) => setChanges(r.changes))
      .catch((e: Error) => setError(e.message));
  }, [copy.name]);
  async function restore() {
    const password = await askText({
      title: "Potwierdź hasłem",
      text: `Centrala wróci do danych z ${date(copy.created)}. Wszyscy zalogują się od nowa.`,
      confirm: "Odtwórz dane",
      danger: true,
      input: { label: "Twoje hasło", type: "password", minLength: 1 },
    });
    if (password === null) return;
    setBusy(true);
    setError("");
    try {
      await post(`/backups/${copy.name}/restore`, { password });
      location.reload();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  const lost = (changes ?? []).filter((c) => c.lost),
    back = (changes ?? []).filter((c) => c.back);
  const list = (rows: Change[], key: "lost" | "back") =>
    rows.map((c) => `${c.name}: ${c[key]}`).join(", ");
  return (
    <Dialog
      title={`Odtwórz dane z ${date(copy.created)}`}
      subtitle="Obecne dane zostaną najpierw zapisane w osobnej kopii, więc możesz do nich wrócić."
      onClose={onClose}
    >
      {!changes && !error && <p className="muted">Sprawdzam kopię…</p>}
      {changes && (
        <ul className="restore-changes">
          <li>
            <strong>Znikną:</strong>{" "}
            {lost.length ? list(lost, "lost") : "nic nowego nie ubędzie"}
          </li>
          <li>
            <strong>Wrócą:</strong>{" "}
            {back.length ? list(back, "back") : "nic usuniętego nie wróci"}
          </li>
          <li>
            Plany, ustawienia i oceny zmienione po tej dacie też wrócą do
            dawnego stanu.
          </li>
          <li>
            Stanowiska zostaną połączone – tokenów nie trzeba wpisywać ponownie.
          </li>
        </ul>
      )}
      {error && (
        <div className="notice error" role="alert">
          {error}
        </div>
      )}
      <div className="dialog-actions">
        <button className="button secondary" type="button" onClick={onClose}>
          Anuluj
        </button>
        <button
          className="button danger"
          type="button"
          disabled={!changes || busy}
          onClick={() => void restore()}
        >
          {busy ? "Odtwarzanie…" : "Odtwórz dane…"}
        </button>
      </div>
    </Dialog>
  );
}
