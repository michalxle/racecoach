/** Przebieg sesji na stanowiskach: etapy, stan każdego kursanta, powody problemów i jedna jasna akcja. */
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Flag,
  Play,
  RotateCcw,
  Square,
  X,
} from "lucide-react";
import { date } from "./api";
import { TalkButton } from "./talk";
import { Classification } from "./coaching";
import type { Data, Run } from "./types";
import { modeName } from "./ui";
import type { Modal } from "./ui";
import {
  LiveRunMap,
  RunTags,
  ServerState,
  Standings,
  WeatherState,
} from "./sessions";

export type Action = (
  path: string,
  body?: unknown,
  message?: string,
  method?: "POST" | "DELETE" | "PATCH",
) => Promise<void>;

const STEPS = ["Przygotowanie", "Gotowe", "Jazda", "Koniec"];
const STEP: Record<string, number> = {
  preparing: 0,
  ready: 1,
  starting: 2,
  running: 2,
  stopping: 3,
  completed: 3,
  interrupted: 3,
};

/** Stan kursanta na stanowisku zwykłymi słowami. */
export const participantText: Record<string, string> = {
  preparing: "stanowisko sprawdza grę, auto i tor",
  ready: "gotowe – czeka na start",
  starting: "uruchamianie gry…",
  running: "jedzie",
  stopping: "zamykanie gry i wysyłanie nagrania",
  attention: "wymaga uwagi",
  failed: "nie udało się",
  completed: "zakończone",
  interrupted: "przerwane",
};

function headline(run: Run) {
  const raceWaiting =
    run.scenario.grid_start && !!run.scenario.race_laps && !run.race_started;
  switch (run.status) {
    case "preparing":
      return run.scenario.auto_start
        ? "Stanowiska się przygotowują. Gra uruchomi się sama, gdy wszystkie będą gotowe."
        : "Stanowiska się przygotowują. Gdy będą gotowe, kliknij „Start jazdy”.";
    case "ready":
      return "Wszystko gotowe. Gdy kursanci siedzą za kierownicą, kliknij „Start jazdy”.";
    case "starting":
      return "Gra uruchamia się na stanowiskach…";
    case "running":
      return raceWaiting
        ? "Rozgrzewka. Gdy wszyscy są gotowi, daj sygnał „Start wyścigu”."
        : run.participants.some((p) =>
              ["failed", "attention"].includes(p.status),
            )
          ? "Jazda trwa, ale nie na wszystkich stanowiskach – powód widać niżej. Pozostali jadą normalnie."
          : run.scenario.race_laps
            ? `Wyścig trwa (${run.scenario.race_laps} okr.). Stanowiska zakończą jazdę same po ostatnim okrążeniu.`
            : "Jazda trwa. „Zakończ jazdę” zamknie grę i zapisze przejazd.";
    case "stopping":
      return "Kończenie: stanowiska zamykają grę i wysyłają nagrania.";
    case "attention":
      return "Coś poszło nie tak – powód widać niżej. Zakończ sesję, popraw przyczynę i powtórz ją jednym kliknięciem.";
    default:
      return "";
  }
}

