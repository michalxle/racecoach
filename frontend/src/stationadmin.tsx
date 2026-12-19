/** Zarządzanie stanowiskiem: nazwa i opis, podgląd i zmiana tokenu, usunięcie. */
import { useState } from "react";
import { Copy, Download, Eye, EyeOff, KeyRound, Trash2 } from "lucide-react";
import { api } from "./api";
import { confirmDialog } from "./dialogs";
import type { Action } from "./runs";
import type { Station } from "./types";
import { Dialog } from "./ui";

export function StationManage({
  station,
  action,
  pending,
  onClose,
}: {
  station: Station;
  action: Action;
  pending: boolean;
  onClose: () => void;
}) {
  const [name, setName] = useState(station.name);
  const [description, setDescription] = useState(station.description ?? "");
  const [limit, setLimit] = useState(
    station.max_strength == null ? "" : String(station.max_strength),
  );
  const [token, setToken] = useState<string | null>(null);
  const [visible, setVisible] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const demo = !!station.simulated;
  const base = `/stations/${encodeURIComponent(station.id)}`;

  async function showToken() {
    setError("");
    setBusy(true);
    try {
      setToken((await api<{ token: string }>(`${base}/token`)).token);
      setVisible(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function rotate() {
    if (
      !(await confirmDialog({
        title: "Wygenerować nowy token?",
        text: "Dotychczasowy przestanie działać od razu. Na stanowisku trzeba będzie wpisać nowy (http://127.0.0.1:31399/stanowisko).",
        confirm: "Wygeneruj nowy token",
        danger: true,
      }))
    )
      return;
    setError("");
    setBusy(true);
    try {
      const result = await api<{ token: string }>(`${base}/token`, {
        method: "POST",
        body: "{}",
      });
      setToken(result.token);
      setVisible(true);
      setNote(
        "Nowy token zapisany. Wpisz go na stanowisku – stary już nie działa.",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    if (!token) return;
    try {
      await navigator.clipboard.writeText(token);
      setNote("Token skopiowany do schowka.");
    } catch {
      setVisible(true);
      setNote("Schowek niedostępny – zaznacz token i skopiuj go ręcznie.");
    }
  }

  return (
    <Dialog
      title="Zarządzaj stanowiskiem"
      subtitle={station.name}
      onClose={onClose}
    >
      <form
        className="station-manage"
        onSubmit={async (e) => {
          e.preventDefault();
          const strength = limit === "" ? null : Number(limit);
          const now =
            station.max_strength ?? station.state.hardware?.max_strength ?? 25;
          // Większa moc bazy to większe ryzyko urazu, więc podniesienie limitu wymaga potwierdzenia.
          if (
            strength !== null &&
            strength > now &&
            !(await confirmDialog({
              title: `Podnieść limit mocy do ${strength}%?`,
              text: `Teraz limit to ${now}%. Kierownica może szarpnąć dużo mocniej i zrobić krzywdę. Limit w programie nie zastępuje wyłącznika awaryjnego.`,
              confirm: "Podnieś limit",
              danger: true,
            }))
          )
            return;
          void action(
            base,
            {
              name: name.trim(),
              description: description.trim(),
              max_strength: strength,
            },
            "Zapisano stanowisko.",
            "PATCH",
          );
        }}
      >
        <label>
          Nazwa stanowiska
          <input
            value={name}
            minLength={2}
            maxLength={100}
            required
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <label>
          Opis / lokalizacja
          <input
            value={description}
            maxLength={300}
            placeholder="np. sala 2, kierownica DD, monitor 27″"
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
        {!demo && (
          <label>
            Limit mocy bazy DD (%)
            <input
              type="number"
              min={0}
              max={100}
              value={limit}
              placeholder={`z uruchomienia stanowiska${
                station.state.hardware?.max_strength != null
                  ? ` (teraz ${station.state.hardware.max_strength}%)`
                  : ""
              }`}
              onChange={(e) => setLimit(e.target.value)}
            />
            <small className="muted">
              Najwyższa moc, jaką można ustawić z RaceCoach. Poza jazdą agent
              obniży też moc już ustawioną w bazie. Puste = limit podany przy
              starcie stanowiska.
            </small>
          </label>
        )}
        <button className="button small" disabled={pending}>
          Zapisz
        </button>
      </form>

      {!demo && (
        <section className="station-manage-block">
          <h3>
            <Download size={15} /> Wersja programu stanowiska
          </h3>
          <p className="muted">
            {station.version === "current"
              ? "Aktualna – taka sama jak w centrali."
              : station.version === "different"
                ? "Inna niż w centrali. Część nowych funkcji może nie działać, dopóki nie zaktualizujesz stanowiska."
                : "Nieznana – pojawi się, gdy stanowisko się połączy."}
          </p>
          {station.version === "different" && (
            <div className="station-manage-actions">
              <button
                type="button"
                className="button small"
                disabled={
                  pending ||
                  !station.online ||
                  station.state.game !== "idle" ||
                  !!station.attempt
                }
                title={
                  !station.online
                    ? "Stanowisko jest offline"
                    : station.state.game !== "idle" || station.attempt
                      ? "Poczekaj na koniec jazdy"
                      : undefined
                }
                onClick={() =>
                  void action(
                    `${base}/update`,
                    {},
                    "Aktualizacja zlecona. Stanowisko zniknie na chwilę i wróci w nowej wersji.",
                  )
                }
              >
                <Download size={14} /> Zaktualizuj stanowisko
              </button>
            </div>
          )}
        </section>
      )}

      <section className="station-manage-block">
        <h3>
          <KeyRound size={15} /> Token stanowiska
        </h3>
        {demo ? (
          <p className="muted">Stanowisko demonstracyjne nie ma tokenu.</p>
        ) : (
          <>
            {token ? (
              <div className="token-row">
                <input
                  className="mono"
                  readOnly
                  type={visible ? "text" : "password"}
                  value={token}
                  onFocus={(e) => e.target.select()}
                  aria-label="Token stanowiska"
                />
                <button
                  type="button"
                  className="icon-button"
                  title={visible ? "Ukryj" : "Pokaż"}
                  onClick={() => setVisible(!visible)}
                >
                  {visible ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
                <button
                  type="button"
                  className="icon-button"
                  title="Kopiuj"
                  onClick={() => void copy()}
                >
                  <Copy size={15} />
                </button>
              </div>
            ) : (
              <p className="muted">
                {station.token_stored
                  ? "Token jest zapisany zaszyfrowany w centrali. Pokaż go, żeby wpisać na stanowisku."
                  : "Ten token powstał przed zapisem do podglądu – wygeneruj nowy, żeby móc go później pokazać."}
              </p>
            )}
            <div className="station-manage-actions">
              {station.token_stored && !token && (
                <button
                  type="button"
                  className="button secondary small"
                  disabled={busy}
                  onClick={() => void showToken()}
                >
                  <Eye size={14} /> Pokaż / kopiuj
                </button>
              )}
              <button
                type="button"
                className="button secondary small"
                disabled={busy}
                onClick={() => void rotate()}
              >
                <KeyRound size={14} /> Wygeneruj nowy token
              </button>
            </div>
            <p className="muted small">
              Token wpisuje się raz na stanowisku:
              http://127.0.0.1:31399/stanowisko (START-Stanowisko.bat otwiera tę
              stronę). Każdy podgląd trafia do dziennika zdarzeń.
            </p>
          </>
        )}
        {note && <div className="notice">{note}</div>}
        {error && (
          <div className="notice error" role="alert">
            {error}
          </div>
        )}
      </section>

      {!demo && (
        <section className="station-manage-block danger">
          <h3>
            <Trash2 size={15} /> Usuń stanowisko
          </h3>
          <p className="muted">
            Token przestaje działać od razu. Przejazdy i analizy z tego
            stanowiska zostają w historii.
          </p>
          {confirmDelete ? (
            <div className="station-manage-actions">
              <button
                type="button"
                className="button danger small"
                disabled={pending}
                onClick={() =>
                  void action(base, {}, "Usunięto stanowisko.", "DELETE").then(
                    onClose,
                  )
                }
              >
                Tak, usuń „{station.name}”
              </button>
              <button
                type="button"
                className="button secondary small"
                onClick={() => setConfirmDelete(false)}
              >
                Anuluj
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="button secondary small"
              disabled={!!station.attempt}
              title={
                station.attempt
                  ? "Na stanowisku trwa albo czeka sesja"
                  : undefined
              }
              onClick={() => setConfirmDelete(true)}
            >
              <Trash2 size={14} /> Usuń stanowisko…
            </button>
          )}
        </section>
      )}
    </Dialog>
  );
}
