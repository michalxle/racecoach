/** Własne okna pytań panelu (zamiast okienek przeglądarki) i dymki z wyjaśnieniami. */
import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { HelpCircle } from "lucide-react";
import { Dialog } from "./ui";

type Question = {
  title: string;
  text?: string;
  confirm: string;
  cancel?: string;
  /** Operacja, której nie da się cofnąć: czerwony przycisk. */
  danger?: boolean;
  /** Pole tekstowe; bez niego pytanie jest tylko potwierdzeniem. */
  input?: {
    label: string;
    value?: string;
    placeholder?: string;
    minLength?: number;
    maxLength?: number;
    type?: string;
    /** Gotowe odpowiedzi do kliknięcia. */
    suggestions?: string[];
  };
};
type Pending = Question & { resolve: (value: string | null) => void };

let show: ((question: Pending) => void) | null = null;

const open = (question: Question) =>
  new Promise<string | null>((resolve) =>
    show ? show({ ...question, resolve }) : resolve(null),
  );

/** Pytanie tak/nie. */
export const confirmDialog = (question: Omit<Question, "input">) =>
  open(question).then((value) => value !== null);

/** Pytanie z polem tekstowym; null = anulowano. */
export const askText = (
  question: Question & { input: NonNullable<Question["input"]> },
) => open(question);

function QuestionDialog({
  question,
  onAnswer,
}: {
  question: Pending;
  onAnswer: (value: string | null) => void;
}) {
  const { input } = question;
  const [value, setValue] = useState(input?.value ?? "");
  function submit(e: FormEvent) {
    e.preventDefault();
    onAnswer(value.trim());
  }
  return (
    <Dialog title={question.title} onClose={() => onAnswer(null)}>
      <form onSubmit={submit}>
        {question.text && <p>{question.text}</p>}
        {input && (
          <>
            <label>
              {input.label}
              <input
                autoFocus
                type={input.type ?? "text"}
                autoComplete={
                  input.type === "password" ? "new-password" : undefined
                }
                required={!!input.minLength}
                minLength={input.minLength}
                maxLength={input.maxLength ?? 300}
                placeholder={input.placeholder}
                value={value}
                onChange={(e) => setValue(e.target.value)}
              />
            </label>
            {input.suggestions && (
              <div className="quick-messages">
                {input.suggestions.map((s) => (
                  <button
                    type="button"
                    className="chip"
                    key={s}
                    onClick={() => setValue(s)}
                  >
                    {s}
                  </button>
                ))}
              </div>
            )}
          </>
        )}
        <div className="dialog-actions">
          <button
            type="button"
            className="button secondary"
            autoFocus={!input && question.danger}
            onClick={() => onAnswer(null)}
          >
            {question.cancel ?? "Anuluj"}
          </button>
          <button className={`button ${question.danger ? "danger" : ""}`}>
            {question.confirm}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

/** Miejsce na okna pytań – raz w aplikacji. */
export function DialogHost() {
  const [question, setQuestion] = useState<Pending | null>(null);
  useEffect(() => {
    show = setQuestion;
    return () => {
      show = null;
    };
  }, []);
  if (!question) return null;
  return (
    <QuestionDialog
      key={question.title}
      question={question}
      onAnswer={(value) => {
        question.resolve(value);
        setQuestion(null);
      }}
    />
  );
}

/** Znak zapytania z wyjaśnieniem po najechaniu, dotknięciu albo wejściu klawiszem Tab. */
export function Tip({ children }: { children: ReactNode }) {
  const id = useId();
  const anchor = useRef<HTMLButtonElement>(null),
    bubble = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  const hide = () => setOpen(false);
  useEffect(() => {
    const a = anchor.current,
      b = bubble.current;
    if (!open || !a || !b) return;
    // Warstwa „popover” leży nad oknami dialogowymi i nie jest przycinana przez przewijane tabele.
    b.showPopover();
    const from = a.getBoundingClientRect(),
      size = b.getBoundingClientRect();
    const left = from.left + from.width / 2 - size.width / 2;
    b.style.left = `${Math.max(8, Math.min(left, innerWidth - size.width - 8))}px`;
    b.style.top = `${from.top > size.height + 14 ? from.top - size.height - 8 : from.bottom + 8}px`;
    // Samo „mouseleave” nie wystarcza: nie przychodzi, gdy strona odświeży się albo przewinie pod kursorem.
    const outside = (e: Event) => {
      if (!(e.target instanceof Node && a.contains(e.target))) hide();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      e.preventDefault();
      hide();
    };
    window.addEventListener("pointermove", outside, true);
    window.addEventListener("pointerdown", outside, true);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("blur", hide);
    window.addEventListener("keydown", key, true);
    return () => {
      window.removeEventListener("pointermove", outside, true);
      window.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("blur", hide);
      window.removeEventListener("keydown", key, true);
      if (b.matches(":popover-open")) b.hidePopover();
    };
  }, [open]);
  return (
    <>
      <button
        type="button"
        ref={anchor}
        className="tip-button"
        aria-label="Wyjaśnienie"
        aria-describedby={id}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={hide}
        // Tylko przejście klawiszem Tab; kliknięcie i otwarcie okna też ustawiają fokus, a wtedy dymek by został.
        onFocus={(e) =>
          e.currentTarget.matches(":focus-visible") && setOpen(true)
        }
        onBlur={hide}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setOpen(true);
        }}
      >
        <HelpCircle size={14} />
      </button>
      <span
        ref={bubble}
        id={id}
        role="tooltip"
        popover="manual"
        className="tip-bubble"
      >
        {children}
      </span>
    </>
  );
}
