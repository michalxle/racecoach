/** Przejazdy i analiza przejazdu. */
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  ArrowDownToLine,
  ArrowRight,
  BookmarkPlus,
  Clapperboard,
  ClipboardList,
  FileText,
  History,
  MapPin,
  Target,
  Trash2,
  X,
} from "lucide-react";
import { api, date, lapTime } from "./api";
import { AttemptCoach } from "./coaching";
import { confirmDialog, askText, Tip } from "./dialogs";
import { ReferencePick, ShareLap } from "./references";
import { RideResultPanel } from "./goals";
import { GameReplayDialog, ReplayBar } from "./gamereplay";
import type { ReplayTarget } from "./gamereplay";
import { LapTimes, reasonText } from "./laprules";
import { incidentLabel, Replay } from "./replay";
import type { ReviewState, ReviewSync } from "./review";
import type { Analysis, Attempt, Data, Incident, Lap } from "./types";
import { DeltaValue, TelemetryChart, TrackMap } from "./visuals";
import { modeName, Badge, Dialog, Empty, Button, PageIntro } from "./ui";
import type { Modal } from "./ui";
import type { Action } from "./runs";

/** Powtórka całej sesji na minimapie: kropki jadą po torze tak jak w trakcie jazdy. */
export function MapReplayDialog({
  attempt,
  data,
  onClose,
}: {
  attempt: Attempt;
  data: Data;
  onClose: () => void;
}) {
  return (
    <Dialog
      title="Powtórka na mapie"
      subtitle={`${attempt.trainee_name} · ${attempt.scenario.track.name} · ${date(attempt.created)}`}
      onClose={onClose}
    >
      <Replay
        runId={attempt.run_id}
        track={
          data.tracks.find((t) => t.id === attempt.scenario.track_key) ??
          attempt.scenario.track
        }
      />
    </Dialog>
  );
}

export function useLapSummaries(attempts: Attempt[]) {
  const [laps, setLaps] = useState<Record<string, Lap[]>>({});
  const signature = attempts
    .filter((a) => a.sample_count > 0)
    .map((a) => `${a.id}:${a.status}:${Math.floor(a.sample_count / 500)}`)
    .join(",");
  useEffect(() => {
    let valid = true;
    Promise.all(
      attempts
        .filter((a) => a.sample_count > 0)
        .map((a) =>
          api<Lap[]>(`/attempts/${a.id}/laps`).then((l) => [a.id, l] as const),
        ),
    )
      .then((result) => {
        if (valid) setLaps(Object.fromEntries(result));
      })
      .catch(() => {});
    return () => {
      valid = false;
    };
  }, [signature]);
  return laps;
}

/** Do czasu oceny notatka zawiera powód zakończenia jazdy zapisany przez program. */
const noteTitle = (a: Attempt) =>
  a.result?.decision ? "Notatka instruktora" : "Zakończenie jazdy";

