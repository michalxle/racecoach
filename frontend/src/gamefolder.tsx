/** Folder Assetto Corsa na komputerze centrali: stąd panel bierze zdjęcia aut. */
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api } from "./api";

type Game = {
  dir: string;
  chosen: string;
  source: "settings" | "env" | "auto" | null;
  found: boolean;
  cars: number;
};

export function GameFolder({
  notify,
}: {
  notify: (text: string, error?: boolean) => void;
}) {
  const [game, setGame] = useState<Game | null>(null),
    [dir, setDir] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    let current = true;
    api<Game>("/game")
      .then((g) => {
        if (!current) return;
        setGame(g);
        setDir(g.chosen || g.dir);
      })
      .catch(() => {});
    return () => {
      current = false;
    };
  }, []);
  if (!game) return null;
  async function save(value: string) {
    setBusy(true);
    try {
      const g = await api<Game>("/game", {
        method: "PUT",
        body: JSON.stringify({ dir: value }),
      });
      setGame(g);
      setDir(g.chosen || g.dir);
      notify(
        g.found
          ? `Folder gry działa. Aut ze zdjęciem: ${g.cars}.`
          : "Nie znaleziono gry. Wskaż jej folder.",
        !g.found,
      );
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel game-folder">
      <div className="panel-heading">
        <h2>Zdjęcia aut</h2>
        <span className="muted">
          {game.found
            ? `Aut ze zdjęciem: ${game.cars}${game.source === "auto" ? " · folder znaleziony w Steam" : ""}`
            : "Nie znaleziono Assetto Corsa na tym komputerze"}
        </span>
      </div>
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          void save(dir);
        }}
      >
        <label>
          Folder gry na komputerze centrali
          <input
            value={dir}
            maxLength={500}
            placeholder="np. D:\SteamLibrary\steamapps\common\assettocorsa"
            onChange={(e) => setDir(e.target.value)}
          />
        </label>
        <button className="button secondary" disabled={busy || !dir.trim()}>
          Zapisz folder
        </button>
        {game.chosen && (
          <button
            type="button"
            className="text-button"
            disabled={busy}
            onClick={() => void save("")}
          >
            Znajdź sam
          </button>
        )}
      </form>
    </section>
  );
}
