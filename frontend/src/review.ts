/** Wspólna analiza instruktora i stanowiska: wspólny wybór przejazdu, okrążenia, sekcji i kursora. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, post } from "./api";

export type ReviewState = {
  active?: boolean;
  attempt_id?: string | null;
  reference_id?: string | null;
  lap?: number | null;
  reference_lap?: number | null;
  section?: string | null;
  progress?: number | null;
  v: number;
  by?: string;
};

export type ReviewSync = {
  /** Ostatni stan zmieniony przez drugą stronę (null, gdy jeszcze nic nie przyszło). */
  incoming: ReviewState | null;
  publish: (patch: Partial<ReviewState>) => void;
};

/**
 * Odczyt stanu co ~0,7 s i wysyłanie własnych zmian (łączonych przez 150 ms, żeby przesuwanie
 * kursora nie zalewało centrali). `incoming` zmienia się tylko po zmianie zrobionej po drugiej stronie.
 */
export function useReviewSync(
  path: string | null,
  me: "instructor" | "station",
) {
  const [state, setState] = useState<ReviewState | null>(null),
    [incoming, setIncoming] = useState<ReviewState | null>(null);
  const seen = useRef(0),
    queued = useRef<Partial<ReviewState>>({}),
    timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => {
    if (!path) return;
    let alive = true,
      next: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      try {
        const s = await api<ReviewState>(path);
        if (!alive) return;
        setState(s);
        if (s.v > seen.current) {
          seen.current = s.v;
          if (s.by && s.by !== me) setIncoming(s);
        }
      } catch {
        /* chwilowy brak połączenia – kolejna próba za chwilę */
      }
      if (alive) next = setTimeout(tick, 700);
    };
    tick();
    return () => {
      alive = false;
      clearTimeout(next);
    };
  }, [path, me]);
  const publish = useCallback(
    (patch: Partial<ReviewState>) => {
      if (!path) return;
      queued.current = { ...queued.current, ...patch };
      clearTimeout(timer.current);
      timer.current = setTimeout(async () => {
        const body = queued.current;
        queued.current = {};
        try {
          const s = await post<ReviewState>(path, body);
          seen.current = Math.max(seen.current, s.v);
          setState(s);
        } catch {
          /* zmiana przepada; druga strona zostaje przy poprzednim wyborze */
        }
      }, 150);
    },
    [path],
  );
  return { state, incoming, publish };
}
