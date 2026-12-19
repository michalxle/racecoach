/** Ekran stanowiska: przejazdy osoby przy stanowisku, analiza (także wspólna z instruktorem),
 *  powtórki na mapie i w grze, sterowanie, układ nakładek i podgląd jazdy na żywo. Strona działa u agenta pod http://127.0.0.1:31399/stanowisko;
 *  agent przekazuje zapytania do centrali z tokenem stanowiska. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowRight,
  CheckCircle2,
  Clapperboard,
  Gamepad2,
  Layers,
  ListChecks,
  MapPin,
  MonitorPlay,
  Radio,
  X,
} from "lucide-react";
import { api, date } from "./api";
import { MapReplayDialog, Report } from "./attempts";
import { ControlsPage } from "./controlspage";
import { confirmDialog, DialogHost } from "./dialogs";
import { GameReplayDialog, ReplayBar } from "./gamereplay";
import type { ReplayTarget } from "./gamereplay";
import { LapTimes } from "./laprules";
import { useReviewSync } from "./review";
import type { Attempt, Data, Exercise, Track } from "./types";
import { empty, Badge, Empty, modeName } from "./ui";

type StationData = {
  station: { id: string; name: string };
  trainee: { id: string; name: string } | null;
  people?: { id: string; name: string }[];
  driving: boolean;
  attempts: Attempt[];
  exercises: {
    id: string;
    title: string;
    reference: { attempt_id: string; lap: number } | null;
  }[];
  carNames: Record<string, string>;
};

type Tab = "attempts" | "analysis" | "controls" | "overlay" | "live";

export default function StationApp() {
  const [info, setInfo] = useState<StationData | null>(null),
    [error, setError] = useState(""),
    [tab, setTab] = useState<Tab>("attempts"),
    [selected, setSelected] = useState(""),
    [trainee, setTrainee] = useState(""),
    [tracks, setTracks] = useState<Track[]>([]),
    [mapReplay, setMapReplay] = useState<Attempt | null>(null),
    [gameReplay, setGameReplay] = useState<ReplayTarget | null>(null),
    [toast, setToast] = useState<{ text: string; error?: boolean } | null>(
      null,
    );
  const dirty = useRef(false);
  const onDirty = useCallback((value: boolean) => {
    dirty.current = value;
  }, []);
  const notify = useCallback(
    (text: string, error?: boolean) => setToast({ text, error }),
    [],
  );
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 8000);
    return () => clearTimeout(timer);
  }, [toast]);
  async function open(next: Tab) {
    if (
      dirty.current &&
      next !== tab &&
      !(await confirmDialog({
        title: "Porzucić zmiany sterowania?",
        text: "Zmian sterowania jeszcze nie zapisano.",
        confirm: "Porzuć zmiany",
        danger: true,
      }))
    )
      return;
    dirty.current = false;
    setTab(next);
  }
  const review = useReviewSync("/review", "station");
  const shared = !!review.state?.active;
  const load = useCallback(async () => {
    try {
      setInfo(await api<StationData>("/station/data"));
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(load, 6000);
    return () => clearInterval(timer);
  }, [load]);
  // Instruktor rozpoczął wspólną analizę: ekran przechodzi do analizy i dociąga pokazany przejazd.
  useEffect(() => {
    if (!shared) return;
    // Niezapisane sterowanie nie może zniknąć, bo instruktor otworzył analizę; zakładkę można wtedy zmienić samemu.
    if (!dirty.current) setTab("analysis");
    const id = review.state?.attempt_id;
    if (id && info && !info.attempts.some((a) => a.id === id)) load();
  }, [shared, review.state?.attempt_id]);
  // Obrysy torów do powtórki na mapie: rzadko się zmieniają, więc pobieramy je dopiero dla nowego toru.
  const trackKeys = [
    ...new Set((info?.attempts ?? []).map((a) => a.scenario.track_key)),
  ]
    .sort()
    .join(",");
  useEffect(() => {
    if (trackKeys)
      api<Track[]>("/tracks")
        .then(setTracks)
        .catch(() => {});
  }, [trackKeys]);
  const people = useMemo(() => {
    const map = new Map<string, string>();
    for (const a of info?.attempts ?? [])
      if (a.station_id === info?.station.id)
        map.set(a.trainee_id, a.trainee_name);
    return [...map.entries()];
  }, [info]);
  const person = trainee || info?.trainee?.id || people[0]?.[0] || "";
  const mine = (info?.attempts ?? []).filter(
    (a) => a.trainee_id === person && a.station_id === info?.station.id,
  );
  const data: Data = useMemo(
    () => ({
      ...empty,
      attempts: info?.attempts ?? [],
      exercises: (info?.exercises ?? []) as unknown as Exercise[],
      carNames: info?.carNames ?? {},
      tracks,
    }),
    [info, tracks],
  );
  const tabs: [Tab, string, typeof Activity][] = [
    ["attempts", "Moje przejazdy", ListChecks],
    ["analysis", "Analiza", Activity],
    ["controls", "Sterowanie", Gamepad2],
    ["overlay", "Nakładki", Layers],
    ["live", "Na żywo", MonitorPlay],
  ];
  return (
    <div className="station-app">
      <header className="station-top">
        <div className="brand-mark">
          R<span>C</span>
        </div>
        <div>
          <strong>{info?.station.name ?? "Stanowisko RaceCoach"}</strong>
          <small>
            {info?.trainee
              ? `${info.driving ? "Jedzie" : "Ostatnio"}: ${info.trainee.name}`
              : "Ekran stanowiska"}
          </small>
        </div>
        <nav className="station-tabs" aria-label="Ekran stanowiska">
          {tabs.map(([id, label, Icon]) => (
            <button
              key={id}
              className={tab === id ? "active" : ""}
              onClick={() => void open(id)}
              disabled={shared && id !== "analysis"}
            >
              <Icon size={16} />
              {label}
            </button>
          ))}
        </nav>
        <span className={`station-link ${error ? "off" : ""}`}>
          <Radio size={14} />
          {error ? "Brak centrali" : "Połączono"}
        </span>
      </header>
      <main className="station-main">
        {error && <div className="notice error">{error}</div>}
        {shared && (
          <div className="review-bar panel on">
            <MonitorPlay size={18} />
            <span>
              <strong>Wspólna analiza z instruktorem.</strong> Widzisz to samo
              co instruktor; możesz też sam przełączać okrążenia, sekcje i
              przesuwać kursor.
            </span>
          </div>
        )}
        {mapReplay && (
          <MapReplayDialog
            attempt={mapReplay}
            data={data}
            onClose={() => setMapReplay(null)}
          />
        )}
        {gameReplay && (
          <GameReplayDialog
            target={gameReplay}
            onClose={() => setGameReplay(null)}
          />
        )}
        {tab === "controls" && info && (
          <ControlsPage
            data={data}
            privileged={false}
            selfId=""
            notify={notify}
            onDirty={onDirty}
            screen={{
              people: info.people ?? [],
              person: info.trainee?.id ?? "",
            }}
          />
        )}
        {tab === "attempts" && <ReplayBar />}
        {tab === "attempts" && (
          <section className="panel">
            <div className="panel-heading">
              <h2>Przejazdy na tym stanowisku</h2>
              {people.length > 1 && (
                <select
                  aria-label="Kursant"
                  value={person}
                  onChange={(e) => setTrainee(e.target.value)}
                >
                  {people.map(([id, name]) => (
                    <option key={id} value={id}>
                      {name}
                    </option>
                  ))}
                </select>
              )}
            </div>
            {mine.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Data</th>
                      <th>Ćwiczenie / tor</th>
                      <th>Najlepsze okrążenie</th>
                      <th>Status</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {mine.map((a) => {
                      return (
                        <tr key={a.id}>
                          <td>{date(a.created)}</td>
                          <td>
                            <strong>{a.exercise_title}</strong>
                            <span className="cell-sub">
                              {a.scenario.track.name} · {modeName(a.mode)}
                            </span>
                          </td>
                          <td className="time-value">
                            <LapTimes best={a.best} uncounted={a.void} />
                          </td>
                          <td>
                            <Badge status={a.status} />
                          </td>
                          <td>
                            <div className="row-actions">
                              <button
                                className="text-button"
                                disabled={a.sample_count <= 10}
                                onClick={() => {
                                  setSelected(a.id);
                                  setTab("analysis");
                                }}
                              >
                                Analiza
                                <ArrowRight size={14} />
                              </button>
                              {a.sample_count > 10 &&
                                ["completed", "interrupted", "failed"].includes(
                                  a.status,
                                ) && (
                                  <>
                                    <button
                                      className="text-button"
                                      onClick={() => setMapReplay(a)}
                                    >
                                      <MapPin size={14} />
                                      Na mapie
                                    </button>
                                    <button
                                      className="text-button"
                                      onClick={() =>
                                        setGameReplay({
                                          attemptId: a.id,
                                          title: `${a.trainee_name} · ${a.scenario.track.name} · ${date(a.created)}`,
                                          lap: a.best?.lap,
                                        })
                                      }
                                    >
                                      <Clapperboard size={14} />
                                      Odtwórz w grze
                                    </button>
                                  </>
                                )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty title="Brak przejazdów">
                Po pierwszej jeździe na tym stanowisku zobaczysz tu swoje
                okrążenia i analizę.
              </Empty>
            )}
          </section>
        )}
        {tab === "analysis" && info && (
          <Report
            data={data}
            selectedId={selected}
            setSelectedId={setSelected}
            privileged={false}
            onModal={() => {}}
            onReference={async () => {}}
            pending={false}
            sync={
              shared
                ? { incoming: review.incoming, publish: review.publish }
                : null
            }
          />
        )}
        {tab === "overlay" && (
          <section className="panel station-frame">
            <div className="panel-heading">
              <div>
                <h2>Nakładki w grze</h2>
                <span className="muted">
                  Przeciągnij okienka i wyłącz zbędne – układ zapisze się dla
                  tego stanowiska i zadziała w grze.
                </span>
              </div>
            </div>
            <iframe title="Układ nakładek" src="/?edytuj=1" />
          </section>
        )}
        {tab === "live" && (
          <section className="panel station-frame">
            <iframe title="Jazda na żywo" src="/kiosk" />
          </section>
        )}
      </main>
      <DialogHost />
      {toast && (
        <div className={`toast ${toast.error ? "error" : ""}`} role="status">
          {toast.error ? <Activity size={18} /> : <CheckCircle2 size={18} />}
          <span>{toast.text}</span>
          <button
            className="icon-button"
            aria-label="Zamknij komunikat"
            onClick={() => setToast(null)}
          >
            <X size={16} />
          </button>
        </div>
      )}
    </div>
  );
}
