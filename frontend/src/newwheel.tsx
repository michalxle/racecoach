/** Nowa kierownica kursanta: krótkie przypisanie najważniejszych przycisków, jeden po drugim. */
import { useEffect, useRef, useState } from "react";
import { assign } from "./bindings";
import type { Sections } from "./bindings";
import { Dialog } from "./ui";

type Device = { name: string; product_guid: string };
const STEPS: [string, string][] = [
  ["GEARUP", "Bieg w górę"],
  ["GEARDN", "Bieg w dół"],
  ["RACECOACH_PAUSE", "Pauza"],
  ["RACECOACH_FINISH", "Zakończenie jazdy"],
  ["ABSUP", "ABS +"],
  ["ABSDN", "ABS −"],
  ["TCUP", "Kontrola trakcji +"],
  ["TCDN", "Kontrola trakcji −"],
];

export function NewWheelWizard({
  name,
  capture,
  onDone,
  onClose,
}: {
  name: string;
  /** Czeka na przycisk naciśnięty na stanowisku (ok. 10 s). */
  capture: () => Promise<{ device: Device; button: number }>;
  onDone: (sections: Sections, devices: Device[]) => Promise<void>;
  onClose: () => void;
}) {
  const [step, setStep] = useState(0),
    [message, setMessage] = useState(""),
    [waiting, setWaiting] = useState(true);
  const found = useRef<{ sections: Sections; devices: Device[] }>({
    sections: {},
    devices: [],
  });
  const last = step >= STEPS.length;
  // Stanowisko czeka na jeden przycisk naraz, więc „Pomiń” nie zaczyna nowego czekania: wynik trafia do bieżącego kroku.
  const current = useRef(0);
  const go = (next: number) => {
    current.current = next;
    setMessage("");
    setStep(next);
  };
  useEffect(() => {
    if (!waiting) return;
    let active = true;
    const listen = async () => {
      while (active && current.current < STEPS.length) {
        const { device, button } = await capture();
        const [section] = STEPS[current.current] ?? [];
        if (!active || !section) return;
        const { sections, others } = assign(found.current.sections, section, {
          JOY: device.product_guid,
          BUTTON: String(button),
        });
        if (others.length) {
          setMessage(
            `Ten przycisk to już „${others[0].label}”. Naciśnij inny.`,
          );
          continue;
        }
        const devices = found.current.devices.filter(
          (d) => d.product_guid !== device.product_guid,
        );
        found.current = { sections, devices: [...devices, device] };
        go(current.current + 1);
      }
    };
    listen().catch((e: Error) => {
      if (!active) return;
      setMessage(e.message);
      setWaiting(false);
    });
    return () => {
      active = false;
    };
  }, [waiting]);
  const count = Object.keys(found.current.sections).length;
  return (
    <Dialog
      title="Ustaw przyciski kierownicy"
      subtitle={`${name} · zapamiętamy je na Twoim koncie dla tego modelu`}
      onClose={onClose}
    >
      {last ? (
        <>
          <p>
            {count
              ? `Gotowe. Ustawione przyciski: ${count}. Pozostałe działają jak na stanowisku.`
              : "Żaden przycisk nie został ustawiony. Wszystkie działają jak na stanowisku."}
          </p>
          <div className="dialog-actions">
            <button
              type="button"
              className="button"
              onClick={() =>
                void onDone(found.current.sections, found.current.devices)
              }
            >
              Zapisz
            </button>
          </div>
        </>
      ) : (
        <>
          <p className="wizard-step" aria-live="polite">
            <small>
              Krok {step + 1} z {STEPS.length}
            </small>
            <strong>{STEPS[step][1]}</strong>
            Naciśnij i puść przycisk na kierownicy.
          </p>
          {message && (
            <div className="notice warning" role="alert">
              {message}
            </div>
          )}
          <div className="dialog-actions">
            <button
              type="button"
              className="button secondary"
              disabled={waiting}
              onClick={() => {
                setMessage("");
                setWaiting(true);
              }}
            >
              Jeszcze raz
            </button>
            <button
              type="button"
              className="button secondary"
              onClick={() => go(step + 1)}
            >
              Pomiń
            </button>
            <button
              type="button"
              className="button"
              onClick={() => go(STEPS.length)}
            >
              Zakończ
            </button>
          </div>
        </>
      )}
    </Dialog>
  );
}
