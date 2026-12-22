/** Scenariusze treningowe: lista, edycja, archiwum i przenoszenie pozycji planów. */
import { CarThumb } from "./cars";
import { useState } from "react";
import {
  ArrowDownToLine,
  ArrowRight,
  Gauge,
  Plus,
  SlidersHorizontal,
  Trash2,
  X,
} from "lucide-react";
import { api, post, statusNames } from "./api";
import { confirmDialog } from "./dialogs";
import type { Data } from "./types";
import { TrackMap } from "./visuals";
import { carSettingsSummary } from "./content";
import { modeName, weatherName, Empty, Button, PageIntro, Dialog } from "./ui";
import type { Modal, OpenItem, Migration } from "./ui";
import { Search } from "lucide-react";
import { filterScenarios, matches, noFilter } from "./listing";
import type { ScenarioFilter } from "./listing";
import { ScenarioFilters } from "./picker";

export function Exercises({
  data,
  onModal,
  action,
  pending,
  refresh,
  notify,
  onMigrate,
}: {
  data: Data;
  onModal: (m: Modal) => void;
  action: (path: string, body?: unknown, message?: string) => Promise<void>;
  pending: boolean;
  refresh: () => Promise<void>;
  notify: (text: string, error?: boolean) => void;
  onMigrate: (migration: Migration) => void;
}) {
  const [showArchived, setShowArchived] = useState(false);
  const archivedCount = data.exercises.filter((e) => e.archived).length;
  const [query, setQuery] = useState(""),
    [filter, setFilter] = useState<ScenarioFilter>(noFilter);
  const shelf = data.exercises.filter((e) => showArchived || !e.archived);
  const visible = filterScenarios(shelf, filter).filter((e) =>
    matches(
      query,
      `${e.title} ${e.track_name} ${data.carNames[e.car] ?? e.car} ${e.car}`,
    ),
  );
  async function removeTrack(t: Data["tracks"][number]) {
    if (
      !(await confirmDialog({
        title: "Usunąć mapę toru?",
        text: `„${t.name}” – mapa pobierze się ponownie ze stanowiska, gdy będzie potrzebna.`,
        confirm: "Usuń mapę",
        danger: true,
      }))
    )
      return;
    try {
      await api(`/tracks/${t.id}`, { method: "DELETE" });
      await refresh();
      notify(
        "Mapa toru usunięta. Pobierze się ponownie, gdy będzie potrzebna.",
      );
    } catch (err) {
      notify((err as Error).message, true);
    }
  }
  async function remove(e: Data["exercises"][number]) {
    const history = (e.runs ?? 0) > 0;
    if (
      !(await confirmDialog(
        history
          ? {
              title: "Przenieść do archiwum?",
              text: `„${e.title}” ma już przejazdy albo pozycje w planach. Historia zostanie zachowana.`,
              confirm: "Przenieś do archiwum",
            }
          : {
              title: "Usunąć scenariusz?",
              text: `„${e.title}” nie ma przejazdów, więc zniknie na stałe.`,
              confirm: "Usuń scenariusz",
              danger: true,
            },
      ))
    )
      return;
    try {
      const result = await api<{ archived: boolean }>(`/exercises/${e.id}`, {
        method: "DELETE",
      });
      await refresh();
      notify(
        result.archived
          ? "Scenariusz przeniesiony do archiwum. Historia przejazdów została zachowana."
          : "Scenariusz usunięty.",
      );
    } catch (err) {
      notify((err as Error).message, true);
    }
  }
  return (
    <>
      <PageIntro title="Scenariusze">
        <Button secondary onClick={() => onModal({ kind: "import" })}>
          <ArrowDownToLine size={16} />
          Importuj tor
        </Button>
        <Button secondary onClick={() => onModal({ kind: "quick" })}>
          <Gauge size={16} />
          Szybki przejazd
        </Button>
        <Button onClick={() => onModal({ kind: "exercise" })}>
          <Plus size={16} />
          Nowy scenariusz
        </Button>
      </PageIntro>
      {archivedCount > 0 && (
        <label className="toggle-archived">
          <input
            type="checkbox"
            checked={showArchived}
            onChange={(e) => setShowArchived(e.target.checked)}
          />
          Pokaż archiwalne ({archivedCount})
        </label>
      )}
      {data.exercises.length > 0 && (
        <div className="panel scenario-toolbar">
          <div className="ss-search">
            <Search size={15} />
            <input
              aria-label="Szukaj scenariusza"
              placeholder="Szukaj po nazwie, torze albo aucie…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <ScenarioFilters
            data={data}
            list={shelf}
            value={filter}
            onChange={(patch) => setFilter({ ...filter, ...patch })}
          />
          <span className="muted">
            {visible.length} z {shelf.length}
          </span>
        </div>
      )}
      {data.exercises.length > 0 && !visible.length && (
        <p className="muted">Żaden scenariusz nie pasuje do wyszukiwania.</p>
      )}
      <div className="exercise-grid">
        {visible.map((e) => {
          const track = data.tracks.find((t) => t.id === e.track_id);
          return (
            <section
              key={e.id}
              className={`panel exercise-card${e.archived ? " archived" : ""}`}
            >
              {track && <TrackMap track={track} compact />}
              <div className="exercise-body">
                <div className="eyebrow">
                  {e.archived ? "ARCHIWUM · " : ""}
                  {modeName(e.mode)} · REWIZJA {e.revision}
                  {e.runs ? ` · ${e.runs} SESJI` : ""}
                </div>
                <div className="with-car">
                  <CarThumb car={e.car} large />
                  <div>
                    <h2>{e.title}</h2>
                    <p>
                      {e.track_name} · {data.carNames[e.car] ?? e.car}
                    </p>
                  </div>
                </div>
                <div className="exercise-values">
                  <div>
                    <span>Temperatura</span>
                    <strong>
                      {e.conditions.air_temp}°C / {e.conditions.road_temp}°C
                    </strong>
                  </div>
                  <div>
                    <span>Przyczepność</span>
                    <strong>{Math.round(e.conditions.grip * 100)}%</strong>
                  </div>
                  <div>
                    <span>Warunki</span>
                    <strong>
                      {weatherName(e.conditions.weather)}
                      {e.conditions.rain
                        ? ` · deszcz ${Math.round(e.conditions.rain * 100)}%`
                        : ""}
                    </strong>
                  </div>
                  <div>
                    <span>Czas sesji</span>
                    <strong>
                      {e.duration} min · {e.conditions.time}
                    </strong>
                  </div>
                  {e.drill && (
                    <div>
                      <span>Ćwiczony odcinek</span>
                      <strong>{e.drill.name}</strong>
                    </div>
                  )}
                  {e.car_settings && (
                    <div>
                      <span>Auto</span>
                      <strong>{carSettingsSummary(e.car_settings)}</strong>
                    </div>
                  )}
                </div>
                <div className="exercise-actions">
                  {e.archived && e.successor_id && (
                    <button
                      className="button secondary small"
                      onClick={async () => {
                        const items = await api<OpenItem[]>(
                          `/exercises/${e.id}/open-items`,
                        );
                        if (!items.length)
                          notify(
                            "Ta wersja nie ma niezaczętych pozycji planów do przeniesienia.",
                          );
                        else
                          onMigrate({
                            from: e.id,
                            to: e.successor_id!,
                            items,
                          });
                      }}
                    >
                      <ArrowRight size={14} />
                      Pozycje planów
                    </button>
                  )}
                  {e.archived ? (
                    <button
                      className="button secondary small"
                      disabled={pending}
                      onClick={() =>
                        action(
                          `/exercises/${e.id}/restore`,
                          {},
                          "Scenariusz przywrócony z archiwum.",
                        )
                      }
                    >
                      Przywróć
                    </button>
                  ) : (
                    <>
                      <button
                        className="button secondary small"
                        onClick={() => onModal({ kind: "exercise", id: e.id })}
                      >
                        <SlidersHorizontal size={14} />
                        Edytuj
                      </button>
                      <button
                        className="button secondary small"
                        disabled={pending}
                        onClick={() => remove(e)}
                      >
                        <X size={14} />
                        {(e.runs ?? 0) > 0 ? "Archiwizuj" : "Usuń"}
                      </button>
                    </>
                  )}
                </div>
              </div>
            </section>
          );
        })}
      </div>
      {!data.exercises.length && (
        <section className="panel">
          <Empty title="Zbuduj katalog ćwiczeń">
            Wybierz „Nowy scenariusz” – tory i auta pochodzą z gry na
            stanowiskach. Do jednorazowej jazdy użyj „Szybki przejazd”.
          </Empty>
        </section>
      )}
      {data.tracks.length > 0 && (
        <details className="more-options track-list">
          <summary>
            Mapy torów w centrali
            <span className="muted">{data.tracks.length}</span>
          </summary>
          <div className="account-list">
            {data.tracks.map((t) => (
              <div key={t.id}>
                <span>
                  <strong>{t.name}</strong>{" "}
                  <small>
                    {t.layout || "pełna pętla"} · {(t.length / 1000).toFixed(2)}{" "}
                    km
                  </small>
                </span>
                <button
                  className="icon-button"
                  aria-label={`Usuń tor ${t.name}`}
                  title="Usuń mapę toru (tylko nieużywaną)"
                  onClick={() => void removeTrack(t)}
                >
                  <Trash2 size={15} />
                </button>
              </div>
            ))}
          </div>
        </details>
      )}
    </>
  );
}

