/** Konta: „Moje konto”, edycja kursanta i instruktora, reset hasła, usuwanie i archiwum. */
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { KeyRound, Pencil, Plus, Trash2 } from "lucide-react";
import { api, post } from "./api";
import type { Trainee, User } from "./types";
import { Button, Dialog } from "./ui";

type Notify = (text: string, error?: boolean) => void;

const send = (path: string, method: "PATCH" | "DELETE", body?: unknown) =>
  api<{ archived?: boolean }>(path, {
    method,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

/** Formularz zapisujący pola tekstowe; błąd zostaje przy formularzu. */
function Fields({
  fields,
  submit,
  label,
  secondary = false,
}: {
  fields: {
    key: string;
    label: string;
    value?: string;
    type?: "text" | "email" | "password" | "area";
    min?: number;
    max?: number;
    hint?: string;
  }[];
  submit: (values: Record<string, string>) => Promise<unknown>;
  label: string;
  secondary?: boolean;
}) {
  const initial = () =>
    Object.fromEntries(fields.map((f) => [f.key, f.value ?? ""]));
  const [values, setValues] = useState<Record<string, string>>(initial);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await submit(values);
      // Hasła nie zostają w polach po zapisie.
      setValues((v) => ({
        ...v,
        ...Object.fromEntries(
          fields.filter((f) => f.type === "password").map((f) => [f.key, ""]),
        ),
      }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="station-manage" onSubmit={save}>
      {fields.map((f) => (
        <label key={f.key}>
          {f.label}
          {f.type === "area" ? (
            <textarea
              value={values[f.key]}
              maxLength={f.max}
              onChange={(e) =>
                setValues({ ...values, [f.key]: e.target.value })
              }
            />
          ) : (
            <input
              type={f.type ?? "text"}
              autoComplete={f.type === "password" ? "new-password" : "off"}
              value={values[f.key]}
              required={!!f.min}
              minLength={f.min}
              maxLength={f.max ?? 200}
              onChange={(e) =>
                setValues({ ...values, [f.key]: e.target.value })
              }
            />
          )}
          {f.hint && <small className="muted">{f.hint}</small>}
        </label>
      ))}
      {error && (
        <div className="notice error" role="alert">
          {error}
        </div>
      )}
      <button
        className={`button small${secondary ? " secondary" : ""}`}
        disabled={busy}
      >
        {label}
      </button>
    </form>
  );
}

const NICK_HINT =
  "Widoczny w rankingach, nakładkach i jako nazwa kierowcy w grze. Pusty = imię i nazwisko.";

export function MyAccount({
  user,
  onClose,
  onSaved,
  notify,
}: {
  user: User;
  onClose: () => void;
  onSaved: (user: User) => void;
  notify: Notify;
}) {
  const instructor = user.role !== "trainee";
  return (
    <Dialog
      title="Moje konto"
      subtitle={`${user.name} · ${user.email}`}
      onClose={onClose}
    >
      <Fields
        fields={[
          ...(instructor
            ? [
                {
                  key: "name",
                  label: "Imię i nazwisko",
                  value: user.name,
                  min: 2,
                  max: 100,
                },
              ]
            : []),
          {
            key: "nickname",
            label: "Nick",
            value: user.nickname,
            max: 30,
            hint: NICK_HINT,
          },
        ]}
        label="Zapisz"
        submit={async (v) => {
          onSaved(await api<User>("/auth/me", patch(v)));
          notify("Zapisano ustawienia konta.");
        }}
      />
      {!instructor && (
        <p className="muted">
          Imię, nazwisko i e-mail zmienia instruktor. Siłę zwrotną, przyciski i
          pedały ustawisz w zakładce Sterowanie i sprzęt.
        </p>
      )}
      <section className="station-manage-block">
        <h3>
          <KeyRound size={15} /> Zmiana hasła
        </h3>
        <Fields
          fields={[
            {
              key: "current",
              label: "Obecne hasło",
              type: "password",
              min: 1,
            },
            {
              key: "password",
              label: "Nowe hasło (min. 10 znaków)",
              type: "password",
              min: 10,
            },
            {
              key: "repeat",
              label: "Powtórz nowe hasło",
              type: "password",
              min: 10,
            },
          ]}
          label="Zmień hasło"
          secondary
          submit={async ({ current, password, repeat }) => {
            if (password !== repeat)
              throw new Error("Nowe hasła różnią się od siebie.");
            await post("/auth/password", { current, password });
            notify("Hasło zmienione. Inne urządzenia zostały wylogowane.");
          }}
        />
      </section>
    </Dialog>
  );
}

const patch = (body: unknown) => ({
  method: "PATCH",
  body: JSON.stringify(body),
});

/** Edycja konta przez instruktora (kursant albo inny instruktor). */
export function AccountManage({
  account,
  kind,
  hasRides = false,
  onClose,
  onChanged,
  notify,
}: {
  account: {
    id: string;
    name: string;
    email: string;
    nickname?: string;
    notes?: string;
  };
  kind: "trainees" | "instructors";
  hasRides?: boolean;
  onClose: () => void;
  onChanged: () => Promise<void>;
  notify: Notify;
}) {
  const [confirm, setConfirm] = useState(false),
    [error, setError] = useState("");
  const base = `/${kind}/${encodeURIComponent(account.id)}`;
  const trainee = kind === "trainees";
  async function remove() {
    setError("");
    try {
      const result = await send(base, "DELETE");
      await onChanged();
      notify(
        !trainee || result.archived
          ? "Konto wyłączone. Historia przejazdów i rankingi zostały zachowane."
          : "Konto usunięte.",
      );
      onClose();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <Dialog
      title={trainee ? "Konto kursanta" : "Konto instruktora"}
      subtitle={account.name}
      onClose={onClose}
    >
      <Fields
        fields={[
          {
            key: "name",
            label: "Imię i nazwisko",
            value: account.name,
            min: 2,
            max: 100,
          },
          {
            key: "email",
            label: "E-mail (login)",
            type: "email",
            value: account.email,
            min: 3,
          },
          {
            key: "nickname",
            label: "Nick",
            value: account.nickname,
            max: 30,
            hint: NICK_HINT,
          },
          ...(trainee
            ? [
                {
                  key: "notes",
                  label: "Notatki instruktora (kursant ich nie widzi)",
                  type: "area" as const,
                  value: account.notes,
                  max: 4000,
                },
              ]
            : []),
        ]}
        label="Zapisz"
        submit={async (v) => {
          await send(base, "PATCH", v);
          await onChanged();
          notify("Zapisano konto.");
        }}
      />
      <section className="station-manage-block">
        <h3>
          <KeyRound size={15} /> Reset hasła
        </h3>
        <Fields
          fields={[
            {
              key: "password",
              label: "Nowe hasło (min. 10 znaków)",
              type: "password",
              min: 10,
              hint: "Przekaż je osobiście. Konto zostanie wylogowane ze wszystkich urządzeń.",
            },
          ]}
          label="Ustaw nowe hasło"
          secondary
          submit={async ({ password }) => {
            await post(`${base}/password`, { password });
            notify("Nowe hasło ustawione.");
          }}
        />
      </section>
      <section className="station-manage-block danger">
        <h3>
          <Trash2 size={15} /> Usuń konto
        </h3>
        <p className="muted">
          {!trainee
            ? "Instruktor od razu traci dostęp. Jego wpisy i zatwierdzone wzorce zostają."
            : hasRides
              ? "Kursant traci dostęp i znika z list, a jego przejazdy i rankingi zostają. Konto można przywrócić z archiwum."
              : "Kursant nie ma przejazdów, więc konto i jego plany zostaną usunięte na stałe."}
        </p>
        {error && (
          <div className="notice error" role="alert">
            {error}
          </div>
        )}
        <div className="station-manage-actions">
          {confirm ? (
            <>
              <button
                type="button"
                className="button danger small"
                onClick={() => void remove()}
              >
                Tak, usuń „{account.name}”
              </button>
              <button
                type="button"
                className="button secondary small"
                onClick={() => setConfirm(false)}
              >
                Anuluj
              </button>
            </>
          ) : (
            <button
              type="button"
              className="button secondary small"
              onClick={() => setConfirm(true)}
            >
              <Trash2 size={14} /> Usuń konto…
            </button>
          )}
        </div>
      </section>
    </Dialog>
  );
}

/** Archiwum kursantów i konta instruktorów – pod listą kursantów. */
export function OtherAccounts({
  refresh,
  notify,
  trainees,
}: {
  refresh: () => Promise<void>;
  notify: Notify;
  trainees: Trainee[];
}) {
  type Row = Trainee & { self?: boolean };
  const [archived, setArchived] = useState<Row[]>([]),
    [instructors, setInstructors] = useState<Row[]>([]),
    [edited, setEdited] = useState<Row | null>(null),
    [adding, setAdding] = useState(false);
  const load = useCallback(async () => {
    const [a, i] = await Promise.all([
      api<Row[]>("/trainees/archived"),
      api<Row[]>("/instructors"),
    ]);
    setArchived(a);
    setInstructors(i);
  }, []);
  // Lista kursantów zmienia się po usunięciu i przywróceniu – archiwum odświeża się razem z nią.
  useEffect(() => {
    load().catch(() => {});
  }, [load, trainees.length]);
  return (
    <>
      {archived.length > 0 && (
        <section className="panel">
          <div className="panel-heading">
            <h2>
              Archiwum kursantów{" "}
              <span className="count">{archived.length}</span>
            </h2>
          </div>
          <div className="account-list">
            {archived.map((t) => (
              <div key={t.id}>
                <span>
                  <strong>{t.name}</strong> <small>{t.email}</small>
                </span>
                <button
                  className="text-button"
                  onClick={() =>
                    void post(`/trainees/${t.id}/restore`)
                      .then(refresh)
                      .then(load)
                      .then(() => notify(`Przywrócono konto: ${t.name}.`))
                      .catch((e: Error) => notify(e.message, true))
                  }
                >
                  Przywróć
                </button>
              </div>
            ))}
          </div>
        </section>
      )}
      <section className="panel">
        <div className="panel-heading">
          <h2>
            Instruktorzy <span className="count">{instructors.length}</span>
          </h2>
          <Button secondary onClick={() => setAdding(true)}>
            <Plus size={16} />
            Dodaj instruktora
          </Button>
        </div>
        <div className="account-list">
          {instructors.map((i) => (
            <div key={i.id}>
              <span>
                <strong>{i.name}</strong> <small>{i.email}</small>
              </span>
              {i.self ? (
                <small className="muted">to Ty – zmiany w „Moje konto”</small>
              ) : (
                <button className="text-button" onClick={() => setEdited(i)}>
                  <Pencil size={13} /> Zarządzaj
                </button>
              )}
            </div>
          ))}
        </div>
      </section>
      {edited && (
        <AccountManage
          account={edited}
          kind="instructors"
          onClose={() => setEdited(null)}
          onChanged={load}
          notify={notify}
        />
      )}
      {adding && (
        <Dialog
          title="Nowy instruktor"
          subtitle="Dostaje pełne uprawnienia: stanowiska, kursanci, sesje i konta."
          onClose={() => setAdding(false)}
        >
          <Fields
            fields={[
              { key: "name", label: "Imię i nazwisko", min: 2, max: 100 },
              { key: "email", label: "E-mail (login)", type: "email", min: 3 },
              {
                key: "password",
                label: "Hasło początkowe (min. 10 znaków)",
                type: "password",
                min: 10,
              },
            ]}
            label="Dodaj"
            submit={async (v) => {
              await post("/instructors", v);
              await load();
              setAdding(false);
              notify("Dodano instruktora.");
            }}
          />
        </Dialog>
      )}
    </>
  );
}
