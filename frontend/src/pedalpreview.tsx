/** Podgląd osi na żywo: od razu widać, czy pedał działa we właściwą stronę, zanim ruszy gra. */
import { useEffect, useState } from "react";
import { AXES, pedalValue } from "./bindings";
import type { Sections } from "./bindings";

type Reading = { product_guid: string; state: { axes: number[] } | null };

export function PedalPreview({
  sections,
  read,
  onClose,
}: {
  sections: Sections;
  read: () => Promise<Reading[]>;
  onClose: (error?: string) => void;
}) {
  const [devices, setDevices] = useState<Reading[] | null>(null);
  useEffect(() => {
    let open = true;
    const until = Date.now() + 90_000;
    void (async () => {
      while (open) {
        try {
          const next = await read();
          if (open) setDevices(next);
        } catch (e) {
          if (open) onClose((e as Error).message);
          return;
        }
        if (Date.now() > until) return open && onClose();
        await new Promise((r) => setTimeout(r, 100));
      }
    })();
    return () => {
      open = false;
    };
    // Odczyt trwa do zamknięcia podglądu; zmiany zakresu liczą się przy rysowaniu.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const rows = AXES.filter(([id]) => {
    const s = sections[id] ?? {};
    return (s.JOY ?? "-1") !== "-1" && (s.AXLE ?? "-1") !== "-1";
  });
  return (
    <div className="pedal-preview">
      <p>
        Wciśnij i przytrzymaj każdy pedał. Pasek ma rosnąć przy wciskaniu i
        wracać do 0% po puszczeniu. Jeśli jest odwrotnie, kliknij „Odwróć”.
      </p>
      {rows.length === 0 && <p className="muted">Nie przypisano żadnej osi.</p>}
      {rows.map(([id, label]) => {
        const s = sections[id];
        const raw = devices?.find(
          (d) => d.product_guid.toUpperCase() === s.JOY.toUpperCase(),
        )?.state?.axes[Number(s.AXLE)];
        const value =
          raw === undefined
            ? null
            : id === "STEER"
              ? raw
              : pedalValue(raw, s.MIN, s.MAX);
        return (
          <div key={id} className="pedal-row">
            <span>{label}</span>
            <div className="progress-track">
              <i style={{ width: `${(value ?? 0) * 100}%` }} />
            </div>
            <strong>
              {value === null ? "—" : `${Math.round(value * 100)}%`}
            </strong>
          </div>
        );
      })}
      <p className="muted">
        Odczyt odświeża się co ok. 2 sekundy. Przed pierwszym ruchem pedał może
        pokazywać złą wartość.
      </p>
    </div>
  );
}
