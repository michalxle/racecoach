/** Lista pierwszych kroków na Przeglądzie: co zrobić, w jakiej kolejności i przycisk do każdego kroku. */
import { ArrowRight, Check } from "lucide-react";
import type { Data } from "./types";
import type { Modal, Page } from "./ui";

type Step = {
  title: string;
  text: string;
  done: boolean;
  label: string;
  go: () => void;
};

function StepList({ title, steps }: { title: string; steps: Step[] }) {
  const next = steps.findIndex((s) => !s.done);
  if (next < 0) return null;
  return (
    <section className="panel first-steps">
      <div className="panel-heading">
        <div>
          <span className="eyebrow">PIERWSZE KROKI</span>
          <h2>{title}</h2>
        </div>
        <span className="muted">
          {steps.filter((s) => s.done).length} z {steps.length}
        </span>
      </div>
      <ol>
        {steps.map((s, i) => (
          <li
            key={s.title}
            className={s.done ? "done" : i === next ? "next" : ""}
          >
            <span className="step-mark">
              {s.done ? <Check size={14} /> : i + 1}
            </span>
            <div>
              <strong>{s.title}</strong>
              {!s.done && <p>{s.text}</p>}
            </div>
            {!s.done && (
              <button
                className={`button small ${i === next ? "" : "secondary"}`}
                onClick={s.go}
              >
                {s.label}
                <ArrowRight size={14} />
              </button>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Znika po pierwszym zapisanym przejeździe. */
export function FirstSteps({
  data,
  onModal,
  onPage,
}: {
  data: Data;
  onModal: (m: Modal) => void;
  onPage: (p: Page) => void;
}) {
  if (data.attempts.some((a) => a.sample_count > 0)) return null;
  const online = data.stations.some((s) => s.online);
  return (
    <StepList
      title="Od pustego panelu do pierwszej jazdy"
      steps={[
        {
          title: "Dodaj stanowisko",
          text: "Nadaj nazwę komputerowi z grą i skopiuj token, który panel pokaże.",
          done: data.stations.length > 0,
          label: "Dodaj stanowisko",
          go: () => onModal({ kind: "pair" }),
        },
        {
          title: "Połącz komputer z grą",
          text: "Na tym komputerze uruchom START-Stanowisko.bat i wpisz adres centrali oraz token. Krok zaliczy się sam po połączeniu.",
          done: online,
          label: "Zobacz stanowiska",
          go: () => onPage("stations"),
        },
        {
          title: "Przygotuj stanowisko",
          text: "Panel sam doinstaluje na tym komputerze wszystko, czego brakuje: dodatek do gry, nakładki i głos trenera.",
          done: data.stations.some(
            (s) =>
              s.simulated ||
              (s.online && s.readiness?.individual.state === "ready"),
          ),
          label: "Przygotuj stanowisko",
          go: () => onPage("stations"),
        },
        {
          title: "Dodaj kursanta",
          text: "Kursant dostaje własne konto, historię i ustawienia kierownicy.",
          done: data.trainees.length > 0,
          label: "Dodaj kursanta",
          go: () => onModal({ kind: "trainee" }),
        },
        {
          title: "Przygotuj scenariusz",
          text: "Tor, auto i warunki, które można powtarzać i wpisać do planu.",
          done: data.exercises.some((e) => !e.archived),
          label: "Nowy scenariusz",
          go: () => onModal({ kind: "exercise" }),
        },
        {
          title: "Uruchom pierwszą sesję",
          text: "Wybierz scenariusz, kursanta i stanowisko. Gra włączy się sama.",
          done: false,
          label: "Nowa sesja",
          go: () => onModal({ kind: "run" }),
        },
      ]}
    />
  );
}
