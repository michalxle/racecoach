/** Okno formularzy (kursant, plan, import, profil DD, pogoda, wiadomość, ocena). */
import { useState } from "react";
import type { FormEvent } from "react";
import { Check } from "lucide-react";
import { ExerciseForm } from "./content";
import { Tip } from "./dialogs";
import { TargetEditor } from "./goals";
import type { Data, Target } from "./types";
import { canRain, Dialog, NO_RAIN, SKY_ONLY, skyOnly } from "./ui";
import type { Modal } from "./ui";
import { SessionForm } from "./sessions";

const submitNames: Partial<Record<Modal["kind"], string>> = {
  message: "Wyślij",
  weather: "Zmień warunki",
  pair: "Dodaj stanowisko",
  trainee: "Dodaj kursanta",
  import: "Importuj tor",
  review: "Zapisz ocenę",
};

export function FormModal({
  modal,
  data,
  onClose,
  onSubmit,
}: {
  modal: Modal;
  data: Data;
  onClose: () => void;
  onSubmit: (kind: string, body: unknown, id?: string) => Promise<unknown>;
}) {
  const station = data.stations.find((s) => s.id === modal.id),
    review = data.attempts.find((a) => a.id === modal.id),
    // Formularz pogody zaczyna od tego, co teraz jest w grze, a bez odczytu od warunków zleconych (A08).
    run = data.runs.find((r) => r.id === modal.id),
    weatherNow = run?.weather?.current,
    pct = (value: number | undefined) => String(Math.round((value ?? 0) * 100));
  const dry = (run?.participants ?? [])
    .map((p) => data.stations.find((s) => s.id === p.station_id))
    .find((s) => s && !canRain(s));
  const sky = (run?.participants ?? [])
    .map((p) => data.stations.find((s) => s.id === p.station_id))
    .find((s) => s && skyOnly(s));
  const plan = data.plans.find((p) => p.id === modal.edit),
    item = data.plans.flatMap((p) => p.items).find((i) => i.id === modal.edit);
  const [values, setValues] = useState<Record<string, string>>({
    name: "",
    email: "",
    password: "",
    title: item?.title ?? plan?.title ?? "",
    trainee_id:
      modal.kind === "plan"
        ? modal.id || data.trainees[0]?.id || ""
        : data.trainees[0]?.id || "",
    exercise_id:
      item?.exercise_id || data.exercises.find((e) => !e.archived)?.id || "",
    mode: item?.mode ?? "either",
    track_id: data.tracks[0]?.id || "",
    car: "abarth500",
    duration: "15",
    weather: "3_clear",
    air_temp: "22",
    road_temp: "29",
    grip: "100",
    rain: pct(weatherNow?.rain),
    wetness: pct(weatherNow?.wetness),
    water: pct(weatherNow?.water),
    transition: "30",
    text: "",
    time: "13:00",
    profile: "off",
    degrees: String(station?.state.hardware?.degrees ?? 900),
    strength: String(station?.state.hardware?.strength ?? 15),
    goal: item?.goal ?? "",
    criteria:
      item?.criteria ?? "Ocena instruktora i trzy powtarzalne okrążenia.",
    scheduled: item?.scheduled ?? "",
    note: (review?.result?.decision && review.note) || "",
    decision: review?.result?.decision || "none",
    json: "",
  });
  const [targets, setTargets] = useState<Target[]>(
    () => item?.targets.map(({ text: _text, ...t }) => t as Target) ?? [],
  );
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  function set(key: string, value: string) {
    setValues((v) => ({ ...v, [key]: value }));
  }
  const titles = {
    trainee: "Nowy kursant",
    plan: plan ? "Zmień nazwę planu" : "Indywidualny plan szkolenia",
    item: item ? "Edytuj sesję planu" : "Sesja w planie kursanta",
    exercise: modal.id ? "Edytuj scenariusz" : "Nowy scenariusz treningowy",
    run: "Nowa sesja",
    quick: "Nowa sesja",
    profile: `Profil DD · ${station?.name}`,
    pair: "Dodaj stanowisko",
    import: "Importuj pakiet toru",
    review: "Ocena przejazdu",
    weather: "Zmień warunki podczas jazdy",
    message: `Wiadomość do kierowcy · ${station?.name ?? ""}`,
  };
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      let body: unknown = {};
      if (modal.kind === "trainee")
        body = {
          name: values.name,
          email: values.email,
          password: values.password,
          notes: "",
        };
      if (modal.kind === "plan")
        body = plan
          ? { title: values.title }
          : { trainee_id: values.trainee_id, title: values.title };
      if (modal.kind === "item")
        body = {
          exercise_id: values.exercise_id,
          title: values.title,
          goal: values.goal,
          criteria: values.criteria,
          targets,
          mode: values.mode,
          scheduled: values.scheduled || null,
        };
      if (modal.kind === "exercise")
        body = {
          title: values.title,
          track_id: values.track_id,
          car: values.car,
          mode: values.mode,
          duration: Number(values.duration),
          hardware_profile:
            values.profile === "on"
              ? {
                  degrees: Number(values.degrees),
                  strength: Number(values.strength),
                }
              : null,
          conditions: {
            weather: values.weather,
            air_temp: Number(values.air_temp),
            road_temp: Number(values.road_temp),
            grip: Number(values.grip) / 100,
            rain: Number(values.rain) / 100,
            time: values.time,
          },
        };
      if (modal.kind === "profile")
        body = {
          degrees: Number(values.degrees),
          strength: Number(values.strength),
        };
      if (modal.kind === "pair") body = { name: values.name };
      if (modal.kind === "weather")
        body = {
          rain: Number(values.rain) / 100,
          wetness: Number(values.wetness) / 100,
          water: Number(values.water) / 100,
          transition: Number(values.transition),
        };
      if (modal.kind === "review")
        body = { note: values.note, decision: values.decision };
      if (modal.kind === "message") body = { text: values.text };
      if (modal.kind === "import") body = JSON.parse(values.json);
      await onSubmit(
        modal.edit ? `${modal.kind}-edit` : modal.kind,
        body,
        modal.edit ?? modal.id,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const field = (
    key: string,
    label: string,
    type = "text",
    min?: number,
    max?: number,
    tip?: string,
    disabled = false,
  ) => (
    <label>
      <span>
        {label} {tip && <Tip>{tip}</Tip>}
      </span>
      <input
        type={type}
        value={values[key]}
        required={key !== "scheduled"}
        disabled={disabled}
        min={min}
        max={max}
        minLength={key === "password" ? 10 : undefined}
        onChange={(e) => set(key, e.target.value)}
      />
    </label>
  );
  const modes = (
    <label>
      Tryb
      <select value={values.mode} onChange={(e) => set("mode", e.target.value)}>
        <option value="either">Indywidualny i grupowy</option>
        <option value="individual">Indywidualny</option>
        <option value="multiplayer">Grupowy</option>
      </select>
    </label>
  );
  return (
    <Dialog
      title={titles[modal.kind]}
      subtitle={
        modal.kind === "run" || modal.kind === "quick"
          ? "Wybierz, co jedziemy, i kto siada na którym stanowisku."
          : modal.kind === "exercise" && modal.id
            ? "Po pierwszym przejeździe zmiana toru, auta lub warunków tworzy nową rewizję."
            : undefined
      }
      onClose={onClose}
    >
      {modal.kind === "run" || modal.kind === "quick" ? (
        <SessionForm
          data={data}
          initial={modal.kind}
          station={modal.id}
          onSubmit={(kind, body) => onSubmit(kind, body)}
          onClose={onClose}
        />
      ) : modal.kind === "exercise" ? (
        <ExerciseForm
          data={data}
          initial={data.exercises.find((e) => e.id === modal.id)}
          onSubmit={(body) =>
            onSubmit(
              "exercise",
              modal.id
                ? {
                    ...body,
                    expected_revision: data.exercises.find(
                      (e) => e.id === modal.id,
                    )?.revision,
                  }
                : body,
              modal.id,
            )
          }
          onClose={onClose}
        />
      ) : (
        <form onSubmit={save}>
          {modal.kind === "trainee" && (
            <>
              {field("name", "Imię i nazwisko")}
              {field("email", "E-mail", "email")}
              {field(
                "password",
                "Hasło początkowe (min. 10 znaków)",
                "password",
              )}
            </>
          )}
          {modal.kind === "plan" && (
            <>
              {!plan && (
                <label>
                  Kursant
                  <select
                    required
                    value={values.trainee_id}
                    onChange={(e) => set("trainee_id", e.target.value)}
                  >
                    {data.trainees.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {field("title", "Nazwa planu")}
            </>
          )}
          {modal.kind === "item" && (
            <>
              <label>
                Scenariusz
                <select
                  required
                  value={values.exercise_id}
                  onChange={(e) => set("exercise_id", e.target.value)}
                >
                  {data.exercises
                    .filter((e) => !e.archived || e.id === item?.exercise_id)
                    .map((e) => (
                      <option key={e.id} value={e.id}>
                        {e.title}
                        {e.archived ? " · archiwum" : ""}
                      </option>
                    ))}
                </select>
              </label>
              {item && values.exercise_id !== item.exercise_id && (
                <div className="notice">
                  Po zmianie scenariusza pozycja zaczyna się od nowa –
                  wcześniejsze próby jej nie zaliczają.
                </div>
              )}
              {field("title", "Nazwa sesji")}
              <label>
                Cel sesji
                <textarea
                  required
                  minLength={3}
                  value={values.goal}
                  onChange={(e) => set("goal", e.target.value)}
                  rows={3}
                />
              </label>
              <label>
                Kryteria zaliczenia (opis dla kursanta)
                <textarea
                  value={values.criteria}
                  onChange={(e) => set("criteria", e.target.value)}
                  rows={2}
                />
              </label>
              <TargetEditor value={targets} onChange={setTargets} />
              <div className="form-grid">
                {modes}
                {field("scheduled", "Planowany termin (opcjonalny)", "date")}
              </div>
            </>
          )}
          {modal.kind === "message" && (
            <>
              <div className="notice">
                Tekst pojawi się w nakładce „Instruktor” i na ekranie
                stanowiska. Krótko – kierowca czyta go w trakcie jazdy.
              </div>
              <label>
                Wiadomość
                <input
                  required
                  maxLength={300}
                  autoFocus
                  value={values.text}
                  placeholder="np. Hamuj 20 m później w zakręcie 1"
                  onChange={(e) => set("text", e.target.value)}
                />
              </label>
              <div className="quick-messages">
                {[
                  "Zjedź do boksu",
                  "Ostatnie okrążenie",
                  "Świetnie, utrzymaj tempo",
                  "Płynniej na wyjściu z zakrętów",
                ].map((t) => (
                  <button
                    type="button"
                    key={t}
                    className="chip"
                    onClick={() => set("text", t)}
                  >
                    {t}
                  </button>
                ))}
              </div>
            </>
          )}
          {modal.kind === "weather" && (
            <>
              <div className="notice">
                Warunki zmienią się płynnie. Przy sesji zobaczysz, czy gra na
                każdym stanowisku potwierdziła zmianę.
              </div>
              {dry && (
                <div className="notice warning">
                  {dry.name}: {NO_RAIN}. Możesz przywrócić suchy tor, ale nie
                  włączysz deszczu.
                </div>
              )}
              {!dry && sky && (
                <div className="notice warning">
                  {sky.name}: {SKY_ONLY}.
                </div>
              )}
              <div className="weather-presets">
                {(
                  [
                    ["Sucho", 0, 0, 0],
                    ["Mżawka", 10, 40, 5],
                    ["Deszcz", 40, 100, 40],
                    ["Ulewa", 80, 100, 70],
                    ["Mokro bez opadów", 0, 70, 10],
                  ] as const
                ).map(([name, r, w, wa]) => (
                  <button
                    type="button"
                    key={name}
                    className="button secondary small"
                    disabled={!!dry && (r > 0 || w > 0 || wa > 0)}
                    onClick={() =>
                      setValues((v) => ({
                        ...v,
                        rain: String(r),
                        wetness: String(w),
                        water: String(wa),
                      }))
                    }
                  >
                    {name}
                  </button>
                ))}
              </div>
              <div className="form-grid">
                {field(
                  "rain",
                  "Deszcz (%)",
                  "number",
                  0,
                  100,
                  "Siła opadów. Około 50% to już mocna ulewa.",
                  !!dry,
                )}
                {field(
                  "wetness",
                  "Mokry asfalt (%)",
                  "number",
                  0,
                  100,
                  "Jak wilgotna jest nawierzchnia. Im więcej, tym mniej przyczepności.",
                  !!dry,
                )}
                {field(
                  "water",
                  "Kałuże (%)",
                  "number",
                  0,
                  100,
                  "Stojąca woda na torze. Auto może stracić kontakt z asfaltem.",
                  !!dry,
                )}
                {field(
                  "transition",
                  "Zmiana w ciągu (s)",
                  "number",
                  0,
                  600,
                  "Tyle sekund warunki przechodzą płynnie do nowych wartości.",
                )}
              </div>
            </>
          )}
          {modal.kind === "profile" && (
            <>
              <div className="notice">
                Ustawienie działa do wyłączenia bazy. Siła nigdy nie przekroczy
                limitu mocy tego stanowiska.
              </div>
              <div className="form-grid">
                {field("degrees", "Zakres obrotu (°)", "number", 180, 1440)}
                {field("strength", "Siła (%)", "number", 0, 100)}
              </div>
              <p className="muted">
                Zmiana jest możliwa tylko poza jazdą. Kalibrację silnika robi
                się przy stanowisku.
              </p>
            </>
          )}
          {modal.kind === "pair" && (
            <>
              {field("name", "Nazwa stanowiska")}
              <p className="muted">
                W następnym oknie zobaczysz token, który wpiszesz raz na
                komputerze z grą. Później znajdziesz go w Stanowiska →
                Zarządzaj.
              </p>
            </>
          )}
          {modal.kind === "review" && (
            <>
              <label>
                Notatka instruktora
                <textarea
                  rows={5}
                  value={values.note}
                  onChange={(e) => set("note", e.target.value)}
                />
              </label>
              <label>
                Decyzja
                <select
                  value={values.decision}
                  onChange={(e) => set("decision", e.target.value)}
                >
                  <option value="none">
                    Zapisz notatkę bez zmiany zaliczenia
                  </option>
                  <option value="passed">Zalicz sesję w planie</option>
                  <option value="repeat">Skieruj sesję do powtórzenia</option>
                </select>
              </label>
            </>
          )}
          {modal.kind === "import" && (
            <>
              <p>
                Potrzebne tylko dla torów spoza listy stanowiska. Mapy torów
                zainstalowanych w grze pobierają się same.
              </p>
              <label>
                Plik pakietu JSON
                <input
                  type="file"
                  accept=".json,application/json"
                  onChange={async (e) => {
                    const f = e.target.files?.[0];
                    if (f) set("json", await f.text());
                  }}
                />
              </label>
              <label>
                Geometria i sekcje
                <textarea
                  required
                  className="code-input"
                  rows={12}
                  placeholder={
                    '{"id":"magione-v1","game_id":"magione","name":"Magione", ...}'
                  }
                  value={values.json}
                  onChange={(e) => set("json", e.target.value)}
                />
              </label>
              <p className="muted">
                Eksport: <code>python -m racecoach_agent.track_export</code>.
                Każda wersja pakietu ma własny identyfikator; archiwalne sekcje
                pozostają niezmienne.
              </p>
            </>
          )}
          {error && (
            <div className="notice error" role="alert">
              {error}
            </div>
          )}
          <div className="dialog-actions">
            <button
              type="button"
              className="button secondary"
              onClick={onClose}
            >
              Anuluj
            </button>
            <button className="button" disabled={busy}>
              {busy
                ? "Zapisywanie…"
                : modal.kind === "profile"
                  ? "Ustaw na stanowisku"
                  : (submitNames[modal.kind] ?? "Zapisz")}
              <Check size={15} />
            </button>
          </div>
        </form>
      )}
    </Dialog>
  );
}
