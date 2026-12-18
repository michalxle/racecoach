/** Kursanci i plany szkolenia. */
import { useState } from "react";
import {
  Activity,
  Check,
  ChevronRight,
  Flag,
  Map,
  Plus,
  Target,
  Timer,
} from "lucide-react";
import { api, statusNames } from "./api";
import type { Data, PlanItem } from "./types";
import { modeName, Badge, Initials, Empty, Button, PageIntro } from "./ui";
import type { Page, Modal } from "./ui";

export function Trainees({
  data,
  onModal,
  onPage,
  onAnalysis,
}: {
  data: Data;
  onModal: (m: Modal) => void;
  onPage: (p: Page) => void;
  onAnalysis: (id: string) => void;
}) {
  const [search, setSearch] = useState("");
  return (
    <>
      <PageIntro
        eyebrow="INDYWIDUALNY ROZWÓJ"
        title="Kursanci i ich postępy."
        description="Każde konto zachowuje plan oraz historię niezależnie od stanowiska."
      >
        <Button onClick={() => onModal({ kind: "trainee" })}>
          <Plus size={16} />
          Dodaj kursanta
        </Button>
      </PageIntro>
      <section className="panel">
        <div className="panel-heading">
          <h2>
            Zarejestrowani kursanci{" "}
            <span className="count">{data.trainees.length}</span>
          </h2>
          <input
            aria-label="Szukaj kursanta"
            className="search"
            placeholder="Szukaj po imieniu lub e-mailu…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Kursant</th>
                <th>Plan szkolenia</th>
                <th>Postęp</th>
                <th>Przejazdy</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.trainees
                .filter((t) =>
                  (t.name + t.email)
                    .toLowerCase()
                    .includes(search.toLowerCase()),
                )
                .map((t) => {
                  const plans = data.plans.filter((p) => p.trainee_id === t.id),
                    items = plans.flatMap((p) => p.items),
                    passed = items.filter((i) => i.status === "passed").length,
                    attempts = data.attempts.filter(
                      (a) => a.trainee_id === t.id,
                    );
                  return (
                    <tr key={t.id}>
                      <td>
                        <div className="person-cell">
                          <Initials name={t.name} />
                          <div>
                            <strong>{t.name}</strong>
                            <span>{t.email}</span>
                          </div>
                        </div>
                      </td>
                      <td>{plans[0]?.title || "Nie przypisano planu"}</td>
                      <td>
                        <div className="small-progress">
                          <span>
                            {passed} / {items.length} sesji
                          </span>
                          <div>
                            <i
                              style={{
                                width: `${items.length ? (passed / items.length) * 100 : 0}%`,
                              }}
                            />
                          </div>
                        </div>
                      </td>
                      <td>{attempts.length}</td>
                      <td>
                        <div className="row-actions">
                          <button
                            className="text-button"
                            onClick={() => onModal({ kind: "plan", id: t.id })}
                          >
                            Dodaj plan
                            <Plus size={13} />
                          </button>
                          {attempts.length > 0 && (
                            <button
                              className="icon-button"
                              aria-label={`Analiza: ${t.name}`}
                              onClick={() => onAnalysis(attempts[0].id)}
                            >
                              <Activity size={17} />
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
        {!data.trainees.length && (
          <Empty title="Pierwszy kursant czeka na swój plan">
            Utwórz konto, a następnie przygotuj sesje szkoleniowe.
          </Empty>
        )}
      </section>
    </>
  );
}

export function Plans({
  data,
  privileged,
  onModal,
  refresh,
  notify,
}: {
  data: Data;
  privileged: boolean;
  onModal: (m: Modal) => void;
  refresh: () => Promise<void>;
  notify: (s: string) => void;
}) {
  const [selected, setSelected] = useState(""),
    [busy, setBusy] = useState(false);
  const plan = data.plans.find((p) => p.id === selected) || data.plans[0];
  async function status(item: PlanItem, value: string) {
    // Przy „Powtórzyć” i „Pominięte” instruktor może zostawić kursantowi krótką uwagę (co poprawić).
    let note = "";
    if (value === "repeat" || value === "skipped") {
      const answer = window.prompt(
        value === "repeat"
          ? "Co kursant ma poprawić przy powtórce? (opcjonalnie)"
          : "Powód pominięcia sesji (opcjonalnie)",
        item.note || "",
      );
      if (answer === null) return;
      note = answer;
    }
    setBusy(true);
    try {
      await api(`/plan-items/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: value, note }),
      });
      await refresh();
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageIntro
        eyebrow="PLAN → PRÓBA → POSTĘP"
        title="Szkolenie dopasowane do osoby."
        description="Zaplanuj cele, wykonaj ćwiczenie i zachowaj każdą próbę do porównania."
      >
        {privileged && (
          <Button onClick={() => onModal({ kind: "plan" })}>
            <Plus size={16} />
            Nowy plan
          </Button>
        )}
      </PageIntro>
      {data.plans.length ? (
        <div className="plans-layout">
          <aside className="plan-picker">
            {data.plans.map((p) => (
              <button
                key={p.id}
                className={
                  p.id === plan?.id ? "plan-choice selected" : "plan-choice"
                }
                onClick={() => setSelected(p.id)}
              >
                <Initials name={p.trainee_name} />
                <div>
                  <strong>{p.trainee_name}</strong>
                  <span>{p.title}</span>
                </div>
                <ChevronRight size={16} />
              </button>
            ))}
          </aside>
          <section className="panel plan-detail">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">{plan.trainee_name}</span>
                <h2>{plan.title}</h2>
              </div>
              {privileged && (
                <Button
                  secondary
                  onClick={() => onModal({ kind: "item", id: plan.id })}
                >
                  <Plus size={16} />
                  Dodaj sesję
                </Button>
              )}
            </div>
            <div className="plan-progress">
              <span>
                {plan.items.filter((i) => i.status === "passed").length} z{" "}
                {plan.items.length} sesji zaliczonych
              </span>
              <div>
                <i
                  style={{
                    width: `${plan.items.length ? (plan.items.filter((i) => i.status === "passed").length / plan.items.length) * 100 : 0}%`,
                  }}
                />
              </div>
            </div>
            <div className="plan-timeline">
              {plan.items.map((item, index) => {
                const exercise = data.exercises.find(
                    (e) => e.id === item.exercise_id,
                  ),
                  attempts = data.attempts.filter(
                    (a) => a.plan_item_id === item.id,
                  );
                return (
                  <article className="plan-session" key={item.id}>
                    <div
                      className={`timeline-number ${item.status === "passed" ? "done" : ""}`}
                    >
                      {item.status === "passed" ? (
                        <Check size={17} />
                      ) : (
                        String(index + 1).padStart(2, "0")
                      )}
                    </div>
                    <div className="plan-session-body">
                      <div className="plan-session-header">
                        <h3>{item.title}</h3>
                        <Badge status={item.status} />
                      </div>
                      <p>{item.goal}</p>
                      <div className="session-meta">
                        <span>
                          <Flag size={13} />
                          {modeName(item.mode)}
                        </span>
                        <span>
                          <Map size={13} />
                          {exercise?.track_name || "Tor"}
                        </span>
                        <span>
                          <Timer size={13} />
                          {exercise?.duration || "—"} min
                        </span>
                        {item.scheduled && <span>{item.scheduled}</span>}
                      </div>
                      <div className="criteria">
                        <Target size={15} />
                        <span>{item.criteria}</span>
                      </div>
                      {item.note && (
                        <div className="criteria">
                          <span>Uwaga instruktora: {item.note}</span>
                        </div>
                      )}
                      <div className="plan-session-footer">
                        <span>
                          {attempts.length} zapisanych prób · rewizja{" "}
                          {item.revision}
                        </span>
                        {privileged && (
                          <select
                            aria-label={`Status: ${item.title}`}
                            value={item.status}
                            disabled={busy || item.status === "running"}
                            onChange={(e) => status(item, e.target.value)}
                          >
                            {[
                              "planned",
                              "ready",
                              "repeat",
                              "passed",
                              "skipped",
                              ...(item.status === "running" ? ["running"] : []),
                            ].map((s) => (
                              <option key={s} value={s}>
                                {statusNames[s]}
                              </option>
                            ))}
                          </select>
                        )}
                      </div>
                    </div>
                  </article>
                );
              })}
              {!plan.items.length && (
                <Empty title="Rozpisz pierwsze sesje">
                  Dodaj cel, scenariusz, tryb i kryteria oceny.
                </Empty>
              )}
            </div>
          </section>
        </div>
      ) : (
        <section className="panel">
          <Empty title="Brak planów szkolenia">
            Utwórz plan dla zarejestrowanego kursanta.
          </Empty>
        </section>
      )}
    </>
  );
}
