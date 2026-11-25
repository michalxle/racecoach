/** Analiza w panelu instruktora z możliwością wspólnej analizy na ekranie wybranego stanowiska. */
import { useEffect, useRef, useState } from "react";
import type { ComponentProps } from "react";
import { MonitorPlay, X } from "lucide-react";
import { Report } from "./attempts";
import { useReviewSync } from "./review";

type ReportProps = ComponentProps<typeof Report>;

export function InstructorReport(props: Omit<ReportProps, "sync" | "toolbar">) {
  const online = props.data.stations.filter((s) => s.online);
  const [station, setStation] = useState("");
  const chosen = station || online[0]?.id || "";
  const [watching, setWatching] = useState("");
  const review = useReviewSync(
    watching ? `/stations/${watching}/review` : null,
    "instructor",
  );
  const active = !!watching && !!review.state?.active;
  const name = props.data.stations.find((s) => s.id === watching)?.name;
  const starting = useRef(false);
  useEffect(() => {
    // Pierwszy zapis po przełączeniu na stanowisko: pokaże ten sam przejazd co panel.
    if (!watching || !starting.current) return;
    starting.current = false;
    review.publish({
      active: true,
      attempt_id: props.selectedId || null,
      lap: null,
      reference_id: null,
      reference_lap: null,
      section: null,
    });
  }, [watching, review.publish]);
  function start() {
    if (!chosen) return;
    if (watching === chosen) {
      review.publish({ active: true, attempt_id: props.selectedId || null });
      return;
    }
    starting.current = true;
    setWatching(chosen);
  }
  const toolbar = (
    <div className={`review-bar panel ${active ? "on" : ""}`}>
      <MonitorPlay size={18} />
      {active ? (
        <>
          <span>
            <strong>Wspólna analiza na stanowisku {name}.</strong> Kursant widzi
            to samo co Ty i może sam przełączać okrążenia oraz sekcje.
          </span>
          <button
            className="button secondary small"
            onClick={() => {
              review.publish({ active: false });
              setTimeout(() => setWatching(""), 300);
            }}
          >
            <X size={13} />
            Zakończ wspólną analizę
          </button>
        </>
      ) : (
        <>
          <span>Omów przejazd razem z kursantem na ekranie stanowiska.</span>
          <select
            aria-label="Stanowisko do wspólnej analizy"
            value={chosen}
            onChange={(e) => setStation(e.target.value)}
            disabled={!online.length}
          >
            {!online.length && <option value="">Brak stanowisk online</option>}
            {online.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
          <button className="button small" disabled={!chosen} onClick={start}>
            Pokaż na stanowisku
          </button>
        </>
      )}
    </div>
  );
  return (
    <Report
      {...props}
      toolbar={toolbar}
      sync={
        active ? { incoming: review.incoming, publish: review.publish } : null
      }
    />
  );
}
