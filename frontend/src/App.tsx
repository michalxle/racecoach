import { useCallback, useEffect, useRef, useState } from "react";
import { MyAccount, OtherAccounts } from "./accounts";
import { RideRequests, TraineeRide, useRide } from "./rides";
import {
  Activity,
  CheckCircle2,
  ChevronRight,
  LogOut,
  Radio,
  Sparkles,
  UserCog,
  X,
} from "lucide-react";
import { ApiError, api, post } from "./api";
import { Rankings } from "./coaching";
import { ControlsPage } from "./controlspage";
import { confirmDialog, DialogHost } from "./dialogs";
import type { Content } from "./content";
import type {
  Attempt,
  Command,
  Data,
  Exercise,
  Plan,
  Run,
  Station,
  Track,
  User,
} from "./types";
import { empty, navigation, Initials, Dialog, LookContext } from "./ui";
import { DayPlan, ReviewPage, TopNav, trialPages, useNewLook } from "./newlook";
import type { Page, Modal, OpenItem, Migration } from "./ui";
import { Login, Overview, Integrations } from "./home";
import { Stations } from "./sessions";
import { Trainees, Plans } from "./people";
import { Exercises, MigrationDialog } from "./scenarios";
import { Attempts, Report } from "./attempts";
import { InstructorReport } from "./sharedreview";
import { FormModal } from "./forms";

