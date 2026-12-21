/** Weekend wyścigowy w panelu: sygnały etapów, wynik kwalifikacji i kary. */
import { useState } from "react";
import type { FormEvent } from "react";
import { Check, Flag, Plus, RotateCcw, Timer, X } from "lucide-react";
import { Classification, ms } from "./coaching";
import type { Action } from "./runs";
import type { Penalty, RaceResult, Run } from "./types";
import { SearchSelect } from "./picker";

const clock = (at: number) =>
  new Date(at * 1000).toLocaleTimeString("pl-PL", {
    hour: "2-digit",
    minute: "2-digit",
  });

/** Co się teraz dzieje i co kliknąć dalej; null, gdy sesja nie czeka na żaden sygnał. */
export function stageText(run: Run) {
  const race = run.race;
  if (race?.stage === "practice")
    return run.scenario.qualify_min
      ? "Rozgrzewka. Gdy wszyscy są gotowi, kliknij „Start kwalifikacji”."
      : "Rozgrzewka. Gdy wszyscy są gotowi, daj sygnał „Start wyścigu”.";
  if (race?.stage === "qualify")
    return race.qualify_ends && run.scenario.mode === "multiplayer"
      ? `Kwalifikacje trwają mniej więcej do ${clock(race.qualify_ends)}. Potem wyścig ruszy sam.`
      : "Kwalifikacje trwają. Potem wyścig ruszy sam.";
  return null;
}

/** Sygnał instruktora do następnego etapu. */
export function StageButton({
  run,
  action,
  pending,
}: {
  run: Run;
  action: Action;
  pending: boolean;
}) {
  const stage = run.race?.stage;
  if (run.status !== "running" || (stage !== "practice" && stage !== "qualify"))
    return null;
  if (stage === "practice" && run.scenario.qualify_min)
    return (
      <button
        className="button race-go"
        disabled={pending}
        onClick={() =>
          action(
            `/runs/${run.id}/qualify/start`,
            {},
            `Kwalifikacje rozpoczęte (${run.scenario.qualify_min} min).`,
          )
        }
      >
        <Timer size={15} />
        Start kwalifikacji
      </button>
    );
  return (
    <button
      className="button race-go"
      disabled={pending}
      title={
        stage === "qualify"
          ? "Kończy kwalifikacje przed czasem i od razu zaczyna wyścig"
          : "Na stanowiskach rusza odliczanie (na serwerze AC – start sesji wyścigowej)."
      }
      onClick={() =>
        action(
          `/runs/${run.id}/race/start`,
          {},
          "Sygnał startu wysłany do stanowisk.",
        )
      }
    >
      <Flag size={15} />
      {stage === "qualify" ? "Zakończ kwalifikacje" : "Start wyścigu"}
    </button>
  );
}

function Qualifying({ run }: { run: Run }) {
  const rows = run.race?.qualifying;
  if (!rows || run.race?.stage === "practice") return null;
  return (
    <details className="qualifying" open={run.race?.stage === "qualify"}>
      <summary>Kwalifikacje</summary>
      <ol>
        {rows.map((r) => (
          <li key={r.attempt_id}>
            <b>{r.best_ms ? r.position : "–"}</b>
            <span>{r.name}</span>
            <span className="mono">
              {r.best_ms ? ms(r.best_ms) : "brak czasu"}
            </span>
          </li>
        ))}
      </ol>
    </details>
  );
}

