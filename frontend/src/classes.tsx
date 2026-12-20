/** Zajęcia: kalendarz instruktora z poczekalnią oraz zapisy kursanta (panel i ekran stanowiska). */
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  CalendarPlus,
  Check,
  DoorOpen,
  Pencil,
  Play,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { api, post } from "./api";
import { confirmDialog } from "./dialogs";
import type { Data } from "./types";
import { Badge, Dialog, modeName } from "./ui";

type Notify = (text: string, error?: boolean) => void;

export type Member = {
  trainee_id: string;
  name: string;
  nickname: string;
  station_id: string | null;
  station_name: string | null;
  self_signed: boolean;
  /** Zalogowany na swoim stanowisku. */
  present: boolean;
  /** Miejsce na liście rezerwowej; 0 = ma miejsce na zajęciach. */
  reserve: number;
};
export type ClassItem = {
  id: string;
  title: string;
  mode: "individual" | "multiplayer";
  starts: number;
  duration: number;
  capacity: number;
  open_signup: boolean;
  note: string;
  status: "planned" | "done" | "cancelled";
  room: boolean;
  exercises: { id: string; title: string; archived: number }[];
  members: Member[];
};
type OpenClass = Pick<
  ClassItem,
  | "id"
  | "title"
  | "mode"
  | "starts"
  | "duration"
  | "note"
  | "capacity"
  | "status"
  | "open_signup"
> & {
  exercises: string[];
  taken: number;
  waiting: number;
  mine: boolean;
  reserve: number;
  station: string | null;
};

