/** Ekran stanowiska (u agenta pod http://127.0.0.1:31399/stanowisko). Bez logowania: sterowanie w grze, nakładki i podgląd na żywo.
 *  Instruktor po zalogowaniu jeździ bez próśb o zgodę i ustawia całe stanowisko.
 *  Po zalogowaniu kursanta: jazda z planu i szybki przejazd, jego przejazdy, analiza i ustawienia kierownicy za zgodą instruktora. */
import { CarPhotos, CarThumb, carNamesWith } from "./cars";
import type { CarPreviews } from "./types";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowRight,
  CheckCircle2,
  Clapperboard,
  Flag,
  Gamepad2,
  Layers,
  ListChecks,
  LogOut,
  MapPin,
  MonitorPlay,
  Radio,
  X,
} from "lucide-react";
import { api, date, post } from "./api";
import { MapReplayDialog, Report } from "./attempts";
import { OpenClasses, WaitingRoom } from "./classes";
import { ControlsPage } from "./controlspage";
import { confirmDialog, DialogHost } from "./dialogs";
import { GameReplayDialog, ReplayBar } from "./gamereplay";
import type { ReplayTarget } from "./gamereplay";
import { Logo } from "./nav";
import { LapTimes } from "./laprules";
import { Plans } from "./people";
import {
  InstructorRide,
  MyTrainings,
  RideSummary,
  TraineeRide,
  useRide,
} from "./rides";
import { useReviewSync } from "./review";
import type { Attempt, Data, Exercise, Plan, Track, User } from "./types";
import { empty, Badge, Empty, modeName } from "./ui";

type StationData = {
  station: { id: string; name: string };
  /** Poczekalnia zajęć: na kogo czeka stanowisko. */
  seat: { nickname: string; title: string; starts: number } | null;
  /** Kursant albo instruktor zalogowany na tym stanowisku. */
  user: User | null;
  /** Podłączona kierownica, której zalogowana osoba jeszcze nie ustawiała. */
  new_wheel: string | null;
  /** Kto teraz jedzie. */
  driving: string | null;
  attempts: Attempt[];
  carNames: Record<string, string>;
  carPreviews?: CarPreviews;
};

type Tab = "drive" | "attempts" | "analysis" | "controls" | "overlay" | "live";

/** Zakładki, które pokazują dane konta. */
const PERSONAL: Tab[] = ["drive", "attempts", "analysis"];
const ACTIVITY_MS = 60_000;

function Login({
  text,
  onDone,
}: {
  text: string;
  onDone: () => Promise<void>;
}) {
  const [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <section className="panel station-login">
      <h2>Zaloguj się</h2>
      <p className="muted">{text}</p>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          try {
            await post("/station/login", { email, password });
            await onDone();
          } catch (err) {
            setError((err as Error).message);
            setBusy(false);
          }
        }}
      >
        <label>
          E-mail
          <input
            type="email"
            required
            autoComplete="off"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label>
          Hasło
          <input
            type="password"
            required
            autoComplete="off"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && (
          <div className="notice error" role="alert">
            {error}
          </div>
        )}
        <button className="button full" disabled={busy}>
          {busy ? "Logowanie…" : "Zaloguj się"}
          <ArrowRight size={16} />
        </button>
      </form>
      <p className="muted">
        To samo konto co w panelu. Po 30 minutach bez używania stanowisko
        wyloguje Cię samo.
      </p>
    </section>
  );
}

