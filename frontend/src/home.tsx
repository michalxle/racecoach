/** Logowanie, przegląd oraz integracje i dziennik. */
import { useState } from "react";
import type { FormEvent } from "react";
import {
  Activity,
  ArrowRight,
  BookOpen,
  ChevronRight,
  ClipboardList,
  Flag,
  Monitor,
  Play,
  Plus,
  SlidersHorizontal,
  TrendingUp,
  Users,
} from "lucide-react";
import { date, post } from "./api";
import type { Data, User } from "./types";
import { FirstSteps } from "./firststeps";
import { LapTimes } from "./laprules";
import { TrackMap } from "./visuals";
import { Badge, canRain, Initials, Empty, Button, PageIntro } from "./ui";
import type { Page, Modal } from "./ui";

export function Login({
  demo,
  onLogin,
}: {
  demo: boolean;
  onLogin: (u: User) => void;
}) {
  const [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function login(e?: FormEvent, isDemo = false) {
    e?.preventDefault();
    setBusy(true);
    setError("");
    try {
      onLogin(
        await post<User>("/auth/login", {
          email: isDemo ? "instruktor@demo.local" : email,
          password: isDemo ? "Trening2026!" : password,
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-shell">
      <section className="login-story">
        <a className="brand" href="#">
          <div className="brand-mark">
            R<span>C</span>
          </div>
          <div>
            RaceCoach<small>DRIVER DEVELOPMENT</small>
          </div>
        </a>
        <div className="login-copy">
          <div className="eyebrow">KAŻDY PRZEJAZD MA ZNACZENIE</div>
          <h1>
            Technika.
            <br />
            Powtarzalność.
            <br />
            <em>Postęp.</em>
          </h1>
          <p>
            Jedno centrum zarządzania stanowiskami i rozwojem Twoich kursantów.
          </p>
          <div className="login-marks">
            <span>
              <Monitor size={17} />
              Stanowiska
            </span>
            <span>
              <ClipboardList size={17} />
              Plany
            </span>
            <span>
              <Activity size={17} />
              Telemetria
            </span>
          </div>
        </div>
        <div className="login-bottom">
          ASSETTO CORSA <i /> DIY DIRECT DRIVE
        </div>
      </section>
      <section className="login-form">
        <div>
          <div className="eyebrow">CENTRUM SZKOLENIA</div>
          <h2>Witaj w RaceCoach</h2>
          <p className="muted">Zaloguj się, aby kontynuować szkolenie.</p>
          <form onSubmit={(e) => login(e)}>
            <label>
              E-mail
              <input
                type="email"
                autoComplete="username"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="instruktor@local"
              />
            </label>
            <label>
              Hasło
              <input
                type="password"
                autoComplete="current-password"
                required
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
              <ArrowRight size={17} />
            </button>
          </form>
          {demo && (
            <div className="demo-login">
              <span className="demo-tag">ŚRODOWISKO DEMO</span>
              <p>
                Sprawdź dwa stanowiska, plany i przykładowe przejazdy bez
                sprzętu.
              </p>
              <button
                className="button secondary full"
                disabled={busy}
                onClick={() => login(undefined, true)}
              >
                Otwórz demonstrację
                <ArrowRight size={16} />
              </button>
            </div>
          )}
          <p className="login-help">
            Pierwsze dane instruktora są zapisane lokalnie w pliku{" "}
            <code>
              {demo ? ".local/bootstrap.json" : ".local/live/bootstrap.json"}
            </code>{" "}
            (lub w wybranym folderze danych).
          </p>
        </div>
      </section>
    </div>
  );
}

export function Overview({
  data,
  privileged,
  onModal,
  onPage,
  onAnalysis,
}: {
  data: Data;
  privileged: boolean;
  onModal: (m: Modal) => void;
  onPage: (p: Page) => void;
  onAnalysis: (id: string) => void;
}) {
  const online = data.stations.filter((s) => s.online).length,
    running = data.stations.filter((s) => s.state.game === "live").length,
    recorded = data.attempts.filter(
      (a) => a.sample_count > 0 && a.trainee_id !== "reference",
    ).length;
  const items = data.plans.flatMap((p) => p.items),
    passed = items.filter((i) => i.status === "passed").length,
    track = data.tracks[0];
  return (
    <>
      <PageIntro
        eyebrow="TWOJE CENTRUM DOWODZENIA"
        title={
          privileged
            ? "Dobry trening zaczyna się tutaj."
            : "Twój kolejny krok za kierownicą."
        }
        description={
          privileged
            ? "Stanowiska, kursanci i postępy — w jednym miejscu."
            : "Sprawdź plan, przejrzyj próby i zobacz, gdzie zyskujesz czas."
        }
      >
        {privileged && (
          <Button onClick={() => onModal({ kind: "run" })}>
            <Play size={16} />
            Przygotuj sesję
          </Button>
        )}
      </PageIntro>
      {privileged && (
        <FirstSteps data={data} onModal={onModal} onPage={onPage} />
      )}
      <div className="stats-grid">
        {[
          {
            label: privileged ? "Stanowiska online" : "Aktywne plany",
            value: privileged
              ? `${online} / ${data.stations.length}`
              : data.plans.length,
            icon: Monitor,
            detail: privileged
              ? `${running} w trakcie jazdy`
              : "Program dopasowany do Ciebie",
          },
          {
            label: privileged ? "Kursanci" : "Sesje do zrobienia",
            value: privileged
              ? data.trainees.length
              : items.filter((i) => !["passed", "skipped"].includes(i.status))
                  .length,
            icon: privileged ? Users : ClipboardList,
            detail: privileged
              ? "Zarejestrowane konta"
              : "Czekają w Twoim planie",
          },
          {
            label: "Zapisane przejazdy",
            value: recorded,
            icon: Flag,
            detail: "Historia i dane do porównań",
          },
          {
            label: "Zaliczone sesje planu",
            value: `${passed} / ${items.length}`,
            icon: TrendingUp,
            detail: "Ocena zatwierdzona przez instruktora",
          },
        ].map((s, i) => (
          <div className="stat-card" key={s.label}>
            <div className="stat-label">
              {s.label}
              <s.icon size={18} />
            </div>
            <div className="stat-value">{s.value}</div>
            <div className="stat-detail">
              <span className={i === 0 ? "green-dot" : ""} />
              {s.detail}
            </div>
          </div>
        ))}
      </div>
      <div className="overview-grid">
        <section className="panel">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">
                {privileged ? "PODGLĄD NA ŻYWO" : "PROGRAM SZKOLENIA"}
              </span>
              <h2>{privileged ? "Stanowiska treningowe" : "Twoje plany"}</h2>
            </div>
            <button
              className="text-button"
              onClick={() => onPage(privileged ? "stations" : "plans")}
            >
              Zobacz wszystkie
              <ArrowRight size={15} />
            </button>
          </div>
          {privileged ? (
            <div className="station-overview">
              {data.stations.map((s) => (
                <div key={s.id} className="station-row">
                  <div
                    className={`station-icon ${s.state.game === "live" ? "active" : ""}`}
                  >
                    <Monitor size={23} />
                  </div>
                  <div className="station-row-name">
                    <strong>{s.name}</strong>
                    <span>
                      {s.attempt?.trainee_name || "Oczekuje na kursanta"}
                    </span>
                  </div>
                  <Badge
                    status={s.online ? s.state.game : "error"}
                    label={!s.online ? "Offline" : undefined}
                  />
                  <button
                    className="icon-button"
                    aria-label={`Otwórz ${s.name}`}
                    onClick={() => onPage("stations")}
                  >
                    <ChevronRight size={18} />
                  </button>
                </div>
              ))}
              {!data.stations.length && (
                <Empty title="Dodaj pierwsze stanowisko">
                  Zacznij od pierwszych kroków u góry strony.
                </Empty>
              )}
            </div>
          ) : (
            data.plans.map((p) => (
              <div key={p.id} className="plan-overview">
                <BookOpen size={20} />
                <div>
                  <strong>{p.title}</strong>
                  <span>
                    {p.items.filter((i) => i.status === "passed").length} z{" "}
                    {p.items.length} sesji zaliczonych
                  </span>
                </div>
                <button className="text-button" onClick={() => onPage("plans")}>
                  Otwórz
                  <ArrowRight size={15} />
                </button>
              </div>
            ))
          )}
          <div className="section-divider" />
          <div className="panel-heading compact">
            <h3>Ostatnie przejazdy</h3>
            <button className="text-button" onClick={() => onPage("attempts")}>
              Historia
              <ArrowRight size={15} />
            </button>
          </div>
          <div className="recent-list">
            {data.attempts.slice(0, 4).map((a) => (
              <button
                className="recent-row"
                key={a.id}
                onClick={() => onAnalysis(a.id)}
              >
                <Initials name={a.trainee_name} />
                <div>
                  <strong>{a.trainee_name}</strong>
                  <span>{a.exercise_title}</span>
                </div>
                <div>
                  <small>{date(a.created)}</small>
                  <LapTimes best={a.best} uncounted={a.void} />
                  <span className="recent-link">
                    Analiza
                    <ChevronRight size={13} />
                  </span>
                </div>
              </button>
            ))}
          </div>
        </section>
        <div className="overview-right">
          {track ? (
            <TrackMap track={track} compact />
          ) : (
            <div className="panel">
              <Empty title="Tu pojawi się mapa toru">
                Mapa pobierze się sama z pierwszym scenariuszem albo przejazdem.
              </Empty>
            </div>
          )}
          <section className="panel next-training">
            <span className="eyebrow">ROZWÓJ KROK PO KROKU</span>
            <h2>Od danych do lepszej jazdy.</h2>
            <p>
              Porównaj punkt hamowania, przebieg gazu i tempo na każdej sekcji
              toru.
            </p>
            <button className="text-button" onClick={() => onPage("analysis")}>
              Przejdź do analizy
              <ArrowRight size={16} />
            </button>
            <div className="training-steps">
              <div>
                <span>01</span>Wybierz przejazd
              </div>
              <div>
                <span>02</span>Ustaw wzorzec
              </div>
              <div>
                <span>03</span>Znajdź obszar do poprawy
              </div>
            </div>
          </section>
        </div>
      </div>
    </>
  );
}

/** Polecenia wysyłane do stanowisk – nazwy w dzienniku. */
const commandNames: Record<string, string> = {
  prepare_session: "Przygotowanie sesji",
  start_session: "Uruchomienie gry",
  stop_session: "Zakończenie jazdy",
  race_start: "Sygnał startu wyścigu",
  hardware_profile: "Ustawienie bazy DD",
  export_track: "Pobranie mapy toru",
  set_weather: "Zmiana pogody",
  set_assist: "Zmiana ABS lub kontroli trakcji",
  pit_call: "Wezwanie do boksu",
  pit_cancel: "Odwołanie wezwania do boksu",
  message: "Wiadomość do kierowcy",
  replay_start: "Odtworzenie przejazdu w grze",
  replay_stop: "Zakończenie odtwarzania",
  update_agent: "Aktualizacja programu stanowiska",
  install_packages: "Instalacja pakietów",
  restart_agent: "Ponowne uruchomienie programu stanowiska",
  check_packages: "Sprawdzenie pakietów",
  check_server: "Sprawdzenie połączenia z serwerem gry",
  controls_import: "Wczytanie sterowania z gry",
  controls_devices: "Odczyt urządzeń",
  controls_capture: "Przypisanie osi lub przycisku",
  controls_wheel: "Odczyt ustawień bazy",
  controls_wheel_apply: "Zmiana ustawień bazy",
};

export function Integrations({
  data,
  onModal,
}: {
  data: Data;
  onModal: (m: Modal) => void;
}) {
  const real = data.stations.filter((s) => !s.simulated);
  return (
    <>
      <PageIntro
        eyebrow="STAN SYSTEMU"
        title="Połączenia i dziennik."
        description="Co jest podłączone i co stanowiska zrobiły na Twoje polecenie."
      >
        <Button secondary onClick={() => onModal({ kind: "pair" })}>
          <Plus size={16} />
          Dodaj stanowisko
        </Button>
      </PageIntro>
      <div className="integration-grid">
        <div className="panel integration-card">
          <Monitor size={24} />
          <h3>Assetto Corsa</h3>
          <p>
            Program stanowiska przygotowuje sesję, uruchamia grę i zapisuje
            jazdę. Działa na komputerze z Windows.
          </p>
          <span className="integration-status">
            {real.filter((s) => s.online).length} z {real.length} stanowisk
            połączonych
          </span>
        </div>
        <div className="panel integration-card">
          <SlidersHorizontal size={24} />
          <h3>Baza kierownicy DD</h3>
          <p>
            Siłę i kąt ustawisz w zakładce Sterowanie i sprzęt. Obsługiwane są
            OpenFFBoard i FFBeast.
          </p>
          <span className="integration-status">
            {real.filter((s) => s.online && s.state.hardware?.connected).length}{" "}
            podłączonych baz
          </span>
        </div>
        <div className="panel integration-card">
          <Flag size={24} />
          <h3>Sesje grupowe i pogoda</h3>
          <p>
            Wspólną jazdę prowadzi serwer gry uruchamiany przez centralę. Pogodę
            w trakcie sesji grupowej zmienia AssettoServer.
          </p>
          <span className="integration-status">
            Deszcz w grze: {real.filter((s) => canRain(s)).length} z{" "}
            {real.length} stanowisk
          </span>
        </div>
      </div>
      <section className="panel">
        <div className="panel-heading">
          <h2>Dziennik poleceń</h2>
          <span className="muted">Ostatnie 100 operacji</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Czas</th>
                <th>Stanowisko</th>
                <th>Operacja</th>
                <th>Status</th>
                <th>Wynik</th>
              </tr>
            </thead>
            <tbody>
              {data.commands.map((c) => (
                <tr key={c.id}>
                  <td>{date(c.created)}</td>
                  <td>{c.station_name}</td>
                  <td>{commandNames[c.kind] ?? c.kind}</td>
                  <td>
                    <Badge status={c.status} />
                  </td>
                  <td className="result-cell">
                    {c.result.error ||
                      (c.status === "succeeded"
                        ? "Wykonane"
                        : "Czeka na stanowisko")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!data.commands.length && (
          <Empty title="Brak zleconych operacji">
            Pierwsze polecenia pojawią się po przygotowaniu sesji lub zmianie
            profilu.
          </Empty>
        )}
      </section>
    </>
  );
}