export default function App() {
  const [session, setSession] = useState<User | null | undefined>(undefined),
    [meta, setMeta] = useState<{
      demo: boolean;
      weather_bridge?: boolean;
      demo_login?: { email: string; password: string } | null;
    }>({ demo: false });
  const [page, showPage] = useState<Page>("overview"),
    [account, setAccount] = useState(false),
    [data, setData] = useState<Data>(empty),
    [modal, setModal] = useState<Modal | null>(null);
  const [toast, setToast] = useState<{ text: string; error?: boolean } | null>(
      null,
    ),
    [connected, setConnected] = useState(true),
    [attemptId, setAttemptId] = useState(""),
    [secret, setSecret] = useState<{ name: string; token: string } | null>(
      null,
    );
  const [newLook, setNewLook] = useNewLook();
  const [pending, setPending] = useState(false),
    [migration, setMigration] = useState<Migration | null>(null);
  // Niezapisane zmiany (zakładka Sterowanie) nie mogą zniknąć po przypadkowym kliknięciu w menu.
  const unsaved = useRef(false);
  const onDirty = useCallback((dirty: boolean) => {
    unsaved.current = dirty;
  }, []);
  const setPage = async (next: Page) => {
    if (
      unsaved.current &&
      next !== page &&
      !(await confirmDialog({
        title: "Porzucić zmiany sterowania?",
        text: "Zmian w zakładce Sterowanie i sprzęt jeszcze nie zapisano.",
        confirm: "Porzuć zmiany",
        cancel: "Wróć do sterowania",
        danger: true,
      }))
    )
      return;
    unsaved.current = false;
    showPage(next);
    window.scrollTo(0, 0);
  };
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (unsaved.current) e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);
  const [ride, reloadRide] = useRide(session?.role === "trainee");
  // Zmiana konta (np. instruktor → kursant): start od przeglądu, bez wyborów poprzedniej osoby (A12).
  useEffect(() => {
    unsaved.current = false;
    showPage("overview");
    setAccount(false);
    setAttemptId("");
    setModal(null);
    setMigration(null);
  }, [session?.id]);
  const carNames = useRef<Record<string, string>>({}),
    namesAt = useRef(0);
  const refresh = useCallback(async () => {
    if (!session) return;
    try {
      const privileged = session.role !== "trainee";
      const [
        trainees,
        plans,
        stations,
        exercises,
        tracks,
        attempts,
        runs,
        commands,
      ] = await Promise.all([
        api<Data["trainees"]>("/trainees"),
        api<Plan[]>("/plans"),
        privileged ? api<Station[]>("/stations") : Promise.resolve([]),
        api<Exercise[]>("/exercises"),
        api<Track[]>("/tracks"),
        api<Attempt[]>("/attempts"),
        privileged ? api<Run[]>("/runs") : Promise.resolve([]),
        privileged ? api<Command[]>("/commands") : Promise.resolve([]),
      ]);
      // Nazwy aut zna centrala dopiero po połączeniu stanowiska, więc brakujące dociągamy później.
      if (
        Date.now() - namesAt.current > 20000 &&
        (!Object.keys(carNames.current).length ||
          exercises.some((e) => !carNames.current[e.car]))
      ) {
        namesAt.current = Date.now();
        carNames.current = await api<Content>("/content")
          .then((c) => Object.fromEntries(c.cars.map((x) => [x.id, x.name])))
          .catch(() => carNames.current);
      }
      setData({
        trainees,
        plans,
        stations,
        exercises,
        tracks,
        attempts,
        runs,
        commands,
        carNames: carNames.current,
      });
      setConnected(true);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setSession(null);
        setData(empty);
      }
      setConnected(false);
    }
  }, [session]);
  useEffect(() => {
    api<typeof meta>("/meta")
      .then(setMeta)
      .catch(() => {});
    api<User>("/auth/me")
      .then(setSession)
      .catch(() => setSession(null));
  }, []);
  useEffect(() => {
    if (!session) return;
    // Następne odświeżenie dopiero 1,5 s po zakończeniu poprzedniego: przy wolnej sieci zapytania się nie piętrzą.
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const loop = async () => {
      await refresh();
      if (active) timer = setTimeout(loop, 1500);
    };
    void loop();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [refresh, session]);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 8000);
    return () => clearTimeout(timer);
  }, [toast]);
  const notify = useCallback(
    (text: string, error?: boolean) => setToast({ text, error }),
    [],
  );
  function openAnalysis(id: string) {
    setAttemptId(id);
    void setPage("analysis");
  }
  async function action(
    path: string,
    body: unknown = {},
    message = "Operacja została zlecona",
    method: "POST" | "DELETE" | "PATCH" = "POST",
  ) {
    setPending(true);
    try {
      if (method === "DELETE") await api(path, { method });
      else if (method === "PATCH")
        await api(path, { method, body: JSON.stringify(body) });
      else await post(path, body);
      setToast({ text: message });
      await refresh();
    } catch (e) {
      setToast({ text: (e as Error).message, error: true });
    } finally {
      setPending(false);
    }
  }
  async function submit(kind: string, body: unknown, id?: string) {
    let result: unknown;
    const endpoints: Record<string, string> = {
      trainee: "/trainees",
      plan: "/plans",
      item: `/plans/${id}/items`,
      exercise: "/exercises",
      run: "/runs",
      profile: `/stations/${id}/profile`,
      pair: "/stations",
      import: "/tracks",
      review: `/attempts/${id}/review`,
      weather: `/runs/${id}/weather`,
      message: `/stations/${id}/message`,
    };
    if (kind === "plan-edit" || kind === "item-edit") {
      await api(kind === "plan-edit" ? `/plans/${id}` : `/plan-items/${id}`, {
        method: kind === "plan-edit" ? "PATCH" : "PUT",
        body: JSON.stringify(body),
      });
      await refresh();
      setModal(null);
      setToast({ text: "Zmiany zostały zapisane." });
      return;
    }
    if (kind === "exercise" && id) {
      const edited = await api<{
        id: string;
        new_revision: boolean;
        previous_id?: string;
        open_items: OpenItem[];
      }>(`/exercises/${id}`, {
        method: "PUT",
        body: JSON.stringify(body),
      });
      await refresh();
      setModal(null);
      setToast({
        text: edited.new_revision
          ? "Zapisano nową rewizję. Poprzednia wersja z historią przejazdów jest w archiwum."
          : "Scenariusz zaktualizowany.",
      });
      // Pozycje planów przechodzą na nową wersję tylko po świadomym wyborze instruktora (audyt A01).
      if (edited.new_revision && edited.open_items.length)
        setMigration({
          from: edited.previous_id ?? id,
          to: edited.id,
          items: edited.open_items,
        });
      return;
    }
    result = await post(
      kind === "quick" ? "/runs/quick" : endpoints[kind],
      body,
    );
    if (kind === "pair") setSecret(result as { name: string; token: string });
    const warning = (result as { warning?: string | null })?.warning;
    if (kind === "run" || kind === "quick") void setPage("stations");
    await refresh();
    setModal(null);
    setToast({
      error: !!warning,
      text: warning
        ? warning
        : kind === "run" || kind === "quick"
          ? (body as { auto_start?: boolean }).auto_start
            ? "Przygotowanie zlecone – gra uruchomi się sama, gdy stanowiska będą gotowe."
            : "Przygotowanie zlecone. Gdy stanowiska będą gotowe, kliknij „Start jazdy”."
          : kind === "profile"
            ? "Profil wysłany. Wynik odczytu zwrotnego zobaczysz w dzienniku."
            : kind === "message"
              ? "Wiadomość wysłana – pojawi się w nakładce kierowcy."
              : kind === "weather"
                ? "Zmiana zlecona. Przy sesji zobaczysz, które stanowiska potwierdziły nowe warunki w grze."
                : "Zmiany zostały zapisane.",
    });
  }
  if (session === undefined)
    return (
      <div className="boot">
        <div className="brand-mark">
          R<span>C</span>
        </div>
        <p>Łączenie z centrum szkolenia…</p>
      </div>
    );
  if (!session) return <Login demo={meta.demo} onLogin={setSession} />;
  const privileged = session.role !== "trainee";
  const allowed = privileged
    ? navigation
    : navigation.filter((n) =>
        [
          "overview",
          "plans",
          "attempts",
          "analysis",
          "rankings",
          "controls",
        ].includes(n.id),
      );
  const current = allowed.some((n) => n.id === page) ? page : "overview";
  // Próba nowego wyglądu: pasek dla całego panelu instruktora, a sam styl na wybranych ekranach.
  const look = privileged && newLook;
  const reviewed =
    look && modal?.kind === "review"
      ? data.attempts.find((a) => a.id === modal.id)
      : undefined;
  const trial = look && (!!reviewed || trialPages.includes(current));
  const logout = async () => {
    await post("/auth/logout");
    setSession(null);
    setData(empty);
  };
  const AnalysisPage = privileged ? InstructorReport : Report;
  return (
    <LookContext.Provider value={trial}>
      <div
        className={`app-shell ${look ? "look-new" : ""} ${trial ? "look-trial" : ""}`}
      >
        {look && (
          <TopNav
            page={reviewed ? "attempts" : current}
            onPage={(p) => {
              if (reviewed) setModal(null);
              void setPage(p);
            }}
            user={session}
            connected={connected}
            onAccount={() => setAccount(true)}
            onLogout={() => void logout()}
            onOldLook={() => {
              setModal(null);
              setNewLook(false);
            }}
          />
        )}
        {!look && (
          <aside className="sidebar">
            <a
              className="brand"
              href="#"
              onClick={(e) => {
                e.preventDefault();
                void setPage("overview");
              }}
            >
              <div className="brand-mark">
                R<span>C</span>
              </div>
              <div>
                RaceCoach<small>DRIVER DEVELOPMENT</small>
              </div>
            </a>
            <div className="sidebar-label">CENTRUM SZKOLENIA</div>
            <nav aria-label="Nawigacja główna">
              {allowed.map((n) => (
                <button
                  key={n.id}
                  className={current === n.id ? "nav-item active" : "nav-item"}
                  onClick={() => void setPage(n.id)}
                >
                  <n.icon size={18} />
                  {n.name}
                  {n.id === "stations" && <span>{data.stations.length}</span>}
                </button>
              ))}
            </nav>
            <div className="sidebar-bottom">
              {privileged && (
                <button
                  className="nav-item"
                  title="Próba nowego stylu. Wrócisz do obecnego z menu przy nazwisku."
                  onClick={() => setNewLook(true)}
                >
                  <Sparkles size={18} />
                  Wypróbuj nowy wygląd
                </button>
              )}
              <div className="workspace">
                <span
                  className={`connection-dot ${connected ? "" : "offline"}`}
                />
                <div>
                  {connected ? "Centrala dostępna" : "Brak połączenia"}
                  <small>
                    {meta.demo
                      ? "Środowisko demonstracyjne"
                      : "Sieć lokalna · RaceCoach"}
                  </small>
                </div>
              </div>
              <div className="user-block">
                <Initials name={session.name} />
                <div>
                  <strong>{session.nickname || session.name}</strong>
                  <small>
                    {privileged ? "Panel instruktora" : "Panel kursanta"}
                  </small>
                </div>
                <button
                  className="icon-button"
                  aria-label="Moje konto"
                  title="Moje konto: nick i hasło"
                  onClick={() => setAccount(true)}
                >
                  <UserCog size={17} />
                </button>
                <button
                  className="icon-button"
                  aria-label="Wyloguj"
                  onClick={async () => {
                    await post("/auth/logout");
                    setSession(null);
                    setData(empty);
                  }}
                >
                  <LogOut size={17} />
                </button>
              </div>
            </div>
          </aside>
        )}
        <div className="main-shell">
          {!look && (
            <header className="topbar">
              <div className="breadcrumb">
                Centrum szkolenia <ChevronRight size={14} />
                <strong>
                  {navigation.find((n) => n.id === current)?.name}
                </strong>
              </div>
              <div className="topbar-right">
                <span className="today">
                  {new Intl.DateTimeFormat("pl-PL", {
                    timeZone: "Europe/Warsaw",
                    day: "numeric",
                    month: "long",
                    year: "numeric",
                  }).format(new Date())}
                </span>
                <span className="live-label">
                  <Radio size={14} />
                  {connected ? "Połączenie aktywne" : "Rozłączono"}
                </span>
                {privileged && (
                  <button
                    className="icon-button mobile-logout"
                    aria-label="Wypróbuj nowy wygląd"
                    onClick={() => setNewLook(true)}
                  >
                    <Sparkles size={17} />
                  </button>
                )}
                <button
                  className="icon-button mobile-logout"
                  aria-label="Moje konto"
                  onClick={() => setAccount(true)}
                >
                  <UserCog size={17} />
                </button>
                <button
                  className="icon-button mobile-logout"
                  aria-label="Wyloguj"
                  onClick={async () => {
                    await post("/auth/logout");
                    setSession(null);
                    setData(empty);
                  }}
                >
                  <LogOut size={17} />
                </button>
              </div>
            </header>
          )}
          <main>
            {meta.demo && (
              <div className="demo-banner">
                <span>
                  <span className="demo-tag">DEMO</span>Stanowiska, tor i
                  telemetria są symulowane. Sesje demonstracyjne przebiegają w
                  przyspieszonym czasie.
                </span>
              </div>
            )}
            {!connected && (
              <div className="notice error">
                Brak odpowiedzi centrali. Wyświetlane informacje mogą być
                nieaktualne; sprawdź połączenie przed zlecaniem operacji.
              </div>
            )}
            {privileged ? (
              <RideRequests
                carNames={data.carNames}
                refresh={refresh}
                notify={notify}
              />
            ) : (
              current === "overview" && (
                <TraineeRide
                  data={data}
                  ride={ride}
                  reload={reloadRide}
                  notify={notify}
                  onPage={(p) => void setPage(p)}
                />
              )
            )}
            {reviewed && (
              <ReviewPage
                key={reviewed.id}
                attempt={reviewed}
                data={data}
                onBack={() => setModal(null)}
                onAnalysis={(id) => {
                  setModal(null);
                  openAnalysis(id);
                }}
                onSave={(body) => submit("review", body, reviewed.id)}
              />
            )}
            {!reviewed && (
              <>
                {current === "overview" && look && (
                  <DayPlan
                    data={data}
                    onModal={setModal}
                    onPage={(p) => void setPage(p)}
                    onAnalysis={openAnalysis}
                  />
                )}
                {current === "overview" && !look && (
                  <Overview
                    data={data}
                    privileged={privileged}
                    onModal={setModal}
                    onPage={(p) => void setPage(p)}
                    onAnalysis={openAnalysis}
                  />
                )}
                {current === "stations" && privileged && (
                  <Stations
                    data={data}
                    onModal={setModal}
                    action={action}
                    pending={pending}
                    weatherAvailable={meta.demo || !!meta.weather_bridge}
                    onAnalysis={openAnalysis}
                    notify={notify}
                  />
                )}
                {current === "trainees" && privileged && (
                  <>
                    <Trainees
                      data={data}
                      onModal={setModal}
                      onPage={(p) => void setPage(p)}
                      onAnalysis={openAnalysis}
                      refresh={refresh}
                      notify={notify}
                    />
                    <OtherAccounts
                      refresh={refresh}
                      notify={notify}
                      trainees={data.trainees}
                    />
                  </>
                )}
                {current === "plans" && (
                  <Plans
                    data={data}
                    privileged={privileged}
                    onModal={setModal}
                    refresh={refresh}
                    notify={notify}
                    ride={ride}
                    reloadRide={reloadRide}
                  />
                )}
                {current === "exercises" && privileged && (
                  <Exercises
                    data={data}
                    onModal={setModal}
                    action={action}
                    pending={pending}
                    refresh={refresh}
                    notify={(text, error) => setToast({ text, error })}
                    onMigrate={setMigration}
                  />
                )}
                {current === "attempts" && (
                  <Attempts
                    data={data}
                    privileged={privileged}
                    onAnalysis={openAnalysis}
                    onModal={setModal}
                    action={action}
                  />
                )}
                {current === "analysis" && (
                  <AnalysisPage
                    data={data}
                    selectedId={attemptId}
                    setSelectedId={setAttemptId}
                    privileged={privileged}
                    onModal={setModal}
                    pending={pending}
                    action={action}
                    onReference={(attempt, lap) =>
                      action(
                        `/exercises/${attempt.scenario.exercise_id}/reference`,
                        { attempt_id: attempt.id, lap },
                        "Przejazd zapisany jako wzorzec tego ćwiczenia.",
                      )
                    }
                  />
                )}
                {current === "rankings" && (
                  <Rankings
                    data={data}
                    privileged={privileged}
                    selfId={session.id}
                    notify={notify}
                  />
                )}
                {current === "controls" && (
                  <ControlsPage
                    data={data}
                    privileged={privileged}
                    selfId={session.id}
                    notify={notify}
                    onDirty={onDirty}
                  />
                )}
                {current === "settings" && privileged && (
                  <Integrations data={data} onModal={setModal} />
                )}
              </>
            )}
          </main>
          <footer>
            RaceCoach <span>System szkolenia techniki jazdy · v0.1</span>
          </footer>
        </div>
        <DialogHost />
        {account && (
          <MyAccount
            user={session}
            onClose={() => setAccount(false)}
            onSaved={setSession}
            notify={notify}
          />
        )}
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
        {modal && !reviewed && (
          <FormModal
            modal={modal}
            data={data}
            onClose={() => setModal(null)}
            onSubmit={submit}
          />
        )}
        {migration && (
          <MigrationDialog
            migration={migration}
            onClose={() => setMigration(null)}
            onDone={async (count) => {
              setMigration(null);
              await refresh();
              setToast({
                text: count
                  ? `Przeniesiono ${count} poz. planu na nową wersję scenariusza.`
                  : "Pozycje planów zostały przy poprzedniej wersji (w archiwum).",
              });
            }}
          />
        )}
        {secret && (
          <Dialog
            title="Stanowisko zarejestrowane"
            subtitle="Token możesz później pokazać w Stanowiska → Zarządzaj."
            onClose={() => setSecret(null)}
          >
            <p>
              Na komputerze {secret.name} uruchom{" "}
              <code>START-Stanowisko.bat</code> i wpisz ten token oraz adres IP
              centrali na stronie, która się otworzy
              (http://127.0.0.1:31399/stanowisko).
            </p>
            <textarea
              aria-label="Token stanowiska"
              readOnly
              rows={3}
              value={secret.token}
            />
            <p className="muted">
              Token daje dostęp wyłącznie do tego stanowiska. W centrali jest
              zapisany zaszyfrowany; nowy wygenerujesz w Stanowiska → Zarządzaj.
            </p>
            <button className="button" onClick={() => setSecret(null)}>
              Zapisano token
            </button>
          </Dialog>
        )}
      </div>
    </LookContext.Provider>
  );
}
