/** Konfiguracje stanowisk: jeden zestaw sterowania i bazy DD dla wielu stanowisk. */
import { useCallback, useEffect, useState } from "react";
import { Copy, Pencil, Plus, Trash2 } from "lucide-react";
import { api, post } from "./api";
import { askText, confirmDialog } from "./dialogs";

type Notify = (text: string, error?: boolean) => void;
export type StationConfig = {
  id: string;
  name: string;
  updated: number;
  stations: { id: string; name: string }[];
};

export function useStationConfigs(enabled: boolean) {
  const [configs, setConfigs] = useState<StationConfig[]>([]);
  const load = useCallback(
    () =>
      enabled
        ? api<StationConfig[]>("/station-configs")
            .then(setConfigs)
            .catch(() => {})
        : Promise.resolve(),
    [enabled],
  );
  useEffect(() => void load(), [load]);
  return [configs, load] as const;
}

/** Wybór konfiguracji do edycji, jej stanowiska, nowa, kopia, nazwa i usunięcie. */
export function ConfigManager({
  configs,
  selected,
  onSelect,
  stations,
  stationId,
  reload,
  notify,
}: {
  configs: StationConfig[];
  selected: string;
  onSelect: (id: string) => void;
  stations: { id: string; name: string }[];
  /** Stanowisko, z którego obecnych ustawień powstaje nowa konfiguracja. */
  stationId: string;
  reload: () => Promise<void>;
  notify: Notify;
}) {
  const current = configs.find((c) => c.id === selected);
  const run = (action: () => Promise<unknown>, done: string) =>
    action()
      .then(() => notify(done))
      .catch((e: Error) => notify(e.message, true))
      .finally(() => void reload());
  async function create(source: { station_id?: string; config_id?: string }) {
    const from = stations.find((s) => s.id === source.station_id)?.name;
    const name = await askText({
      title: source.config_id ? "Kopia konfiguracji" : "Nowa konfiguracja",
      text: source.config_id
        ? `Na wzór „${current?.name}”.`
        : `Zacznie od obecnych ustawień stanowiska ${from ?? ""}. Potem wybierzesz, które stanowiska z niej korzystają.`,
      confirm: "Utwórz",
      input: {
        label: "Nazwa",
        placeholder: "np. Kierownica Formula, klasa GT3",
        minLength: 2,
        maxLength: 60,
      },
    });
    if (!name) return;
    try {
      const made = await post<{ id: string }>("/station-configs", {
        name,
        ...source,
      });
      await reload();
      onSelect(made.id);
      notify(`Utworzono konfigurację „${name}”.`);
    } catch (e) {
      notify((e as Error).message, true);
    }
  }
  async function rename() {
    const name = await askText({
      title: "Zmień nazwę konfiguracji",
      confirm: "Zapisz",
      input: {
        label: "Nazwa",
        value: current!.name,
        minLength: 2,
        maxLength: 60,
      },
    });
    if (name)
      await run(
        () =>
          api(`/station-configs/${selected}`, {
            method: "PATCH",
            body: JSON.stringify({ name }),
          }),
        "Zmieniono nazwę.",
      );
  }
  async function remove() {
    const yes = await confirmDialog({
      title: `Usunąć „${current!.name}”?`,
      text: "Ustawień tej konfiguracji nie da się odzyskać.",
      confirm: "Usuń konfigurację",
      danger: true,
    });
    if (yes)
      await run(async () => {
        await api(`/station-configs/${selected}`, { method: "DELETE" });
        onSelect("");
      }, "Konfiguracja usunięta.");
  }
  return (
    <div className="config-manager">
      <div className="config-pick">
        <label>
          Konfiguracja
          <select value={selected} onChange={(e) => onSelect(e.target.value)}>
            <option value="">Wybierz konfigurację</option>
            {configs.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          className="button secondary small"
          disabled={!stationId}
          onClick={() => void create({ station_id: stationId })}
        >
          <Plus size={14} />
          Nowa
        </button>
        {current && (
          <>
            <button
              type="button"
              className="text-button"
              onClick={() => void create({ config_id: current.id })}
            >
              <Copy size={14} />
              Kopiuj
            </button>
            <button
              type="button"
              className="text-button"
              onClick={() => void rename()}
            >
              <Pencil size={14} />
              Zmień nazwę
            </button>
            <button
              type="button"
              className="text-button"
              onClick={() => void remove()}
            >
              <Trash2 size={14} />
              Usuń
            </button>
          </>
        )}
      </div>
      {current && (
        <fieldset className="config-stations">
          <legend>Stanowiska, które z niej korzystają</legend>
          {stations.map((s) => {
            const here = current.stations.some((x) => x.id === s.id);
            const other = configs.find(
              (c) =>
                c.id !== current.id && c.stations.some((x) => x.id === s.id),
            );
            return (
              <label className="check-row" key={s.id}>
                <input
                  type="checkbox"
                  checked={here}
                  onChange={() =>
                    void run(
                      () =>
                        api(`/stations/${encodeURIComponent(s.id)}/config`, {
                          method: "PUT",
                          body: JSON.stringify({
                            config_id: here ? null : current.id,
                          }),
                        }),
                      here
                        ? `${s.name} wraca do własnych ustawień.`
                        : `${s.name} korzysta teraz z „${current.name}”.`,
                    )
                  }
                />
                <span>
                  {s.name}
                  {other && <small>teraz: {other.name}</small>}
                </span>
              </label>
            );
          })}
        </fieldset>
      )}
    </div>
  );
}