/** Świadomy wybór pozycji planów przenoszonych na nową rewizję scenariusza (audyt A01). */
export function MigrationDialog({
  migration,
  onClose,
  onDone,
}: {
  migration: Migration;
  onClose: () => void;
  onDone: (count: number) => Promise<void>;
}) {
  const [chosen, setChosen] = useState<string[]>([]),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function save() {
    setBusy(true);
    setError("");
    try {
      if (chosen.length)
        await post(`/exercises/${migration.from}/migrate`, {
          to: migration.to,
          plan_item_ids: chosen,
        });
      await onDone(chosen.length);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog
      title="Pozycje planów a nowa wersja"
      subtitle="Przeniesione pozycje będzie trzeba przejechać w nowej wersji. Wcześniejsze próby nie zaliczą nowej wersji."
      onClose={onClose}
    >
      <p className="muted">
        Te pozycje planów wskazują poprzednią wersję scenariusza i nie są
        jeszcze zaczęte. Zaznacz te, które mają przejść na nową wersję.
        Niezaznaczone zostaną przy wersji archiwalnej (bez możliwości startu,
        dopóki jej nie przywrócisz).
      </p>
      {migration.items.map((i) => (
        <label className="check-row" key={i.id}>
          <input
            type="checkbox"
            checked={chosen.includes(i.id)}
            onChange={(e) =>
              setChosen(
                e.target.checked
                  ? [...chosen, i.id]
                  : chosen.filter((x) => x !== i.id),
              )
            }
          />
          <span>
            {i.trainee_name} · {i.sequence}. {i.title}
            <small>
              {i.plan_title} · {statusNames[i.status] || i.status}
            </small>
          </span>
        </label>
      ))}
      <button
        type="button"
        className="text-button"
        onClick={() => setChosen(migration.items.map((i) => i.id))}
      >
        Zaznacz wszystkie
      </button>
      {error && (
        <div className="notice error" role="alert">
          {error}
        </div>
      )}
      <div className="dialog-actions">
        <button type="button" className="button secondary" onClick={onClose}>
          Zostaw przy starej wersji
        </button>
        <button className="button" disabled={busy} onClick={save}>
          {busy
            ? "Zapisywanie…"
            : chosen.length
              ? `Przenieś zaznaczone (${chosen.length})`
              : "Nie przenoś"}
          <ArrowRight size={16} />
        </button>
      </div>
    </Dialog>
  );
}