export function Attempts({
  data,
  privileged,
  onAnalysis,
  onModal,
  action,
}: {
  data: Data;
  privileged: boolean;
  onAnalysis: (id: string) => void;
  onModal: (m: Modal) => void;
  action: Action;
}) {
  const [student, setStudent] = useState("");
  const [replay, setReplay] = useState<ReplayTarget | null>(null),
    [mapReplay, setMapReplay] = useState<Attempt | null>(null);
  async function remove(a: Attempt) {
    if (
      await confirmDialog({
        title: "Usunąć przejazd?",
        text: `${a.trainee_name}, ${date(a.created)}. Znikną też telemetria, okrążenia i wyniki w rankingach. Tego nie da się cofnąć.`,
        confirm: "Usuń przejazd",
        danger: true,
      })
    )
      void action(`/attempts/${a.id}`, {}, "Przejazd usunięty.", "DELETE");
  }
  return (
    <>
      <PageIntro title={privileged ? "Przejazdy" : "Twoje przejazdy"} />
      <ReplayBar />
      {replay && (
        <GameReplayDialog target={replay} onClose={() => setReplay(null)} />
      )}
      {mapReplay && (
        <MapReplayDialog
          attempt={mapReplay}
          data={data}
          onClose={() => setMapReplay(null)}
        />
      )}
      <section className="panel">
        <div className="panel-heading">
          <h2>Archiwum przejazdów</h2>
          {privileged && (
            <select
              aria-label="Filtruj przejazdy kursanta"
              value={student}
              onChange={(e) => setStudent(e.target.value)}
            >
              <option value="">Wszyscy kursanci</option>
              {data.trainees.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Kursant i data</th>
                <th>Ćwiczenie / tor</th>
                <th>
                  Najlepsze okrążenie{" "}
                  <Tip>
                    Góra: najszybsze okrążenie zaliczone, liczone do rankingu.
                    Niżej, z powodem: jeszcze szybsze, ale niezaliczone. Zasady
                    ustala instruktor w zakładce Rankingi.
                  </Tip>
                </th>
                <th>Dane</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.attempts
                .filter((a) => !student || a.trainee_id === student)
                .map((a) => {
                  const ended = ["completed", "interrupted", "failed"].includes(
                    a.status,
                  );
                  return (
                    <tr key={a.id}>
                      <td>
                        <strong>{a.trainee_name}</strong>
                        <span className="cell-sub">{date(a.created)}</span>
                      </td>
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
                        {a.sample_count.toLocaleString("pl-PL")}
                        <span className="cell-sub">próbek</span>
                      </td>
                      <td>
                        <Badge status={a.status} />
                      </td>
                      <td>
                        <div className="row-actions">
                          <button
                            className="text-button"
                            disabled={!a.sample_count}
                            onClick={() => onAnalysis(a.id)}
                          >
                            Analiza
                            <ArrowRight size={14} />
                          </button>
                          {ended &&
                            a.sample_count > 10 &&
                            a.trainee_id !== "reference" && (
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
                                    setReplay({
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
                          {privileged && ended && (
                            <button
                              className="icon-button"
                              aria-label={`Oceń przejazd ${a.trainee_name}`}
                              title="Ocena i notatka dla kursanta"
                              onClick={() =>
                                onModal({ kind: "review", id: a.id })
                              }
                            >
                              <ClipboardList size={17} />
                            </button>
                          )}
                          {privileged && ended && (
                            <button
                              className="icon-button"
                              aria-label={`Usuń przejazd ${a.trainee_name}`}
                              title="Usuń przejazd"
                              onClick={() => void remove(a)}
                            >
                              <Trash2 size={16} />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
        </div>
        {!data.attempts.length && (
          <Empty title="Archiwum jest jeszcze puste">
            Zakończ pierwszą próbę, aby przeanalizować jej wynik.
          </Empty>
        )}
      </section>
    </>
  );
}

export function Report({
  data,
  selectedId,
  setSelectedId,
  privileged,
  onModal,
  onReference,
  pending,
  action,
  sync,
  toolbar,
  notify = () => {},
}: {
  data: Data;
  selectedId: string;
  setSelectedId: (id: string) => void;
  privileged: boolean;
  onModal: (m: Modal) => void;
  onReference: (attempt: Attempt, lap: number) => Promise<void>;
  pending: boolean;
  action?: (path: string, body?: unknown, message?: string) => Promise<void>;
  /** Wspólna analiza: zmiany drugiej strony (incoming) i wysyłanie własnych (publish). */
  sync?: ReviewSync | null;
  /** Dodatkowy pasek nad wyborem przejazdu (np. wspólna analiza w panelu instruktora). */
  toolbar?: ReactNode;
  notify?: (text: string, error?: boolean) => void;
}) {
  const candidates = data.attempts.filter((a) => a.sample_count > 10),
    // Udostępnione okrążenie instruktora kursant wybiera sam; na początek widzi własny przejazd.
    attempt =
      candidates.find((a) => a.id === selectedId) ||
      candidates.find((a) => a.trainee_id !== "reference") ||
      candidates[0];
  const [referenceId, setReferenceId] = useState(""),
    [lap, setLap] = useState(""),
    [referenceLap, setReferenceLap] = useState(""),
    [analysis, setAnalysis] = useState<Analysis | null>(null),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false),
    [section, setSection] = useState<string | null>(null),
    [progress, setProgress] = useState(0.15),
    [incidents, setIncidents] = useState<Incident[]>([]),
    [mapReplay, setMapReplay] = useState(false),
    [gameReplay, setGameReplay] = useState<ReplayTarget | null>(null),
    [shown, setShown] = useState<Incident | null>(null);
  const mapRef = useRef<HTMLDivElement>(null);
  const laps = useLapSummaries(candidates),
    refs = candidates.filter(
      (a) =>
        a.scenario.track_key === attempt?.scenario.track_key &&
        a.scenario.track.version === attempt?.scenario.track.version,
    );
  const designated = data.exercises.find(
    (e) => e.id === attempt?.scenario.exercise_id,
  )?.reference;
  const ref =
    refs.find((a) => a.id === referenceId) ||
    refs.find((a) => a.id === designated?.attempt_id) ||
    refs.find((a) => a.note.includes("referencyjny")) ||
    refs.find((a) => a.id !== attempt?.id) ||
    attempt;
  useEffect(() => {
    if (attempt && attempt.id !== selectedId) setSelectedId(attempt.id);
  }, [attempt?.id, selectedId, setSelectedId]);
  // Wspólna analiza: wybór drugiej strony czeka, aż przełączy się przejazd albo wzorzec.
  const pending_ = useRef<ReviewState | null>(null);
  const pendingRefLap = useRef<number | null | undefined>(undefined);
  function applyRest(s: ReviewState) {
    setLap(s.lap == null ? "" : String(s.lap));
    setSection(s.section ?? null);
    if (s.progress != null) setProgress(s.progress);
    const rid = s.reference_id || "";
    if (rid && rid !== ref?.id) {
      pendingRefLap.current = s.reference_lap ?? null;
      setReferenceId(rid);
    } else {
      setReferenceId(rid);
      setReferenceLap(s.reference_lap == null ? "" : String(s.reference_lap));
    }
  }
  useEffect(() => {
    const s = sync?.incoming;
    if (!s || !s.attempt_id) return;
    if (s.attempt_id !== attempt?.id) {
      pending_.current = s;
      setSelectedId(s.attempt_id);
    } else applyRest(s);
  }, [sync?.incoming?.v]);
  useEffect(() => {
    const p = pending_.current;
    if (p && p.attempt_id === attempt?.id) {
      pending_.current = null;
      applyRest(p);
      return;
    }
    setLap("");
    setSection(null);
    setReferenceId("");
  }, [attempt?.id]);
  useEffect(() => {
    const p = pendingRefLap.current;
    pendingRefLap.current = undefined;
    setReferenceLap(p == null ? "" : String(p));
  }, [ref?.id]);
  const publish = (patch: Partial<ReviewState>) => sync?.publish(patch);
  const moveTo = (p: number) => {
    setProgress(p);
    publish({ progress: p });
  };
  // „Pokaż na mapie”: właściwe okrążenie, kursor w miejscu incydentu i mapa w widoku.
  function showIncident(i: Incident) {
    setShown(i);
    setSection(null);
    if (analysis?.lap !== i.lap) setLap(String(i.lap));
    setProgress(i.progress);
    publish({ lap: i.lap, progress: i.progress, section: null });
    mapRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  const canReplay =
    !!attempt &&
    attempt.trainee_id !== "reference" &&
    ["completed", "interrupted", "failed"].includes(attempt.status);
  const replayTitle = attempt
    ? `${attempt.trainee_name} · ${attempt.scenario.track.name} · ${date(attempt.created)}`
    : "";
  useEffect(() => {
    setMapReplay(false);
    setShown(null);
    if (!attempt) return;
    let active = true;
    api<Incident[]>(`/attempts/${attempt.id}/incidents`)
      .then((rows) => active && setIncidents(rows))
      .catch(() => active && setIncidents([]));
    return () => {
      active = false;
    };
  }, [attempt?.id, attempt?.status]);
  useEffect(() => {
    if (!attempt || !ref) return;
    let active = true;
    setLoading(true);
    setError("");
    const q = new URLSearchParams({ reference_id: ref.id });
    if (lap) q.set("lap", lap);
    if (referenceLap) q.set("reference_lap", referenceLap);
    else if (designated?.attempt_id === ref.id)
      q.set("reference_lap", String(designated.lap));
    api<Analysis>(`/attempts/${attempt.id}/analysis?${q}`)
      .then((a) => {
        if (active) setAnalysis(a);
      })
      .catch((e) => {
        if (active) {
          setError((e as Error).message);
          setAnalysis(null);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    attempt?.id,
    ref?.id,
    lap,
    referenceLap,
    attempt?.status,
    designated?.attempt_id,
    designated?.lap,
  ]);
  const selected = analysis?.sections.find((s) => s.id === section),
    range: [number, number] = selected
      ? [selected.start, selected.end]
      : [0, 1];
  function chooseSection(id: string | null) {
    setSection(id);
    const s = analysis?.sections.find((s) => s.id === id);
    if (s) setProgress((s.start + s.end) / 2);
    publish({ section: id, ...(s ? { progress: (s.start + s.end) / 2 } : {}) });
  }
  async function download() {
    if (!attempt) return;
    try {
      const raw = await api(`/attempts/${attempt.id}/export`);
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(raw)], { type: "application/json" }),
      );
      const a = document.createElement("a");
      a.href = url;
      a.download = `racecoach-${attempt.id}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  // Szybki przejazd, którego jeszcze nie ma na liście scenariuszy – można go zachować jednym kliknięciem.
  const unsavedQuick =
    !!attempt?.scenario.quick &&
    !data.exercises.some((e) => e.id === attempt.scenario.exercise_id);
  async function keepQuick() {
    if (!attempt || !action) return;
    const title = await askText({
      title: "Zapisz jako scenariusz",
      text: "Tor, auto i warunki tego przejazdu trafią na listę scenariuszy.",
      confirm: "Zapisz scenariusz",
      input: {
        label: "Nazwa scenariusza",
        value: attempt.exercise_title.replace(/^Szybki przejazd · /, ""),
        minLength: 2,
        maxLength: 150,
      },
    });
    if (!title || title.length < 2) return;
    await action(
      `/exercises/${attempt.scenario.exercise_id}/keep`,
      { title: title.trim() },
      "Szybki przejazd zapisany jako scenariusz.",
    );
  }
  const refLabel =
    ref && ref.trainee_id !== attempt?.trainee_id
      ? ref.trainee_name
      : "Wzorzec";
  const refGroups = Array.from(new Set(refs.map((a) => a.trainee_name)));
  // Postęp kursanta: najlepsze okrążenie każdej próby na tym torze i tym aucie.
  const progressRows = attempt
    ? data.attempts
        .filter(
          (a) =>
            a.trainee_id === attempt.trainee_id &&
            a.scenario.track_key === attempt.scenario.track_key &&
            a.scenario.car === attempt.scenario.car,
        )
        .map((a) => ({
          id: a.id,
          created: a.created,
          best: a.best ? a.best.time_ms / 1000 : null,
          laps: (laps[a.id] || []).filter((l) => l.counted).length,
        }))
        .filter((r) => r.best != null)
        .sort((a, b) => a.created - b.created)
    : [];
  const attemptLaps = attempt
    ? (laps[attempt.id] || [])
        .filter((l) => l.counted)
        .sort((a, b) => a.duration - b.duration)
    : [];
  const chosenLap = attempt
    ? (laps[attempt.id] || []).find((l) => l.lap === analysis?.lap)
    : undefined;
  const worst = analysis
    ? [...analysis.sections]
        .sort((a, b) => b.delta - a.delta)
        .filter((s) => s.delta > 0.03)
        .slice(0, 3)
    : [];
  return (
    <>
      <PageIntro title="Analiza przejazdu">
        {canReplay && (
          <Button secondary onClick={() => setMapReplay(true)}>
            <History size={16} />
            Powtórka na mapie
          </Button>
        )}
        {canReplay && (
          <Button
            secondary
            onClick={() =>
              setGameReplay({
                attemptId: attempt!.id,
                title: replayTitle,
                lap: analysis ? analysis.lap : null,
              })
            }
          >
            <Clapperboard size={16} />
            Odtwórz w grze
          </Button>
        )}
        {attempt && (
          <Button secondary onClick={download}>
            <ArrowDownToLine size={16} />
            Eksport danych
          </Button>
        )}
        {attempt && analysis && (
          <Button secondary onClick={() => window.print()}>
            <FileText size={16} />
            Raport PDF
          </Button>
        )}
        {privileged && unsavedQuick && action && (
          <Button secondary disabled={pending} onClick={keepQuick}>
            <BookmarkPlus size={16} />
            Zapisz jako scenariusz
          </Button>
        )}
        {privileged &&
          attempt?.by_instructor &&
          analysis &&
          ["completed", "interrupted"].includes(attempt.status) && (
            <ShareLap
              attempt={attempt}
              lap={analysis.lap}
              trainees={data.trainees}
              notify={notify}
            />
          )}
        {privileged &&
          attempt &&
          analysis &&
          ["completed", "interrupted"].includes(attempt.status) && (
            <Button
              secondary
              disabled={pending}
              onClick={() => onReference(attempt, analysis.lap)}
            >
              <Target size={16} />
              Ustaw jako wzorzec
            </Button>
          )}
        {privileged &&
          attempt &&
          ["completed", "interrupted", "failed"].includes(attempt.status) && (
            <Button onClick={() => onModal({ kind: "review", id: attempt.id })}>
              <ClipboardList size={16} />
              Ocena instruktora
            </Button>
          )}
      </PageIntro>
      {!attempt ? (
        <section className="panel">
          <Empty title="Potrzebujesz pierwszego nagrania">
            Mapa i porównanie pojawią się po zebraniu pełnego okrążenia.
          </Empty>
        </section>
      ) : (
        <>
          <ReplayBar />
          {mapReplay && (
            <MapReplayDialog
              attempt={attempt}
              data={data}
              onClose={() => setMapReplay(false)}
            />
          )}
          {gameReplay && (
            <GameReplayDialog
              target={gameReplay}
              onClose={() => setGameReplay(null)}
            />
          )}
          {toolbar}
          <div className="report-selectors panel">
            <label>
              Przejazd kursanta
              <select
                value={attempt.id}
                onChange={(e) => {
                  setSelectedId(e.target.value);
                  publish({
                    attempt_id: e.target.value,
                    lap: null,
                    reference_id: null,
                    reference_lap: null,
                    section: null,
                  });
                }}
              >
                {candidates.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.trainee_name} · {date(a.created)} ·{" "}
                    {a.scenario.track.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Okrążenie
              <select
                value={lap}
                onChange={(e) => {
                  setLap(e.target.value);
                  publish({
                    lap: e.target.value === "" ? null : Number(e.target.value),
                  });
                }}
              >
                <option value="">Najszybsze zaliczone</option>
                {(laps[attempt.id] || []).map((l) => (
                  <option key={l.lap} value={l.lap}>
                    Okrążenie {l.lap + 1} · {lapTime(l.duration)}
                    {l.counted
                      ? ""
                      : l.outlap
                        ? " · z boksu (nie liczy się)"
                        : l.complete
                          ? ` · niezaliczone: ${reasonText(l.reason)}`
                          : " · niepełne"}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {privileged
                ? "Porównaj z (wzorzec lub inny kursant)"
                : "Porównaj z"}
              <select
                value={ref?.id || ""}
                onChange={(e) => {
                  setReferenceId(e.target.value);
                  publish({
                    reference_id: e.target.value,
                    reference_lap: null,
                  });
                }}
              >
                {refGroups.map((name) => (
                  <optgroup key={name} label={name}>
                    {refs
                      .filter((a) => a.trainee_name === name)
                      .map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.trainee_name} · {date(a.created)}
                          {a.id === attempt.id ? " · ten przejazd" : ""}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </select>
            </label>
            <label>
              Okrążenie wzorca
              <select
                value={referenceLap}
                onChange={(e) => {
                  setReferenceLap(e.target.value);
                  publish({
                    reference_lap:
                      e.target.value === "" ? null : Number(e.target.value),
                  });
                }}
              >
                <option value="">
                  {designated?.attempt_id === ref?.id
                    ? `Wzorzec ćwiczenia · okrążenie ${designated.lap + 1}`
                    : "Najszybsze zaliczone"}
                </option>
                {(laps[ref?.id || ""] || []).map((l) => (
                  <option
                    disabled={!l.usable || l.outlap}
                    key={l.lap}
                    value={l.lap}
                  >
                    Okrążenie {l.lap + 1} · {lapTime(l.duration)}
                  </option>
                ))}
              </select>
            </label>
            {!privileged && !sync && !attempt.by_instructor && (
              <ReferencePick
                track={attempt.scenario.track_id}
                layout={attempt.scenario.layout}
                car={attempt.scenario.car}
                notify={notify}
              />
            )}
          </div>
          {error && (
            <div className="notice error" role="alert">
              {error}
            </div>
          )}
          {loading && (
            <div className="loading-line" role="status">
              Przeliczanie porównania…
            </div>
          )}
          {analysis && (
            <>
              <div className="report-summary">
                <div>
                  <span>WYBRANY PRZEJAZD</span>
                  <strong
                    className={
                      chosenLap && !chosenLap.counted ? "uncounted" : ""
                    }
                  >
                    {lapTime(analysis.duration)}
                  </strong>
                  <small>
                    {attempt.trainee_name} · okrążenie {analysis.lap + 1}
                    {chosenLap && !chosenLap.counted
                      ? chosenLap.outlap
                        ? " · z boksu, nie liczy się"
                        : ` · niezaliczone: ${reasonText(chosenLap.reason)}`
                      : ""}
                    {analysis.time_source === "telemetry"
                      ? " · czas przybliżony z telemetrii"
                      : ""}
                  </small>
                </div>
                {analysis.single ? (
                  <div>
                    <span>ANALIZA JEDNEGO OKRĄŻENIA</span>
                    <strong>
                      {analysis.partial
                        ? `${Math.round(((analysis.coverage?.[1] ?? 1) - (analysis.coverage?.[0] ?? 0)) * 100)}% toru`
                        : "pełne"}
                    </strong>
                    <small>
                      Bez wzorca – wykresy, sekcje i incydenty tego okrążenia
                    </small>
                  </div>
                ) : (
                  <>
                    <div>
                      <span>
                        {refLabel === "Wzorzec"
                          ? "PRZEJAZD WZORCOWY"
                          : "PORÓWNANIE Z"}
                      </span>
                      <strong>{lapTime(analysis.reference_duration)}</strong>
                      <small>
                        {ref?.trainee_name} · okrążenie{" "}
                        {analysis.reference_lap + 1}
                      </small>
                    </div>
                    <div>
                      <span>RÓŻNICA CAŁEGO OKRĄŻENIA</span>
                      <strong>
                        <DeltaValue value={analysis.delta} />
                      </strong>
                      <small>Dodatnia wartość oznacza stratę</small>
                    </div>
                  </>
                )}
                <div>
                  <span>
                    NAJLEPSZY CZAS{" "}
                    <Tip>
                      Czas zaliczony trafia do rankingu. Niżej bywa szybszy,
                      który złamał zasady zaliczania.
                    </Tip>
                  </span>
                  <strong>
                    <LapTimes best={attempt.best} uncounted={attempt.void} />
                  </strong>
                </div>
                <div>
                  <span>JAKOŚĆ ZAPISU</span>
                  <strong>
                    {analysis.quality.current_samples.toLocaleString("pl-PL")}
                    <small> próbek</small>
                  </strong>
                  <small>
                    Maks. przerwa {(analysis.quality.max_gap * 1000).toFixed(0)}{" "}
                    ms
                  </small>
                </div>
              </div>
              {analysis.warnings.map((w) => (
                <div className="notice warning" key={w}>
                  {w}
                </div>
              ))}
              <div className="analysis-grid">
                <div ref={mapRef} className="map-anchor">
                  {shown && (
                    <div className="notice incident-shown" role="status">
                      <MapPin size={15} />
                      <span>
                        Okrążenie {shown.lap_no}: {incidentLabel(shown)} –
                        kursor stoi w tym miejscu na mapie i wykresach.
                      </span>
                      <button
                        className="icon-button"
                        aria-label="Ukryj wskazanie incydentu"
                        onClick={() => setShown(null)}
                      >
                        <X size={14} />
                      </button>
                    </div>
                  )}
                  <TrackMap
                    track={analysis.track}
                    sections={analysis.sections}
                    selected={section}
                    onSelect={chooseSection}
                    current={analysis.current}
                    reference={analysis.single ? [] : analysis.reference}
                    progress={progress}
                    markers={incidents.map((i) => ({
                      x: i.x,
                      z: i.z,
                      kind: i.kind,
                      label: `Okr. ${i.lap_no}: ${incidentLabel(i)}`,
                      active: shown ? i === shown : i.lap === analysis.lap,
                    }))}
                  />
                  <div className="map-legend">
                    {analysis.single ? (
                      <span>
                        <i className="legend-dot neutral" />
                        Sekcje przejechane w tym okrążeniu
                      </span>
                    ) : (
                      <>
                        <span>
                          <i className="legend-dot gain" />
                          Zysk sekcji
                        </span>
                        <span>
                          <i className="legend-dot loss" />
                          Strata sekcji
                        </span>
                        <span>
                          <i className="legend-dot neutral" />
                          Różnica do 0,03 s
                        </span>
                      </>
                    )}
                    {incidents.length > 0 && (
                      <span>
                        <i className="legend-dot incident" />
                        Incydenty ({incidents.length})
                      </span>
                    )}
                  </div>
                  <section className="panel selected-section">
                    <div className="eyebrow">
                      {selected ? "WYBRANA SEKCJA" : "PEŁNE OKRĄŻENIE"}
                    </div>
                    <h2>
                      {selected
                        ? selected.name
                        : "Wybierz sekcję na mapie lub w tabeli"}
                    </h2>
                    {selected && analysis.single && (
                      <div className="section-facts">
                        <div>
                          <span>Czas sekcji</span>
                          <strong>
                            {selected.current.duration.toFixed(3)} s
                          </strong>
                        </div>
                        <div>
                          <span>Prędkość wejście / min / wyjście</span>
                          <strong>
                            {selected.current.entry_speed.toFixed(0)} /{" "}
                            {selected.current.min_speed.toFixed(0)} /{" "}
                            {selected.current.exit_speed.toFixed(0)}
                            <small> km/h</small>
                          </strong>
                        </div>
                        <div>
                          <span>Hamowanie</span>
                          <strong>
                            {selected.current.brake_start == null
                              ? "Bez hamowania"
                              : `od ${Math.round(selected.current.brake_start * analysis.track.length)} m`}
                            <small>
                              {" "}
                              maks.{" "}
                              {Math.round(selected.current.peak_brake * 100)}%
                            </small>
                          </strong>
                        </div>
                      </div>
                    )}
                    {selected && !analysis.single && (
                      <div className="section-facts">
                        <div>
                          <span>Wynik sekcji</span>
                          <DeltaValue value={selected.delta} />
                        </div>
                        <div>
                          <span>Prędkość wyjścia</span>
                          <strong>
                            {selected.current.exit_speed.toFixed(1)}
                            <small>
                              {" "}
                              / {selected.reference.exit_speed.toFixed(1)} km/h
                            </small>
                          </strong>
                        </div>
                        <div>
                          <span>Początek hamowania</span>
                          <strong>
                            {selected.brake_difference_m == null
                              ? "Brak progu w sekcji"
                              : `${selected.brake_difference_m > 0 ? "+" : ""}${selected.brake_difference_m.toFixed(1)} m`}
                            <small> względem wzorca</small>
                          </strong>
                        </div>
                      </div>
                    )}
                    <p className="muted">
                      Wyniki opisują zapisane sygnały. Ocena techniki i
                      zaliczenie należą do instruktora.
                    </p>
                  </section>
                </div>
                <section className="panel section-table">
                  <div className="panel-heading">
                    <h2>Sekcje toru</h2>
                    {section && (
                      <button
                        className="text-button"
                        onClick={() => chooseSection(null)}
                      >
                        Cała pętla
                        <X size={13} />
                      </button>
                    )}
                  </div>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        {analysis.single ? (
                          <tr>
                            <th>Sekcja</th>
                            <th>Czas</th>
                            <th>Min. prędkość</th>
                            <th>Wyjście</th>
                          </tr>
                        ) : (
                          <tr>
                            <th>Sekcja</th>
                            <th>Kursant</th>
                            <th>Wzorzec</th>
                            <th>Różnica sekcji</th>
                          </tr>
                        )}
                      </thead>
                      <tbody>
                        {analysis.sections.map((s) => (
                          <tr
                            className={s.id === section ? "selected-row" : ""}
                            key={s.id}
                          >
                            <td>
                              <button
                                className="section-name"
                                onClick={() =>
                                  chooseSection(section === s.id ? null : s.id)
                                }
                              >
                                <span>S{s.id}</span>
                                {s.name}
                              </button>
                            </td>
                            <td className="time-value">
                              {s.current.duration.toFixed(3)}
                            </td>
                            {analysis.single ? (
                              <>
                                <td className="time-value muted">
                                  {s.current.min_speed.toFixed(0)} km/h
                                </td>
                                <td className="time-value muted">
                                  {s.current.exit_speed.toFixed(0)} km/h
                                </td>
                              </>
                            ) : (
                              <>
                                <td className="time-value muted">
                                  {s.reference.duration.toFixed(3)}
                                </td>
                                <td>
                                  <DeltaValue value={s.delta} />
                                </td>
                              </>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="table-note">
                    Sekcje pokazują lokalną stratę lub zysk. Ich suma odpowiada
                    różnicy okrążenia, jeżeli obejmują całą trasę.
                  </div>
                </section>
              </div>
              <section className="panel charts-panel">
                <div className="panel-heading">
                  <div>
                    <span className="eyebrow">
                      TELEMETRIA WZGLĘDEM POŁOŻENIA
                    </span>
                    <h2>{selected ? selected.name : "Całe okrążenie"}</h2>
                  </div>
                  <div className="chart-legend">
                    <span>
                      <i className="legend-dot current" />
                      {attempt.trainee_name}
                    </span>
                    {!analysis.single && (
                      <span>
                        <i className="legend-dot reference" />
                        {refLabel}
                      </span>
                    )}
                  </div>
                </div>
                <label className="position-control">
                  Pozycja kursora{" "}
                  <strong>
                    {Math.round(progress * analysis.track.length)} m
                  </strong>
                  <input
                    type="range"
                    min="0"
                    max="1000"
                    value={Math.round(progress * 1000)}
                    onChange={(e) => moveTo(Number(e.target.value) / 1000)}
                    aria-label="Pozycja na torze"
                  />
                </label>
                <div className="charts-grid">
                  {(
                    [
                      { field: "speed", label: "Prędkość", unit: "km/h" },
                      { field: "throttle", label: "Gaz", unit: "%" },
                      { field: "brake", label: "Hamulec", unit: "%" },
                      {
                        field: "steer",
                        label: "Skręt",
                        unit: "sygnał gry",
                      },
                      { field: "gear", label: "Bieg", unit: "" },
                    ] as const
                  ).map((c) => (
                    <TelemetryChart
                      key={c.field}
                      analysis={analysis}
                      {...c}
                      range={range}
                      progress={progress}
                      onProgress={moveTo}
                    />
                  ))}
                </div>
                <div className="table-note">
                  Kliknij wykres albo przesuń suwak, żeby zobaczyć to samo
                  miejsce na mapie. Skręt jest w jednostkach gry, nie w
                  stopniach.
                </div>
              </section>
              {attempt.note && (
                <section className="panel instructor-note">
                  <ClipboardList size={20} />
                  <div>
                    <h3>{noteTitle(attempt)}</h3>
                    <p>{attempt.note}</p>
                  </div>
                </section>
              )}
            </>
          )}
          {incidents.length > 0 && (
            <section className="panel incidents-panel">
              <div className="panel-heading">
                <h2>Incydenty</h2>
                <span className="muted">
                  Wyjazdy poza tor i kontakty. Każdy możesz zobaczyć na mapie
                  albo w grze.
                </span>
              </div>
              <ul className="incident-list">
                {incidents.map((i, n) => (
                  <li key={n} className={i.kind}>
                    <strong>Okrążenie {i.lap_no}</strong>
                    <span>{incidentLabel(i)}</span>
                    <span className="muted">
                      {Math.round(
                        i.progress *
                          (analysis?.track.length ??
                            attempt.scenario.track.length),
                      )}{" "}
                      m od startu
                    </span>
                    <span className="row-actions">
                      <button
                        className="text-button"
                        onClick={() => showIncident(i)}
                      >
                        <MapPin size={14} />
                        Pokaż na mapie
                      </button>
                      {canReplay && (
                        <button
                          className="text-button"
                          onClick={() =>
                            setGameReplay({
                              attemptId: attempt.id,
                              title: replayTitle,
                              startS: Math.max(0, i.t - 10),
                              moment: `okrążenie ${i.lap_no}, ${incidentLabel(i)}`,
                            })
                          }
                        >
                          <Clapperboard size={14} />
                          Odtwórz w grze
                        </button>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <RideResultPanel
            attemptId={attempt.id}
            version={`${attempt.status}${attempt.next_goal ?? ""}`}
          />
          <AttemptCoach attemptId={attempt.id} />
          {analysis && (
            <section className="print-report" aria-hidden="true">
              <h1>Raport kursanta · {attempt.trainee_name}</h1>
              <p>
                {attempt.exercise_title} · {attempt.scenario.track.name} ·{" "}
                {data.carNames[attempt.scenario.car] ?? attempt.scenario.car} ·{" "}
                {date(attempt.created)}
              </p>
              <h2>Najlepsze okrążenia</h2>
              <table>
                <tbody>
                  {attemptLaps.slice(0, 5).map((l, n) => (
                    <tr key={l.lap}>
                      <td>{n + 1}.</td>
                      <td>Okrążenie {l.lap + 1}</td>
                      <td>{lapTime(l.duration)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!analysis.single && (
                <h2>
                  Do poprawy (względem: {ref?.trainee_name},{" "}
                  {lapTime(analysis.reference_duration)})
                </h2>
              )}
              {analysis.single ? null : worst.length ? (
                <ol>
                  {worst.map((s) => (
                    <li key={s.id}>
                      <strong>
                        S{s.id} {s.name}
                      </strong>{" "}
                      – strata {s.delta.toFixed(2)} s; prędkość wyjścia{" "}
                      {s.current.exit_speed.toFixed(0)} /{" "}
                      {s.reference.exit_speed.toFixed(0)} km/h
                      {s.brake_difference_m != null &&
                        `; hamowanie ${s.brake_difference_m > 0 ? "+" : ""}${s.brake_difference_m.toFixed(0)} m względem wzorca`}
                    </li>
                  ))}
                </ol>
              ) : (
                <p>Brak sekcji ze stratą powyżej 0,03 s.</p>
              )}
              {incidents.length > 0 && (
                <>
                  <h2>Incydenty</h2>
                  <ul>
                    {incidents.map((i, n) => (
                      <li key={n}>
                        Okrążenie {i.lap_no}: {incidentLabel(i)}
                      </li>
                    ))}
                  </ul>
                </>
              )}
              <h2>Postęp na tym torze i aucie</h2>
              <table>
                <tbody>
                  {progressRows.map((r, n) => (
                    <tr key={r.id}>
                      <td>{date(r.created)}</td>
                      <td>{lapTime(r.best)}</td>
                      <td>
                        {n > 0 &&
                        progressRows[n - 1].best != null &&
                        r.best != null
                          ? `${r.best - progressRows[n - 1].best! <= 0 ? "" : "+"}${(r.best - progressRows[n - 1].best!).toFixed(3)} s`
                          : ""}
                      </td>
                      <td>{r.laps} okr.</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {attempt.note && (
                <>
                  <h2>{noteTitle(attempt)}</h2>
                  <p>{attempt.note}</p>
                </>
              )}
              <p className="print-footer">
                RaceCoach · wygenerowano {date(Date.now() / 1000)}
              </p>
            </section>
          )}
        </>
      )}
    </>
  );
}