export default function StationApp() {
  const [info, setInfo] = useState<StationData | null>(null),
    [error, setError] = useState(""),
    [tab, setTab] = useState<Tab>("drive"),
    [selected, setSelected] = useState(""),
    [tracks, setTracks] = useState<Track[]>([]),
    [plans, setPlans] = useState<Plan[]>([]),
    [exercises, setExercises] = useState<Exercise[]>([]),
    [finished, setFinished] = useState(""),
    // Poczekalnia: instruktor loguje się e-mailem mimo rezerwacji miejsca.
    [byEmail, setByEmail] = useState(false),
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
  const user = info?.user ?? null;
  const [ride, reloadRide] = useRide(!!user);
  // Jazda się skończyła (w grze, na ekranie albo w panelu): pokazujemy podsumowanie, chyba że ktoś ustawia sterowanie.
  const riding = useRef("");
  useEffect(() => {
    if (!user) {
      riding.current = "";
      setFinished("");
      return;
    }
    if (!ride) return;
    if (ride.active) {
      riding.current = ride.active.id;
      setFinished("");
    } else if (riding.current) {
      setFinished(riding.current);
      riding.current = "";
      if (!dirty.current && !shared) setTab("drive");
      void load();
    }
  }, [ride, user?.id]);
  const loadAccount = useCallback(async () => {
    const [p, e] = await Promise.all([
      api<Plan[]>("/plans"),
      api<Exercise[]>("/exercises"),
    ]).catch(() => [null, null]);
    if (p) setPlans(p);
    if (e) setExercises(e);
  }, []);
  // Plan zmienia instruktor i każda zakończona jazda; obrysy torów (dziesiątki kB) tylko przy nowym torze.
  useEffect(() => {
    setPlans([]);
    if (!user) return;
    void loadAccount();
    const timer = setInterval(() => void loadAccount(), 6000);
    return () => clearInterval(timer);
  }, [user?.id, loadAccount]);
  const trackKeys = [
    ...new Set((info?.attempts ?? []).map((a) => a.scenario.track_key)),
  ]
    .sort()
    .join(",");
  useEffect(() => {
    if (user)
      api<Track[]>("/tracks")
        .then(setTracks)
        .catch(() => {});
  }, [trackKeys, user?.id]);
  // Używanie ekranu przedłuża zalogowanie; wystarczy jeden sygnał na minutę.
  const signaled = useRef(0);
  useEffect(() => {
    if (!user) return;
    const used = () => {
      if (Date.now() - signaled.current < ACTIVITY_MS) return;
      signaled.current = Date.now();
      void post("/station/activity").catch(() => {});
    };
    window.addEventListener("pointerdown", used);
    window.addEventListener("keydown", used);
    return () => {
      window.removeEventListener("pointerdown", used);
      window.removeEventListener("keydown", used);
    };
  }, [user?.id]);
  // Otwarta poczekalnia: stanowisko od razu pokazuje, kto ma przy nim usiąść.
  const awaited = !user && !!info?.seat;
  useEffect(() => setByEmail(false), [user?.id, info?.seat?.nickname]);
  useEffect(() => {
    if (awaited && !dirty.current && !shared) setTab("drive");
  }, [awaited]);
  async function logout() {
    if (
      dirty.current &&
      !(await confirmDialog({
        title: "Wylogować bez zapisywania?",
        text: "Zmian sterowania jeszcze nie zapisano.",
        confirm: "Wyloguj",
        danger: true,
      }))
    )
      return;
    dirty.current = false;
    await post("/station/logout").catch((e) =>
      notify((e as Error).message, true),
    );
    setSelected("");
    await load();
  }
  const teacher = user?.role === "instructor";
  const mine = (info?.attempts ?? []).filter((a) => a.trainee_id === user?.id);
  const ended = mine.find((a) => a.id === finished);
  const data: Data = useMemo(
    () => ({
      ...empty,
      attempts: info?.attempts ?? [],
      exercises,
      plans,
      carNames: carNamesWith(info?.carNames ?? {}, info?.carPreviews ?? {}),
      carPreviews: info?.carPreviews ?? {},
      tracks,
    }),
    [info, tracks, exercises, plans],
  );
  const tabs: [Tab, string, typeof Activity][] = [
    ["drive", "Jazda", Flag],
    ["attempts", "Moje przejazdy", ListChecks],
    ["analysis", "Analiza", Activity],
    ["controls", "Sterowanie", Gamepad2],
    ["overlay", "Nakładki", Layers],
    ["live", "Na żywo", MonitorPlay],
  ];
  const login =
    info?.seat && !byEmail ? (
      <WaitingRoom
        key={info.seat.nickname}
        seat={info.seat}
        onDone={load}
        onInstructor={() => setByEmail(true)}
      />
    ) : (
      <Login
        text={
          tab === "controls"
            ? "Ustawienia kierownicy należą do Twojego konta. Po zalogowaniu poprosisz instruktora o ich odblokowanie."
            : "Po zalogowaniu uruchomisz sesję z planu albo szybki przejazd i obejrzysz swoje jazdy."
        }
        onDone={load}
      />
    );
  return (
    <CarPhotos names={data.carNames} previews={data.carPreviews}>
      <div className="station-app">
        <header className="station-top">
          <Logo />
          <div>
            <strong>{info?.station.name ?? "Stanowisko RaceCoach"}</strong>
            <small>
              {info?.driving ? `Jedzie: ${info.driving}` : "Ekran stanowiska"}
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
          {user ? (
            <span className="station-user">
              {user.nickname || user.name}
              <button type="button" onClick={() => void logout()}>
                <LogOut size={15} />
                Wyloguj
              </button>
            </span>
          ) : (
            info && (
              <button
                type="button"
                className="button small"
                onClick={() => void open("drive")}
              >
                Zaloguj się
              </button>
            )
          )}
          {user?.role === "trainee" ? (
            <span className={`station-link ${error ? "off" : ""}`}>
              <Radio size={14} />
              {error ? "Brak centrali" : "Połączono"}
            </span>
          ) : (
            <a
              href="/ustawienia"
              className={`station-link ${error ? "off" : ""}`}
              title="Zmień centralę albo odłącz to stanowisko"
            >
              <Radio size={14} />
              {error ? "Brak centrali" : "Połączono"} · zmień
            </a>
          )}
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
          {info && !user && PERSONAL.includes(tab) && !shared && login}
          {tab === "drive" && user && (
            <>
              {ended && (
                <RideSummary
                  attempt={ended}
                  onAnalyse={() => {
                    setSelected(ended.id);
                    void open("analysis");
                  }}
                  onAgain={
                    ended.plan_item_id && info
                      ? () =>
                          post("/ride/plan", {
                            plan_item_id: ended.plan_item_id,
                            station_id: info.station.id,
                          })
                            .then(() => reloadRide())
                            .then(() => notify("Gra uruchomi się sama."))
                            .catch((e: Error) => notify(e.message, true))
                      : undefined
                  }
                  onClose={() => setFinished("")}
                />
              )}
              {info?.new_wheel && (
                <div className="notice new-wheel">
                  <span>
                    <strong>Nowa kierownica – ustaw przyciski.</strong>{" "}
                    {info.new_wheel}: działa konfiguracja stanowiska, więc
                    możesz jechać od razu.
                  </span>
                  <button
                    className="button small"
                    onClick={() => void open("controls")}
                  >
                    Ustaw
                  </button>
                </div>
              )}
              {teacher && info && (
                <InstructorRide
                  data={data}
                  ride={ride}
                  stationId={info.station.id}
                  reload={reloadRide}
                  notify={notify}
                />
              )}
              {!teacher && (
                <>
                  <TraineeRide
                    data={data}
                    ride={ride}
                    reload={reloadRide}
                    notify={notify}
                    onPage={(p) =>
                      p === "plans"
                        ? document
                            .querySelector(".plans-layout")
                            ?.scrollIntoView({ behavior: "smooth" })
                        : void open(p as Tab)
                    }
                  />
                  {user && (
                    <MyTrainings
                      data={data}
                      ride={ride}
                      traineeId={user.id}
                      reload={async () => {
                        await Promise.all([reloadRide(), loadAccount()]);
                      }}
                      notify={notify}
                    />
                  )}
                  <OpenClasses notify={notify} />
                  <Plans
                    data={data}
                    privileged={false}
                    onModal={() => {}}
                    refresh={loadAccount}
                    notify={notify}
                    ride={ride}
                    reloadRide={reloadRide}
                  />
                </>
              )}
            </>
          )}
          {tab === "controls" && info && (
            <ControlsPage
              data={data}
              privileged={false}
              selfId=""
              notify={notify}
              onDirty={onDirty}
              screen={{
                user,
                login,
                newWheel: !!info.new_wheel,
                changed: load,
              }}
            />
          )}
          {tab === "attempts" && user && <ReplayBar />}
          {tab === "attempts" && user && (
            <section className="panel">
              <div className="panel-heading">
                <h2>Twoje przejazdy</h2>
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
                              <div className="with-car">
                                <CarThumb car={a.scenario.car} />
                                <div>
                                  <strong>{a.exercise_title}</strong>
                                  <span className="cell-sub">
                                    {a.scenario.track.name} · {modeName(a.mode)}
                                  </span>
                                </div>
                              </div>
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
                                  [
                                    "completed",
                                    "interrupted",
                                    "failed",
                                  ].includes(a.status) && (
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
                  Po pierwszej jeździe zobaczysz tu swoje okrążenia i analizę.
                </Empty>
              )}
            </section>
          )}
          {tab === "analysis" && info && (user || shared) && (
            <Report
              data={data}
              selectedId={selected}
              setSelectedId={setSelected}
              privileged={false}
              onModal={() => {}}
              onReference={async () => {}}
              pending={false}
              notify={notify}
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
    </CarPhotos>
  );
}