/** Propozycja kary: kto, ile sekund i decyzja jednym kliknięciem. */
function Proposal({
  penalty,
  action,
  pending,
}: {
  penalty: Penalty;
  action: Action;
  pending: boolean;
}) {
  const [seconds, setSeconds] = useState(String(penalty.seconds)),
    [who, setWho] = useState(penalty.attempt_id);
  const value = Number(seconds);
  const valid = Number.isInteger(value) && value >= 1 && value <= 600;
  const decide = (status: "approved" | "rejected") =>
    action(
      `/penalties/${penalty.id}`,
      status === "approved"
        ? { status, seconds: value, attempt_id: who }
        : { status },
      status === "approved" ? "Kara doliczona do wyniku." : "Bez kary.",
    );
  return (
    <li className="proposal">
      <div>
        <strong>{penalty.title}</strong>
        <span className="muted">
          {penalty.other_name
            ? `${penalty.name} i ${penalty.other_name}`
            : penalty.name}
          {penalty.lap ? ` · okr. ${penalty.lap}` : ""}
          {penalty.reason ? ` · ${penalty.reason}` : ""}
        </span>
        {penalty.kind === "jump_start" && (
          <small>
            Gra sama nakazuje za to przejazd przez aleję. Te sekundy to druga
            kara.
          </small>
        )}
      </div>
      {penalty.other_id && (
        <SearchSelect
          compact
          label=""
          ariaLabel="Kto dostaje karę"
          value={who}
          onChange={setWho}
          options={[
            { value: penalty.attempt_id, label: penalty.name },
            { value: penalty.other_id ?? "", label: penalty.other_name ?? "" },
          ]}
        />
      )}
      <label className="penalty-seconds">
        <input
          type="number"
          min={1}
          max={600}
          value={seconds}
          aria-label="Kara w sekundach"
          onChange={(e) => setSeconds(e.target.value)}
        />
        s
      </label>
      <button
        className="button small"
        disabled={pending || !valid}
        onClick={() => decide("approved")}
      >
        <Check size={14} />
        Daj karę
      </button>
      <button
        className="button secondary small"
        disabled={pending}
        onClick={() => decide("rejected")}
      >
        <X size={14} />
        Bez kary
      </button>
    </li>
  );
}

function OwnPenalty({
  run,
  action,
  pending,
  onClose,
}: {
  run: Run;
  action: Action;
  pending: boolean;
  onClose: () => void;
}) {
  const [who, setWho] = useState(run.participants[0]?.id ?? ""),
    [seconds, setSeconds] = useState("5"),
    [reason, setReason] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    await action(
      `/runs/${run.id}/penalties`,
      { attempt_id: who, seconds: Number(seconds), reason },
      "Kara doliczona do wyniku.",
    );
    onClose();
  }
  return (
    <form className="own-penalty" onSubmit={(e) => void submit(e)}>
      <SearchSelect
        compact
        label=""
        ariaLabel="Kto dostaje karę"
        value={who}
        onChange={setWho}
        options={run.participants.map((p) => ({
          value: p.id,
          label: p.trainee_name,
          detail: p.station_name,
        }))}
      />
      <label className="penalty-seconds">
        <input
          type="number"
          min={1}
          max={600}
          required
          value={seconds}
          aria-label="Kara w sekundach"
          onChange={(e) => setSeconds(e.target.value)}
        />
        s
      </label>
      <input
        required
        minLength={3}
        maxLength={200}
        value={reason}
        placeholder="Za co, np. blokowanie"
        aria-label="Powód kary"
        onChange={(e) => setReason(e.target.value)}
      />
      <button
        className="button small"
        disabled={pending || reason.trim().length < 3}
      >
        Dodaj
      </button>
      <button
        type="button"
        className="button secondary small"
        onClick={onClose}
      >
        Anuluj
      </button>
    </form>
  );
}

/** Kary nałożone przez samą grę: instruktor wie o nich i może je zdjąć. */
function GamePenalties({
  run,
  action,
  pending,
}: {
  run: Run;
  action: Action;
  pending: boolean;
}) {
  return (run.race?.game_penalties ?? []).map((p) => (
    <div className="notice warning game-penalty" key={p.attempt_id}>
      <span>
        <strong>{p.name}</strong>: gra nałożyła karę ({p.title}
        {["pits", "drive"].includes(p.type) && p.param > 0
          ? `, zostało okrążeń: ${p.param}`
          : ""}
        ).
      </span>
      {p.liftable ? (
        <button
          className="button secondary small"
          disabled={pending}
          onClick={() =>
            action(
              `/attempts/${p.attempt_id}/game-penalty/clear`,
              {},
              "Zlecono zdjęcie kary. Ten komunikat zniknie, gdy gra ją zdejmie.",
            )
          }
        >
          Zdejmij karę gry
        </button>
      ) : (
        <small>
          Na tym serwerze nie da się jej zdjąć z panelu (umożliwia to
          AssettoServer). Weź ją pod uwagę, zanim doliczysz sekundy.
        </small>
      )}
    </div>
  ));
}

