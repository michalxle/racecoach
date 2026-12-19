/** Auto w trakcie jazdy: ABS i kontrola trakcji z panelu oraz wezwanie do boksu (karta stanowiska). */
import { useState } from "react";
import { Flag, Minus, Plus, Power, X } from "lucide-react";
import type { Action } from "./runs";
import { SetupForm, type SetupValues } from "./setupform";
import type { AssistResult, CarLive, PitState, Station } from "./types";

const assistNames = { abs: "ABS", tc: "Kontrola trakcji" } as const;
type Assist = keyof typeof assistNames;

const resultLabels: Record<string, string> = {
  queued: "zlecono",
  running: "w toku",
  applied: "ustawiono",
  limit: "bez zmiany",
  timeout: "nie wykonano",
  failed: "błąd",
};

/** Wartość z gry: 0 = wyłączone; liczba poziomu zależy od auta. */
export function assistValue(value: number | null | undefined) {
  if (value == null) return "—";
  if (value <= 0.001) return "wył.";
  return value.toLocaleString("pl-PL", { maximumFractionDigits: 2 });
}

function resultText(result?: AssistResult, waiting?: string) {
  if (!result) return "";
  const label = resultLabels[result.state] ?? result.state;
  if (result.state === "running" && waiting) return `w toku – ${waiting}`;
  if (result.state === "applied" && result.before != null)
    return `${label}: ${assistValue(result.before)} → ${assistValue(result.after)}`;
  return result.reason ? `${label} – ${result.reason}` : label;
}

export function pitText(pit: PitState) {
  const r = pit.request;
  const what = r
    ? [
        r.tyres && `opony ${r.tyres}`,
        r.refuel && "tankowanie do pełna",
        r.fuel && `paliwo ${r.fuel} l`,
        r.setup &&
          Object.keys(r.setup).length > 0 &&
          `ustawienia auta: ${Object.keys(r.setup).length}`,
        r.repair && "naprawa",
      ]
        .filter(Boolean)
        .join(", ")
    : "";
  switch (pit.status) {
    case "called":
      return `Wezwany do boksu${what ? ` (${what}${r?.auto ? " – zrobi agent" : " – wybierze kursant"})` : ""} – czeka na zjazd${
        pit.reminders ? ` · przypomnienia: ${pit.reminders}` : ""
      }`;
    case "pitlane":
      return "W alei serwisowej";
    case "service":
      return "Zmiana w boksie – gra przeładowuje się (kursant czeka)";
    case "stopped":
      if (r?.auto)
        return "Zmiana zrobiona – auto stoi w boksie, kursant może wyjeżdżać";
      return `Postój w boksie${what ? ` – ma wybrać: ${what}` : ""}`;
    case "failed":
      return `Zmiana w boksie nieudana: ${pit.result?.reason ?? "sprawdź stanowisko"}`;
    case "done": {
      const tyres = pit.result?.tyres;
      const read = pit.result?.compound ? ` (gra: ${pit.result.compound})` : "";
      if (tyres === "verified")
        return `Pit stop zrobiony – opony zgodne${read}`;
      if (tyres === "mismatch")
        return `Pit stop zrobiony – INNA mieszanka niż polecenie${read}`;
      if (tyres === "unverified")
        return "Pit stop zrobiony – gra nie podała mieszanki";
      return "Pit stop zrobiony";
    }
    case "cancelled":
      return "Wezwanie odwołane";
    default:
      return "";
  }
}