const time = (t: number) =>
  new Intl.DateTimeFormat("pl-PL", {
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(t * 1000));
const span = (c: { starts: number; duration: number }) =>
  `${time(c.starts)}–${time(c.starts + c.duration * 60)}`;
const day = (t: number) =>
  new Intl.DateTimeFormat("pl-PL", {
    weekday: "long",
    day: "numeric",
    month: "long",
  }).format(new Date(t * 1000));
/** Wartość pola datetime-local w czasie lokalnym. */
const local = (d: Date) =>
  new Date(d.getTime() - d.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);

export function useClasses() {
  const [classes, setClasses] = useState<ClassItem[]>([]);
  const reload = useCallback(async () => {
    await api<ClassItem[]>("/classes")
      .then(setClasses)
      .catch(() => {});
  }, []);
  useEffect(() => {
    void reload();
    const timer = setInterval(() => void reload(), 5000);
    return () => clearInterval(timer);
  }, [reload]);
  return [classes, reload] as const;
}

function ClassForm({
  data,
  edited,
  initialDay,
  onClose,
  onSaved,
}: {
  data: Data;
  edited: ClassItem | null;
  initialDay: Date;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const [title, setTitle] = useState(edited?.title ?? ""),
    [mode, setMode] = useState<ClassItem["mode"]>(edited?.mode ?? "individual"),
    [starts, setStarts] = useState(() => {
      if (edited) return local(new Date(edited.starts * 1000));
      const next = new Date(initialDay);
      next.setHours(new Date().getHours() + 1, 0, 0, 0);
      return local(next);
    }),
    [duration, setDuration] = useState(String(edited?.duration ?? 60)),
    [capacity, setCapacity] = useState(
      String(edited?.capacity ?? Math.max(1, data.stations.length)),
    ),
    [signup, setSignup] = useState(edited?.open_signup ?? false),
    [note, setNote] = useState(edited?.note ?? ""),
    [exercises, setExercises] = useState<string[]>(
      edited?.exercises.map((e) => e.id) ?? [],
    ),
    [people, setPeople] = useState<string[]>([]),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const available = data.exercises.filter(
    (e) => !e.archived && [mode, "either"].includes(e.mode),
  );
  const toggle = (list: string[], id: string) =>
    list.includes(id) ? list.filter((x) => x !== id) : [...list, id];
  async function save(e: FormEvent) {
    e.preventDefault();
    const chosen = exercises.filter((id) => available.some((x) => x.id === id));
    if (!chosen.length) {
      setError("Wybierz co najmniej jeden scenariusz.");
      return;
    }
    setBusy(true);
    setError("");
    const body = {
      title: title.trim(),
      mode,
      starts: new Date(starts).getTime() / 1000,
      duration: Number(duration),
      capacity: Number(capacity),
      open_signup: signup,
      note: note.trim(),
      exercise_ids: chosen,
    };
    try {
      if (edited)
        await api(`/classes/${edited.id}`, {
          method: "PUT",
          body: JSON.stringify(body),
        });
      else await post("/classes", { ...body, trainee_ids: people });
      await onSaved();
      onClose();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }
  return (
    <Dialog
      title={edited ? "Edytuj zajęcia" : "Nowe zajęcia"}
      onClose={onClose}
    >
      <form onSubmit={save}>
        <label>
          Nazwa
          <input
            required
            minLength={2}
            maxLength={150}
            autoFocus
            value={title}
            placeholder="np. Trening w deszczu"
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        <div className="form-grid">
          <label>
            Początek
            <input
              type="datetime-local"
              required
              value={starts}
              onChange={(e) => setStarts(e.target.value)}
            />
          </label>
          <label>
            Czas trwania (min)
            <input
              type="number"
              required
              min={10}
              max={720}
              value={duration}
              onChange={(e) => setDuration(e.target.value)}
            />
          </label>
          <label>
            Rodzaj
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as ClassItem["mode"])}
            >
              <option value="individual">Solo – każdy jedzie osobno</option>
              <option value="multiplayer">Grupowe – wspólna sesja</option>
            </select>
          </label>
          <label>
            Liczba miejsc
            <input
              type="number"
              required
              min={1}
              max={100}
              value={capacity}
              onChange={(e) => setCapacity(e.target.value)}
            />
          </label>
        </div>
        <fieldset className="pick-list">
          <legend>Scenariusze</legend>
          {available.map((e) => (
            <label key={e.id}>
              <input
                type="checkbox"
                checked={exercises.includes(e.id)}
                onChange={() => setExercises(toggle(exercises, e.id))}
              />
              {e.title}
            </label>
          ))}
          {!available.length && <p>Brak scenariuszy dla tego rodzaju zajęć.</p>}
        </fieldset>
        {!edited && (
          <fieldset className="pick-list">
            <legend>
              Kursanci · {people.length} z {capacity || 0}
            </legend>
            {data.trainees.map((t) => (
              <label key={t.id}>
                <input
                  type="checkbox"
                  checked={people.includes(t.id)}
                  disabled={
                    !people.includes(t.id) && people.length >= Number(capacity)
                  }
                  onChange={() => setPeople(toggle(people, t.id))}
                />
                {t.name}
              </label>
            ))}
          </fieldset>
        )}
        <label className="check-line">
          <input
            type="checkbox"
            checked={signup}
            onChange={(e) => setSignup(e.target.checked)}
          />
          Kursanci mogą zapisać się sami (po wypełnieniu miejsc na listę
          rezerwową)
        </label>
        <label>
          Informacja dla kursantów (opcjonalnie)
          <textarea
            rows={2}
            maxLength={1000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        {error && (
          <div className="notice error" role="alert">
            {error}
          </div>
        )}
        <div className="dialog-actions">
          <button type="button" className="button secondary" onClick={onClose}>
            Anuluj
          </button>
          <button className="button" disabled={busy}>
            {busy ? "Zapisywanie…" : "Zapisz"}
            <Check size={15} />
          </button>
        </div>
      </form>
    </Dialog>
  );
}

/** Jedne zajęcia: lista osób, przydział stanowisk, poczekalnia i start. */
function ClassCard({
  item,
  data,
  onEdit,
  reload,
  notify,
}: {
  item: ClassItem;
  data: Data;
  onEdit?: () => void;
  reload: () => Promise<void>;
  notify: Notify;
}) {
  const [busy, setBusy] = useState(false),
    [exercise, setExercise] = useState(item.exercises[0]?.id ?? ""),
    [laps, setLaps] = useState(""),
    [qualify, setQualify] = useState(""),
    [requiredStop, setRequiredStop] = useState(false);
  const planned = item.status === "planned";
  const inside = item.members.filter((m) => !m.reserve),
    reserve = item.members.filter((m) => m.reserve);
  const seated = inside.filter((m) => m.station_id).length;
  const outside = data.trainees.filter(
    (t) => !item.members.some((m) => m.trainee_id === t.id),
  );
  async function run<T>(action: () => Promise<T>, done?: string) {
    setBusy(true);
    try {
      const result = await action();
      await reload();
      if (done) notify(done);
      return result;
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  const remove = (m: Member) =>
    run(() =>
      api(`/classes/${item.id}/members/${m.trainee_id}`, { method: "DELETE" }),
    );
  // Grupa posadzona bez planowania nie ma listy scenariuszy: do wyboru są wszystkie pasujące.
  const scenarios = item.exercises.length
    ? item.exercises
    : data.exercises.filter(
        (e) => !e.archived && [item.mode, "either"].includes(e.mode),
      );
  const chosen = scenarios.find((e) => e.id === exercise) ?? scenarios[0];
  const missing = inside.filter((m) => m.station_id && !m.present);
  async function start() {
    if (
      item.room &&
      missing.length &&
      !(await confirmDialog({
        title: "Uruchomić mimo to?",
        text: `Przy stanowisku nie zalogowali się jeszcze: ${missing.map((m) => m.name).join(", ")}. Gra uruchomi się także u nich.`,
        confirm: "Uruchom",
        cancel: "Poczekaj",
      }))
    )
      return;
    const result = await run(() =>
      post<{ started: number; problems: string[] }>(
        `/classes/${item.id}/start`,
        {
          exercise_id: chosen.id,
          race_laps: item.mode === "multiplayer" && laps ? Number(laps) : null,
          qualify_min: laps && qualify ? Number(qualify) : null,
          required_stop: !!laps && requiredStop,
        },
      ),
    );
    if (result)
      notify(
        result.problems.length
          ? `Nie wszyscy wystartowali. ${result.problems.join("; ")}`
          : "Gra uruchomi się sama, gdy stanowiska będą gotowe.",
        result.problems.length > 0,
      );
  }
  async function cancel() {
    const people = planned && item.members.length > 0;
    const sure = await confirmDialog({
      title: people ? "Odwołać zajęcia?" : "Usunąć zajęcia?",
      text: people
        ? "Zapisane osoby zobaczą, że zajęcia są odwołane."
        : "Znikną z kalendarza.",
      confirm: people ? "Odwołaj" : "Usuń",
      cancel: "Wróć",
      danger: true,
    });
    if (sure) await run(() => api(`/classes/${item.id}`, { method: "DELETE" }));
  }
  return (
    <article className={`class-card ${item.room ? "open" : ""}`}>
      <header>
        <time>{span(item)}</time>
        <div>
          <strong>{item.title}</strong>
          <span>
            {modeName(item.mode)} · {inside.length} z {item.capacity} miejsc
            {reserve.length > 0 && ` · rezerwa ${reserve.length}`}
            {item.open_signup && planned && " · zapisy otwarte"}
          </span>
        </div>
        {!planned && (
          <Badge
            status={item.status === "done" ? "completed" : "interrupted"}
            label={item.status === "done" ? "Zakończone" : "Odwołane"}
          />
        )}
        {planned && onEdit && item.exercises.length > 0 && (
          <button
            className="icon-button"
            aria-label={`Edytuj zajęcia ${item.title}`}
            onClick={onEdit}
          >
            <Pencil size={16} />
          </button>
        )}
        <button
          className="icon-button"
          aria-label={`${planned && item.members.length ? "Odwołaj" : "Usuń"} zajęcia ${item.title}`}
          disabled={busy}
          onClick={() => void cancel()}
        >
          <Trash2 size={16} />
        </button>
      </header>
      <ul>
        {inside.map((m) => (
          <li key={m.trainee_id}>
            <strong>{m.name}</strong>
            {planned && item.room && m.station_id && (
              <Badge
                status={m.present ? "ready" : "preparing"}
                label={m.present ? "Na miejscu" : "Czekamy"}
              />
            )}
            {planned ? (
              <>
                <select
                  aria-label={`Stanowisko: ${m.name}`}
                  value={m.station_id ?? ""}
                  disabled={busy}
                  onChange={(e) =>
                    void run(() =>
                      api(`/classes/${item.id}/seats`, {
                        method: "PUT",
                        body: JSON.stringify({
                          trainee_id: m.trainee_id,
                          station_id: e.target.value || null,
                        }),
                      }),
                    )
                  }
                >
                  <option value="">Bez stanowiska</option>
                  {data.stations.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
                <button
                  className="icon-button"
                  aria-label={`Usuń z zajęć: ${m.name}`}
                  disabled={busy}
                  onClick={() => void remove(m)}
                >
                  <X size={15} />
                </button>
              </>
            ) : (
              <span className="muted">{m.station_name}</span>
            )}
          </li>
        ))}
        {reserve.map((m) => (
          <li key={m.trainee_id} className="reserve">
            <strong>{m.name}</strong>
            <span className="muted">Lista rezerwowa, {m.reserve}.</span>
            {planned && (
              <button
                className="icon-button"
                aria-label={`Usuń z zajęć: ${m.name}`}
                disabled={busy}
                onClick={() => void remove(m)}
              >
                <X size={15} />
              </button>
            )}
          </li>
        ))}
      </ul>
      {planned && (
        <footer>
          {outside.length > 0 && (
            <select
              aria-label="Dodaj kursanta do zajęć"
              value=""
              disabled={busy}
              onChange={(e) =>
                void run(() =>
                  post(`/classes/${item.id}/members`, {
                    trainee_id: e.target.value,
                  }),
                )
              }
            >
              <option value="">Dodaj kursanta…</option>
              {outside.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          )}
          <button
            className="button secondary small"
            disabled={busy || (!item.room && !seated)}
            title={
              item.room || seated
                ? "Stanowiska pokazują, kto ma przy nich usiąść, i czekają na hasło tej osoby"
                : "Najpierw przypisz osoby do stanowisk"
            }
            onClick={() =>
              void run(
                () => post(`/classes/${item.id}/room`, { open: !item.room }),
                item.room
                  ? "Poczekalnia zamknięta."
                  : "Poczekalnia otwarta. Stanowiska czekają na przypisane osoby.",
              )
            }
          >
            <DoorOpen size={15} />
            {item.room ? "Zamknij poczekalnię" : "Otwórz poczekalnię"}
          </button>
          {item.room && (
            <button
              className="button secondary small"
              disabled={busy}
              onClick={() =>
                void run(
                  () => post(`/classes/${item.id}/finish`),
                  "Zajęcia zakończone.",
                )
              }
            >
              <Check size={15} />
              Zakończ zajęcia
            </button>
          )}
          <div className="class-start">
            {scenarios.length > 1 && (
              <select
                aria-label="Scenariusz do uruchomienia"
                value={chosen?.id}
                onChange={(e) => setExercise(e.target.value)}
              >
                {scenarios.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.title}
                  </option>
                ))}
              </select>
            )}
            {item.mode === "multiplayer" && (
              <input
                type="number"
                min={1}
                max={200}
                value={laps}
                placeholder="Okrążenia wyścigu"
                aria-label="Liczba okrążeń wyścigu (puste = wspólna jazda)"
                title="Puste pole: wspólna jazda bez wyścigu"
                onChange={(e) => setLaps(e.target.value)}
              />
            )}
            {item.mode === "multiplayer" && laps && (
              <>
                <input
                  type="number"
                  min={2}
                  max={60}
                  value={qualify}
                  placeholder="Kwalifikacje (min)"
                  aria-label="Czas kwalifikacji w minutach (puste = bez kwalifikacji)"
                  title="Puste pole: wyścig bez kwalifikacji"
                  onChange={(e) => setQualify(e.target.value)}
                />
                <label className="class-stop">
                  <input
                    type="checkbox"
                    checked={requiredStop}
                    onChange={(e) => setRequiredStop(e.target.checked)}
                  />
                  Obowiązkowy postój
                </label>
              </>
            )}
            <button
              className="button small"
              disabled={busy || !seated || !chosen}
              onClick={() => void start()}
            >
              <Play size={14} />
              Uruchom jazdę
            </button>
          </div>
        </footer>
      )}
    </article>
  );
}

/** Zajęcia wybranego dnia na pulpicie instruktora. */
export function DayClasses({
  classes,
  data,
  selected,
  reload,
  notify,
}: {
  classes: ClassItem[];
  data: Data;
  selected: Date;
  reload: () => Promise<void>;
  notify: Notify;
}) {
  const [form, setForm] = useState<{ edited: ClassItem | null } | null>(null);
  return (
    <section className="panel nl-classes">
      <div className="nl-head line">
        <h2>Zajęcia</h2>
        <button
          className="button secondary small"
          onClick={() => setForm({ edited: null })}
        >
          <CalendarPlus size={15} />
          Nowe zajęcia
        </button>
      </div>
      {classes.map((c) => (
        <ClassCard
          key={c.id}
          item={c}
          data={data}
          reload={reload}
          notify={notify}
          onEdit={() => setForm({ edited: c })}
        />
      ))}
      {!classes.length && (
        <p className="nl-empty">
          Tego dnia nie ma zajęć. Zaplanuj je i otwórz zapisy albo sam wybierz
          kursantów.
        </p>
      )}
      {form && (
        <ClassForm
          data={data}
          edited={form.edited}
          initialDay={selected}
          onClose={() => setForm(null)}
          onSaved={reload}
        />
      )}
    </section>
  );
}

/** Zapisy na zajęcia: ta sama lista w panelu kursanta i na ekranie stanowiska. */
export function OpenClasses({ notify }: { notify: Notify }) {
  const [classes, setClasses] = useState<OpenClass[]>([]),
    [busy, setBusy] = useState("");
  const load = useCallback(async () => {
    await api<OpenClass[]>("/classes/open")
      .then(setClasses)
      .catch(() => {});
  }, []);
  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 8000);
    return () => clearInterval(timer);
  }, [load]);
  if (!classes.length) return null;
  async function change(c: OpenClass) {
    if (
      c.mine &&
      !(await confirmDialog({
        title: "Wypisać się z zajęć?",
        text: "Twoje miejsce dostanie następna osoba z listy rezerwowej.",
        confirm: "Wypisz mnie",
        cancel: "Zostaję",
        danger: true,
      }))
    )
      return;
    setBusy(c.id);
    try {
      if (c.mine) {
        await api(`/classes/${c.id}/signup`, { method: "DELETE" });
        notify("Wypisano z zajęć.");
      } else {
        const { reserve } = await post<{ reserve: number }>(
          `/classes/${c.id}/signup`,
        );
        notify(
          reserve
            ? `Jesteś na liście rezerwowej, miejsce ${reserve}. Gdy zwolni się miejsce, awansujesz od razu.`
            : "Masz miejsce na zajęciach.",
        );
      }
      await load();
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy("");
    }
  }
  return (
    <section className="panel open-classes">
      <div className="panel-heading">
        <h2>Zajęcia</h2>
      </div>
      <ul>
        {classes.map((c) => (
          <li key={c.id}>
            <div>
              <span className="nl-meta">
                {day(c.starts)}, {span(c)}
              </span>
              <strong>{c.title}</strong>
              <span className="muted">
                {modeName(c.mode)} · {c.exercises.join(", ")}
              </span>
              {c.note && <span className="muted">{c.note}</span>}
            </div>
            <div className="class-place">
              {c.status === "cancelled" ? (
                <Badge status="interrupted" label="Odwołane" />
              ) : c.mine ? (
                c.reserve ? (
                  <Badge status="preparing" label={`Rezerwa, ${c.reserve}.`} />
                ) : (
                  <Badge status="ready" label={c.station ?? "Masz miejsce"} />
                )
              ) : (
                <span>
                  {c.taken < c.capacity
                    ? `Wolne miejsca: ${c.capacity - c.taken}`
                    : `Komplet, w rezerwie: ${c.waiting}`}
                </span>
              )}
              {c.status === "planned" && (
                <button
                  className={`button small ${c.mine ? "secondary" : ""}`}
                  disabled={busy === c.id}
                  onClick={() => void change(c)}
                >
                  {!c.mine && <Plus size={14} />}
                  {c.mine
                    ? "Wypisz mnie"
                    : c.taken < c.capacity
                      ? "Zapisz mnie"
                      : "Na listę rezerwową"}
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Otwarte poczekalnie w zakładce Stanowiska: kto już usiadł i start bez przechodzenia do kalendarza. */
export function OpenRooms({ data, notify }: { data: Data; notify: Notify }) {
  const [classes, reload] = useClasses();
  const open = classes.filter((c) => c.status === "planned" && c.room);
  if (!open.length) return null;
  return (
    <section className="panel nl-classes open-rooms" aria-label="Poczekalnia">
      {open.map((c) => (
        <ClassCard
          key={c.id}
          item={c}
          data={data}
          reload={reload}
          notify={notify}
        />
      ))}
    </section>
  );
}

/** „Posadź grupę”: wybór osób, automatyczne rozsadzenie i od razu otwarta poczekalnia. */
export function SeatGroupDialog({
  data,
  onClose,
  notify,
}: {
  data: Data;
  onClose: () => void;
  notify: Notify;
}) {
  const stations = data.stations.filter((s) => s.online && !s.attempt);
  const [mode, setMode] = useState<ClassItem["mode"]>("individual"),
    [seats, setSeats] = useState<{ trainee_id: string; station_id: string }[]>(
      [],
    ),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const free = (taken: { station_id: string }[]) =>
    stations.filter((s) => !taken.some((t) => t.station_id === s.id));
  function toggle(id: string) {
    if (seats.some((s) => s.trainee_id === id))
      return setSeats(seats.filter((s) => s.trainee_id !== id));
    const left = free(seats);
    // Kto już się gdzieś zalogował, zostaje na swoim miejscu.
    const own = left.find((s) => s.session?.trainee_id === id);
    const next = own ?? left.find((s) => !s.session) ?? left[0];
    if (next) setSeats([...seats, { trainee_id: id, station_id: next.id }]);
  }
  function move(id: string, station: string) {
    const from = seats.find((s) => s.trainee_id === id)?.station_id ?? "";
    // Wybór zajętego miejsca zamienia te dwie osoby.
    setSeats(
      seats.map((s) =>
        s.trainee_id === id
          ? { ...s, station_id: station }
          : s.station_id === station
            ? { ...s, station_id: from }
            : s,
      ),
    );
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await post("/classes/group", { mode, seats });
      notify("Stanowiska czekają na wybrane osoby.");
      onClose();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }
  const name = (id: string) =>
    data.trainees.find((t) => t.id === id)?.name ?? "";
  return (
    <Dialog
      title="Posadź grupę"
      subtitle="Na ekranie stanowiska pojawi się nick osoby, która ma przy nim usiąść."
      onClose={onClose}
    >
      <form onSubmit={(e) => void submit(e)}>
        <fieldset className="pick-list">
          <legend>
            Kto czeka · {seats.length} z {stations.length} wolnych stanowisk
          </legend>
          {data.trainees.map((t) => {
            const on = seats.some((s) => s.trainee_id === t.id);
            return (
              <label key={t.id}>
                <input
                  type="checkbox"
                  checked={on}
                  disabled={!on && seats.length >= stations.length}
                  onChange={() => toggle(t.id)}
                />
                {t.name}
              </label>
            );
          })}
        </fieldset>
        {seats.length > 0 && (
          <div className="seat-list">
            {seats.map((s) => (
              <label key={s.trainee_id}>
                {name(s.trainee_id)}
                <select
                  value={s.station_id}
                  onChange={(e) => move(s.trainee_id, e.target.value)}
                >
                  {stations.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
        )}
        <label>
          Jak jadą
          <select
            value={mode}
            onChange={(e) => setMode(e.target.value as ClassItem["mode"])}
          >
            <option value="individual">Każdy osobno</option>
            <option value="multiplayer">Razem na jednym torze</option>
          </select>
        </label>
        {!stations.length && (
          <p className="muted">Nie ma teraz wolnego, włączonego stanowiska.</p>
        )}
        {error && (
          <div className="notice error" role="alert">
            {error}
          </div>
        )}
        <div className="dialog-actions">
          <button type="button" className="button secondary" onClick={onClose}>
            Anuluj
          </button>
          <button className="button" disabled={busy || !seats.length}>
            <DoorOpen size={15} />
            Posadź
          </button>
        </div>
      </form>
    </Dialog>
  );
}

/** Poczekalnia na stanowisku: nick przypisanej osoby, po kliknięciu samo hasło. */
export function WaitingRoom({
  seat,
  onDone,
  onInstructor,
}: {
  seat: { nickname: string; title: string; starts: number };
  onDone: () => Promise<void>;
  onInstructor: () => void;
}) {
  const [open, setOpen] = useState(false),
    [password, setPassword] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <section className="nl-photo waiting-room">
      <span className="nl-slash">
        {seat.title} · {time(seat.starts)}
      </span>
      <h2>{seat.nickname}</h2>
      {open ? (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError("");
            try {
              await post("/station/seat", { password });
              await onDone();
            } catch (err) {
              setError((err as Error).message);
              setBusy(false);
            }
          }}
        >
          <input
            type="password"
            required
            autoFocus
            autoComplete="off"
            aria-label="Hasło"
            placeholder="Hasło"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <button className="button" disabled={busy}>
            {busy ? "Logowanie…" : "Wejdź"}
          </button>
          {error && (
            <p role="alert" className="waiting-error">
              {error}
            </p>
          )}
        </form>
      ) : (
        <button className="button" onClick={() => setOpen(true)}>
          Zaloguj
        </button>
      )}
      <button type="button" className="waiting-other" onClick={onInstructor}>
        Jestem instruktorem
      </button>
    </section>
  );
}