function Penalties({
  run,
  action,
  pending,
}: {
  run: Run;
  action: Action;
  pending: boolean;
}) {
  const [adding, setAdding] = useState(false);
  const all = run.race?.penalties ?? [];
  const proposed = all.filter((p) => p.status === "proposed");
  const decided = all.filter((p) => p.status !== "proposed");
  return (
    <section className="penalties" aria-label="Kary">
      <div className="penalties-head">
        <strong>
          {proposed.length ? `Do decyzji: ${proposed.length}` : "Kary"}
        </strong>
        {!adding && (
          <button
            className="button secondary small"
            onClick={() => setAdding(true)}
          >
            <Plus size={14} />
            Dodaj karę
          </button>
        )}
      </div>
      {adding && (
        <OwnPenalty
          run={run}
          action={action}
          pending={pending}
          onClose={() => setAdding(false)}
        />
      )}
      {all.length > 0 && (
        <ul>
          {proposed.map((p) => (
            <Proposal
              key={p.id}
              penalty={p}
              action={action}
              pending={pending}
            />
          ))}
          {decided.map((p) => {
            const given = p.status === "approved";
            return (
              <li key={p.id} className={p.status}>
                <div>
                  <strong>
                    {p.name}: {given ? `+${p.seconds} s` : "bez kary"}
                  </strong>
                  <span className="muted">
                    {p.kind === "own" ? p.reason : p.title}
                    {p.lap ? ` · okr. ${p.lap}` : ""}
                  </span>
                </div>
                <button
                  className="text-button"
                  disabled={pending}
                  onClick={() =>
                    action(
                      `/penalties/${p.id}`,
                      { status: given ? "rejected" : "approved" },
                      given ? "Kara cofnięta." : "Kara doliczona do wyniku.",
                    )
                  }
                >
                  <RotateCcw size={13} />
                  {given ? "Cofnij karę" : `Daj karę ${p.seconds} s`}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/** Kwalifikacje i kary na karcie trwającej sesji. */
export function RaceControl(props: {
  run: Run;
  action: Action;
  pending: boolean;
}) {
  const { run } = props;
  if (!run.race || !["running", "stopping", "attention"].includes(run.status))
    return null;
  return (
    <>
      <Qualifying run={run} />
      <GamePenalties {...props} />
      {run.race.stage === "race" && <Penalties {...props} />}
    </>
  );
}

/** Wynik i kary po wyścigu, w „Ostatnich sesjach”. */
export function RaceOutcome(props: {
  run: Run;
  action: Action;
  pending: boolean;
}) {
  const { run } = props;
  // Otwarte od razu, gdy kary czekają; po ostatniej decyzji wynik zostaje na ekranie.
  const [open, setOpen] = useState(!!run.race?.provisional);
  if (!run.race || !run.classification?.some((r) => r.laps)) return null;
  return (
    <details
      className="race-outcome"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>
        {run.race.provisional
          ? "Wynik wstępny, kary czekają na decyzję"
          : "Wynik wyścigu"}
      </summary>
      <Classification rows={run.classification} />
      <Qualifying run={run} />
      <Penalties {...props} />
    </details>
  );
}

/** Wynik wyścigu w podsumowaniu jazdy: kursant widzi tylko zatwierdzone kary. */
export function RaceResultView({ race }: { race: RaceResult }) {
  return (
    <div className="race-result">
      <h3>
        Wyścig
        {race.provisional && <span className="muted">wynik wstępny</span>}
      </h3>
      <p>
        <strong>
          {race.finished
            ? `${race.position}. miejsce z ${race.drivers}`
            : "Wyścig nieukończony"}
        </strong>
        <span className="mono">{ms(race.total_ms)}</span>
        {race.penalty_s > 0 && <span>w tym kary {race.penalty_s} s</span>}
      </p>
      {race.penalties.length > 0 && (
        <ul>
          {race.penalties.map((p) => (
            <li key={p.id}>
              +{p.seconds} s:{" "}
              {p.reason && p.title === "Kara instruktora" ? p.reason : p.title}
              {p.lap ? `, okr. ${p.lap}` : ""}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
