/** Kursanci i plany szkolenia. */
import { useState } from "react";
import {
  Activity,
  CalendarDays,
  Check,
  ChevronRight,
  Flag,
  Map,
  Pencil,
  Plus,
  Target,
  Timer,
  Trash2,
} from "lucide-react";
import { AccountManage } from "./accounts";
import { api, statusNames } from "./api";
import { askText, confirmDialog } from "./dialogs";
import type { Data, PlanItem } from "./types";
import { modeName, Badge, Initials, Empty, Button, PageIntro } from "./ui";
import type { Page, Modal } from "./ui";
import { TargetList } from "./goals";
import { StartPlanItem } from "./rides";
import type { Ride } from "./rides";
import { SearchSelect } from "./picker";

export function Trainees({
  data,
  onModal,
  onAnalysis,
  refresh,
  notify,
}: {
  data: Data;
  onModal: (m: Modal) => void;
  onPage: (p: Page) => void;
  onAnalysis: (id: string) => void;
  refresh: () => Promise<void>;
  notify: (text: string, error?: boolean) => void;
}) {
  const [search, setSearch] = useState(""),
    [managed, setManaged] = useState("");
  const account = data.trainees.find((t) => t.id === managed);
  return (
    <>
      <PageIntro title="Kursanci">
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
                            <strong>
                              {t.name}
                              {t.nickname ? ` „${t.nickname}”` : ""}
                            </strong>
                            <span>{t.email}</span>
                            {data.stations
                              .filter((s) => s.session?.trainee_id === t.id)
                              .map((s) => (
                                <span key={s.id} className="at-station">
                                  Zalogowany: {s.name}
                                </span>
                              ))}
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
                          <button
                            className="text-button"
                            onClick={() => setManaged(t.id)}
                          >
                            Zarządzaj
                            <Pencil size={13} />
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
      {account && (
        <AccountManage
          key={account.id}
          account={account}
          kind="trainees"
          hasRides={data.attempts.some((a) => a.trainee_id === account.id)}
          onClose={() => setManaged("")}
          onChanged={refresh}
          notify={notify}
        />
      )}
    </>
  );
}

export function Plans({
  data,
  privileged,
  onModal,
  refresh,
  notify,
  ride,
  reloadRide,
}: {
  data: Data;
  privileged: boolean;
  onModal: (m: Modal) => void;
  refresh: () => Promise<void>;
  notify: (text: string, error?: boolean) => void;
  ride: Ride | null;
  reloadRide: () => Promise<void>;
}) {
  const [selected, setSelected] = useState(""),
    [busy, setBusy] = useState(false);
  const plan = data.plans.find((p) => p.id === selected) || data.plans[0];
  async function remove(path: string, question: string, done: string) {
    if (
      !(await confirmDialog({
        title: "Na pewno usunąć?",
        text: question,
        confirm: "Usuń",
        danger: true,
      }))
    )
      return;
    setBusy(true);
    try {
      await api(path, { method: "DELETE" });
      await refresh();
      notify(done);
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  async function status(item: PlanItem, value: string) {
    // Przy „Powtórzyć” i „Pominięte” instruktor może zostawić kursantowi krótką uwagę (co poprawić).
    let note = "";
    if (value === "repeat" || value === "skipped") {
      const repeat = value === "repeat";
      const answer = await askText({
        title: repeat ? "Skieruj do powtórzenia" : "Pomiń sesję",
        text: "Kursant zobaczy tę uwagę w swoim planie.",
        confirm: repeat ? "Do powtórzenia" : "Pomiń sesję",
        input: {
          label: repeat
            ? "Co poprawić przy powtórce (opcjonalnie)"
            : "Powód pominięcia (opcjonalnie)",
          value: item.note || "",
          suggestions: repeat
            ? [
                "Hamowanie przed zakrętami",
                "Równe czasy okrążeń",
                "Jazda bez wyjazdów poza tor",
              ]
            : ["Sesja nieaktualna", "Cel już osiągnięty"],
        },
      });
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
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageIntro title={privileged ? "Plany szkolenia" : "Twój plan"}>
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
                <div className="row-actions">
                  <button
                    className="icon-button"
                    aria-label="Zmień nazwę planu"
                    title="Zmień nazwę planu"
                    onClick={() => onModal({ kind: "plan", edit: plan.id })}
                  >
                    <Pencil size={16} />
                  </button>
                  <button
                    className="icon-button"
                    aria-label="Usuń plan"
                    title="Usuń plan"
                    disabled={busy}
                    onClick={() =>
                      void remove(
                        `/plans/${plan.id}`,
                        `Usunąć plan „${plan.title}” (${plan.trainee_name})? Przejazdy zostaną w historii, ale bez powiązania z planem.`,
                        "Plan usunięty.",
                      )
                    }
                  >
                    <Trash2 size={16} />
                  </button>
                  <Button
                    secondary
                    onClick={() => onModal({ kind: "item", id: plan.id })}
                  >
                    <Plus size={16} />
                    Dodaj sesję
                  </Button>
                </div>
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
                        {item.scheduled && (
                          <span>
                            <CalendarDays size={13} />
                            {new Date(
                              `${item.scheduled}T12:00`,
                            ).toLocaleDateString("pl-PL", {
                              day: "numeric",
                              month: "long",
                            })}
                          </span>
                        )}
                      </div>
                      <div className="criteria">
                        <Target size={15} />
                        <div>
                          <span>{item.criteria}</span>
                          <TargetList targets={item.targets} />
                        </div>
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
                        {!privileged && (
                          <StartPlanItem
                            data={data}
                            item={item}
                            ride={ride}
                            reload={async () => {
                              await Promise.all([reloadRide(), refresh()]);
                            }}
                            notify={notify}
                          />
                        )}
                        {privileged && (
                          <button
                            className="icon-button"
                            aria-label={`Edytuj sesję: ${item.title}`}
                            title="Edytuj sesję"
                            onClick={() =>
                              onModal({
                                kind: "item",
                                id: plan.id,
                                edit: item.id,
                              })
                            }
                          >
                            <Pencil size={15} />
                          </button>
                        )}
                        {privileged && (
                          <button
                            className="icon-button"
                            aria-label={`Usuń sesję: ${item.title}`}
                            title="Usuń sesję z planu"
                            disabled={busy}
                            onClick={() =>
                              void remove(
                                `/plan-items/${item.id}`,
                                `Usunąć sesję „${item.title}” z planu? Wykonane przejazdy zostaną w historii.`,
                                "Sesja usunięta z planu.",
                              )
                            }
                          >
                            <Trash2 size={15} />
                          </button>
                        )}
                        {privileged && (
                          <SearchSelect
                            compact
                            label=""
                            ariaLabel={`Status: ${item.title}`}
                            value={item.status}
                            onChange={(s) => status(item, s)}
                            options={[
                              ...[
                                "planned",
                                "ready",
                                "repeat",
                                "done",
                                "cut",
                                "passed",
                                "skipped",
                              ],
                              ...(item.status === "running" ? ["running"] : []),
                            ].map((s) => ({ value: s, label: statusNames[s] }))}
                            disabled={busy || item.status === "running"}
                          />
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
