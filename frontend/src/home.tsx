/** Logowanie oraz integracje i dziennik. */
import { GameFolder } from "./gamefolder";
import { useState } from "react";
import type { FormEvent } from "react";
import {
  ArrowRight,
  Flag,
  Monitor,
  Plus,
  SlidersHorizontal,
} from "lucide-react";
import { date, post } from "./api";
import { Backups } from "./backups";
import type { Data, User } from "./types";
import { Logo } from "./nav";
import { Badge, canRain, Empty, Button, PageIntro, skyOnly } from "./ui";
import type { Modal } from "./ui";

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
        <Logo />
        <div className="login-copy">
          <h1>
            Technika.
            <br />
            Powtarzalność.
            <br />
            Postęp.
          </h1>
          <p>Stanowiska, plany i analiza jazdy w jednym miejscu.</p>
        </div>
      </section>
      <section className="login-form">
        <div>
          <h2>Zaloguj się</h2>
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
  notify,
}: {
  data: Data;
  onModal: (m: Modal) => void;
  notify: (text: string, error?: boolean) => void;
}) {
  const real = data.stations.filter((s) => !s.simulated);
  return (
    <>
      <PageIntro title="Integracje, kopie i dziennik">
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
            Pełny deszcz w grze:{" "}
            {real.filter((s) => canRain(s) && !skyOnly(s)).length} z{" "}
            {real.length} stanowisk
          </span>
        </div>
      </div>
      <GameFolder notify={notify} />
      <Backups notify={notify} />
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