export function RunCard({
  run,
  data,
  action,
  pending,
  onModal,
  weatherAvailable,
  notify,
}: {
  run: Run;
  data: Data;
  action: Action;
  pending: boolean;
  onModal: (m: Modal) => void;
  weatherAvailable: boolean;
  notify: (text: string, error?: boolean) => void;
}) {
  const step = STEP[run.status] ?? -1;
  const problem = run.status === "attention";
  const raceWaiting =
    run.status === "running" &&
    run.scenario.grid_start &&
    !!run.scenario.race_laps &&
    !run.race_started;
  const weatherOk = run.weather_control ?? weatherAvailable;
  const stop = (label: string) => (
    <button
      className={`button small ${run.status === "running" ? "" : "secondary"}`}
      disabled={pending || run.status === "stopping"}
      onClick={() =>
        action(
          `/runs/${run.id}/stop`,
          {},
          run.status === "running"
            ? "Kończenie jazdy – stanowiska zamkną grę i wyślą nagrania."
            : "Sesja anulowana.",
        )
      }
    >
      {run.status === "running" ? <Square size={13} /> : <X size={14} />}
      {label}
    </button>
  );
  return (
    <article className={`run-card ${problem ? "problem" : ""}`}>
      <header className="run-card-head">
        <div>
          <span className="eyebrow">
            {modeName(run.mode)} · {date(run.created)}
          </span>
          <h3>{run.title}</h3>
          <RunTags run={run} />
        </div>
        <div className="run-card-actions">
          {run.participants.length > 1 && (
            <TalkButton
              stations={run.participants.map((p) => p.station_id)}
              label="Mów do grupy"
              notify={notify}
            />
          )}
          {run.status === "ready" && (
            <button
              className="button"
              disabled={pending}
              onClick={() =>
                action(
                  `/runs/${run.id}/start`,
                  {},
                  "Start zlecony – gra uruchamia się na stanowiskach.",
                )
              }
            >
              <Play size={15} />
              Start jazdy
            </button>
          )}
          {raceWaiting && (
            <button
              className="button race-go"
              disabled={pending}
              title="Na stanowiskach rusza odliczanie (na serwerze AC – start sesji wyścigowej)."
              onClick={() =>
                action(
                  `/runs/${run.id}/race/start`,
                  {},
                  "Sygnał startu wysłany do stanowisk.",
                )
              }
            >
              <Flag size={15} />
              Start wyścigu
            </button>
          )}
          {run.status === "running" && (
            <button
              className="button secondary small"
              onClick={() => onModal({ kind: "weather", id: run.id })}
              disabled={pending || !weatherOk}
              title={
                weatherOk
                  ? undefined
                  : run.mode === "individual"
                    ? "To stanowisko nie zmienia pogody w trakcie jazdy – w grze brakuje Custom Shaders Patch."
                    : "Pogodę w sesji grupowej zmienia AssettoServer. Uruchom centralę z opcją -AcServer (opis w URUCHOMIENIE-LOKALNE.md)."
              }
            >
              Zmień warunki
            </button>
          )}
          {run.status === "running"
            ? stop("Zakończ jazdę")
            : problem
              ? stop("Zakończ sesję")
              : run.status !== "stopping" && stop("Anuluj")}
        </div>
      </header>
      {!problem && (
        <ol className="run-steps" aria-label="Etapy sesji">
          {STEPS.map((label, i) => (
            <li
              key={label}
              className={i < step ? "done" : i === step ? "current" : ""}
            >
              <span>{i < step ? <Check size={12} /> : i + 1}</span>
              {label}
            </li>
          ))}
        </ol>
      )}
      <p className={`run-headline ${problem ? "bad" : ""}`}>
        {problem && <AlertTriangle size={16} />}
        {headline(run)}
      </p>
      {!!run.issues?.length && (
        <ul className="run-issues">
          {run.issues.map((issue) => (
            <li key={issue.station}>
              <strong>{issue.station}</strong> – {issue.step}: {issue.error}
            </li>
          ))}
        </ul>
      )}
      <ul className="run-people">
        {run.participants.map((p) => (
          <li key={p.id} className={`p-${p.status}`}>
            <span className="dot" />
            <strong>{p.trainee_name}</strong>
            <span className="muted">{p.station_name}</span>
            <span>{participantText[p.status] ?? p.status}</span>
          </li>
        ))}
      </ul>
      <ServerState run={run} />
      <WeatherState run={run} />
      {run.standings && run.standings.length > 0 ? (
        <Standings run={run} />
      ) : (
        run.classification &&
        run.classification.length > 0 && (
          <div className="run-classification">
            <span className="eyebrow">
              Wyścig · {run.scenario.race_laps} okr.
            </span>
            <Classification rows={run.classification} />
          </div>
        )
      )}
      {["starting", "running"].includes(run.status) && (
        <LiveRunMap run={run} stations={data.stations} />
      )}
    </article>
  );
}

/** Zakończone niedawno sesje: przejście do analizy każdego kursanta i powtórzenie sesji. */
export function RecentRuns({
  data,
  action,
  pending,
  onAnalysis,
}: {
  data: Data;
  action: Action;
  pending: boolean;
  onAnalysis: (attemptId: string) => void;
}) {
  const since = Date.now() / 1000 - 12 * 3600;
  const recent = data.runs
    .filter(
      (r) =>
        ["completed", "interrupted"].includes(r.status) && r.created > since,
    )
    .slice(0, 6);
  if (!recent.length) return null;
  const recorded = new Set(
    data.attempts.filter((a) => a.sample_count > 10).map((a) => a.id),
  );
  return (
    <section className="panel recent-runs">
      <div className="panel-heading">
        <h2>Ostatnie sesje</h2>
        <span className="muted">Z dzisiejszych zajęć</span>
      </div>
      <ul>
        {recent.map((r) => (
          <li key={r.id}>
            <div>
              <strong>{r.title}</strong>
              <span className="muted">
                {date(r.created)} ·{" "}
                {r.status === "completed" ? "zakończona" : "przerwana"}
              </span>
            </div>
            <div className="recent-people">
              {r.participants.map((p) => (
                <button
                  key={p.id}
                  className="text-button"
                  disabled={!recorded.has(p.id)}
                  title={
                    recorded.has(p.id) ? "Otwórz analizę" : "Brak nagrania"
                  }
                  onClick={() => onAnalysis(p.id)}
                >
                  {p.trainee_name.split(" ")[0]}
                  <ArrowRight size={13} />
                </button>
              ))}
            </div>
            <button
              className="button secondary small"
              disabled={pending}
              title="Ten sam scenariusz, skład i stanowiska; gra uruchomi się sama po przygotowaniu"
              onClick={() =>
                action(
                  `/runs/${r.id}/repeat`,
                  { auto_start: true },
                  "Powtórka zlecona – gra uruchomi się sama, gdy stanowiska będą gotowe.",
                )
              }
            >
              <RotateCcw size={13} />
              Powtórz
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
