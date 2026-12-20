/** Ocena przejazdu przez instruktora: decyzja o zaliczeniu i wskazówka dla kursanta. */
import { useState } from "react";
import {
  ArrowRight,
  CalendarDays,
  ChevronLeft,
  Check,
  MapPin,
  Monitor,
  Timer,
} from "lucide-react";
import { date, lapTime, statusNames } from "./api";
import { hasResult, RideResultView, TargetList, useRideResult } from "./goals";
import type { Attempt, Data } from "./types";
import { Badge, Initials } from "./ui";

const decisions: [string, string, string][] = [
  ["passed", "Zaliczone", "Sesja w planie dostaje status „Zaliczona”."],
  ["repeat", "Do powtórzenia", "Sesja w planie wraca do zrobienia."],
  ["none", "Tylko wskazówka", "Plan się nie zmienia."],
];

export function ReviewPage({
  attempt,
  data,
  onBack,
  onAnalysis,
  onSave,
}: {
  attempt: Attempt;
  data: Data;
  onBack: () => void;
  onAnalysis: (id: string) => void;
  onSave: (body: {
    note: string;
    decision: string;
    goal?: string;
  }) => Promise<unknown>;
}) {
  // Przed oceną w tym polu bywa powód zakończenia jazdy („Czas sesji minął”), a nie wskazówka.
  const [note, setNote] = useState(
      attempt.result?.decision ? attempt.note : "",
    ),
    [decision, setDecision] = useState(attempt.result?.decision || ""),
    // null = instruktor nie ruszał celu, zostaje ten z podsumowania.
    [goal, setGoal] = useState<string | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const item = data.plans
    .flatMap((p) => p.items)
    .find((i) => i.id === attempt.plan_item_id);
  const result = useRideResult(attempt.id, attempt.status);
  const first = attempt.trainee_name.split(" ")[0];
  async function save() {
    setBusy(true);
    setError("");
    try {
      await onSave({
        note,
        decision: decision || "none",
        ...(goal === null ? {} : { goal }),
      });
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  return (
    <>
      <button className="text-button nl-back" onClick={onBack}>
        <ChevronLeft size={17} />
        Wróć
      </button>
      <div className="page-intro">
        <div>
          <h1>Ocena przejazdu</h1>
          <div className="nl-facts">
            <span>
              <CalendarDays size={17} />
              {date(attempt.created)}
            </span>
            <span>
              <MapPin size={17} />
              {attempt.scenario.track.name}
            </span>
            <span>
              <Monitor size={17} />
              {attempt.station_name}
            </span>
          </div>
        </div>
        <div className="nl-person">
          <Initials name={attempt.trainee_name} />
          <div>
            <span className="nl-meta">Kursant</span>
            <strong>{attempt.trainee_name}</strong>
          </div>
        </div>
      </div>
      <div className="nl-grid review">
        <section className="panel nl-card">
          <div className="nl-head line">
            <h2>{attempt.exercise_title}</h2>
            <Badge status={attempt.status} />
          </div>
          {item && (
            <dl className="nl-goal">
              <dt>Cel sesji</dt>
              <dd>{item.goal || "Nie wpisano celu."}</dd>
              <dt>Kryteria zaliczenia</dt>
              <dd>{item.criteria.replace(/^"|"$/g, "")}</dd>
            </dl>
          )}
          {item && item.targets.length > 0 && !result && (
            <TargetList targets={item.targets} />
          )}
          {hasResult(result) && <RideResultView result={result} goal={false} />}
          {result?.met && !attempt.result?.decision && (
            <div className="notice success pass-hint">
              <Check size={17} />
              <span>
                Wszystkie kryteria z liczb są spełnione. Możesz zaliczyć tę
                sesję.
              </span>
            </div>
          )}
          <span className="nl-meta">Decyzja</span>
          <div className="nl-choices" role="radiogroup" aria-label="Decyzja">
            {decisions.map(([id, label, text]) => (
              <button
                key={id}
                role="radio"
                aria-checked={decision === id}
                className={decision === id ? "on" : ""}
                onClick={() => setDecision(id)}
              >
                <strong>{label}</strong>
                <small>{text}</small>
              </button>
            ))}
          </div>
          <div className="nl-result">
            <strong>
              Najlepsze okrążenie
              <small>
                {attempt.best
                  ? "najszybsze zaliczone w tym przejeździe"
                  : "brak zaliczonego okrążenia"}
              </small>
            </strong>
            <b>{attempt.best ? lapTime(attempt.best.time_ms / 1000) : "—"}</b>
          </div>
          <button
            className="text-button"
            onClick={() => onAnalysis(attempt.id)}
          >
            <Timer size={16} />
            Otwórz analizę przejazdu
            <ArrowRight size={16} />
          </button>
        </section>
        <section className="panel nl-card">
          <div className="nl-head line">
            <h2>Informacja dla kursanta</h2>
          </div>
          <label>
            Wskazówka po przejeździe
            <textarea
              rows={7}
              value={note}
              placeholder="Co poszło dobrze i nad czym popracować następnym razem?"
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <label>
            Cel na następną jazdę
            <textarea
              rows={3}
              maxLength={500}
              value={goal ?? result?.goal ?? ""}
              placeholder="Pusty: system ustawi cel z podsumowania jazdy."
              onChange={(e) => setGoal(e.target.value)}
            />
          </label>
          <p className="muted">
            Po zapisaniu {first} zobaczy ocenę i wskazówkę przy tym przejeździe,
            a cel na ekranie stanowiska i w grze.
          </p>
          {error && (
            <div className="notice error" role="alert">
              {error}
            </div>
          )}
          <div className="nl-actions">
            <button className="button secondary" onClick={onBack}>
              Anuluj
            </button>
            <button
              className="button"
              disabled={busy || (!decision && !note.trim() && goal === null)}
              title={
                !decision && !note.trim() && goal === null
                  ? "Wybierz decyzję albo wpisz wskazówkę"
                  : statusNames[decision]
              }
              onClick={() => void save()}
            >
              {busy ? "Zapisywanie…" : "Zapisz ocenę"}
              <ArrowRight size={17} />
            </button>
          </div>
        </section>
      </div>
    </>
  );
}