export function CarLiveControls({
  station,
  action,
  pending,
}: {
  station: Station;
  action: Action;
  pending: boolean;
}) {
  const live = station.state.car_live as CarLive | null | undefined;
  const [form, setForm] = useState(false);
  const [tyres, setTyres] = useState("");
  const [refuel, setRefuel] = useState(false);
  const [fuel, setFuel] = useState("");
  const [setup, setSetup] = useState<SetupValues>({});
  const [repair, setRepair] = useState(false);
  const [note, setNote] = useState("");
  const attempt = station.attempt;
  if (!attempt || !live || station.state.game !== "live") return null;
  const assists = live.assists;
  const base = `/attempts/${attempt.id}`;
  const busy = (a: Assist) => assists.busy === a || assists.queued.includes(a);
  const pit = live.pit;
  const tank = live.setup?.find((i) => i.name === "FUEL");
  const active = ["called", "pitlane", "stopped"].includes(pit.status);

  function send(a: Assist, change: "off" | "down" | "up") {
    const words = {
      off: "wyłączenie",
      down: "zmniejszenie",
      up: "zwiększenie",
    };
    void action(
      `${base}/assist`,
      { assist: a, action: change },
      `${assistNames[a]}: zlecono ${words[change]} – agent zmieni na prostej.`,
    );
  }

  function call() {
    void action(
      `${base}/pit`,
      {
        tyres: tyres.trim(),
        refuel,
        repair,
        note: note.trim(),
        fuel: !refuel && Number(fuel) > 0 ? Math.round(Number(fuel)) : null,
        setup,
      },
      "Kursant wezwany do boksu.",
    ).then(() => {
      setForm(false);
      setSetup({});
    });
  }

  return (
    <div className="car-live">
      <div className="car-live-head">
        <strong>Auto w trakcie jazdy</strong>
        <span className="muted">
          Opony: {live.compound || "—"}
          {live.simulated ? " · demo" : ""}
        </span>
      </div>
      {!assists.available && (
        <p className="muted small">
          ABS/TC z panelu niedostępne: {assists.reason}
        </p>
      )}
      {(Object.keys(assistNames) as Assist[]).map((a) => {
        const locked = assists.locked?.[a];
        const manual = assists.manual?.[a];
        const disabled = pending || !assists.available || !!locked;
        return (
          <div key={a} className="assist-row">
            <span className="assist-name">{assistNames[a]}</span>
            <strong
              className="mono"
              title="Wartość odczytana z gry (0 = wyłączone)"
            >
              {assistValue(assists.values[a])}
            </strong>
            <span className="assist-buttons">
              <button
                className="icon-button"
                title="Wyłącz"
                disabled={disabled || busy(a)}
                onClick={() => send(a, "off")}
              >
                <Power size={13} />
              </button>
              <button
                className="icon-button"
                title="Zmniejsz o jeden poziom"
                disabled={disabled || busy(a)}
                onClick={() => send(a, "down")}
              >
                <Minus size={13} />
              </button>
              <button
                className="icon-button"
                title="Zwiększ o jeden poziom"
                disabled={disabled || busy(a)}
                onClick={() => send(a, "up")}
              >
                <Plus size={13} />
              </button>
            </span>
            <span className="assist-state muted">
              {locked
                ? locked === "off"
                  ? "wyłączony w ustawieniach sesji"
                  : "wymuszony w ustawieniach sesji"
                : resultText(assists.results?.[a], assists.waiting)}
            </span>
            {manual && (
              <span className="assist-manual">
                Kursant zmienił na {assistValue(manual.value)} (ustawione:{" "}
                {assistValue(manual.expected)})
              </span>
            )}
          </div>
        );
      })}
      <div className={`pit-row pit-${pit.status}`}>
        <span>{pitText(pit) || "Kursant jedzie normalnie"}</span>
        {active ? (
          <button
            className="text-button"
            disabled={pending}
            onClick={() =>
              void action(
                `${base}/pit/cancel`,
                {},
                "Wezwanie do boksu odwołane.",
              )
            }
          >
            <X size={13} />
            Odwołaj
          </button>
        ) : (
          <button
            className="text-button"
            disabled={pending}
            onClick={() => setForm(!form)}
          >
            <Flag size={13} />
            Wezwij do boksu
          </button>
        )}
      </div>
      {active && pit.request?.manual_reason && (
        <p className="muted small">{pit.request.manual_reason}</p>
      )}
      {form && !active && (
        <div className="pit-form">
          <label>
            Opony
            {live.compounds?.length ? (
              <select value={tyres} onChange={(e) => setTyres(e.target.value)}>
                <option value="">bez zmiany mieszanki</option>
                {live.compounds.map((c) => (
                  <option key={c.short} value={c.short}>
                    {c.name}
                  </option>
                ))}
              </select>
            ) : (
              <input
                value={tyres}
                maxLength={10}
                placeholder="bez zmiany, np. H"
                onChange={(e) =>
                  setTyres(e.target.value.replace(/[^A-Za-z0-9_+-]/g, ""))
                }
              />
            )}
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={refuel}
              onChange={(e) => setRefuel(e.target.checked)}
            />
            Tankowanie do pełna
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={repair}
              onChange={(e) => setRepair(e.target.checked)}
            />
            Naprawa
          </label>
          <label className="wide">
            Paliwo po postoju (l)
            <input
              type="number"
              min={1}
              max={tank?.max ?? 500}
              value={refuel ? "" : fuel}
              disabled={refuel}
              placeholder={refuel ? "do pełna" : "bez zmiany"}
              onChange={(e) => setFuel(e.target.value)}
            />
          </label>
          {live.setup && live.setup.length > 0 && (
            <SetupForm items={live.setup} values={setup} onChange={setSetup} />
          )}
          <label className="wide">
            Dla kursanta
            <input
              value={note}
              maxLength={120}
              placeholder="np. na wyjeździe spokojnie rozgrzej opony"
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <button className="button small" disabled={pending} onClick={call}>
            <Flag size={13} />
            Wezwij
          </button>
          <p className="muted small wide">
            Kursant dostaje komunikat w grze i głosem, zjeżdża i staje w boksie
            – nic nie wybiera. Agent przeładowuje grę z nową mieszanką (ok.
            30–60 s, auto zostaje w boksie; przy okazji nowy komplet opon i
            naprawa), zachowuje pozostałe ustawienia auta, przywraca ABS/TC i
            sprawdza w grze mieszankę oraz zmienione ustawienia.
            {!live.compounds?.length &&
              " Lista mieszanek pojawi się, gdy gra wczyta auto (aplikacja RaceCoach w CSP). Do tego czasu opony wybierze kursant w menu pit stopu."}
          </p>
        </div>
      )}
    </div>
  );
}
