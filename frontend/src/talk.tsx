/** Rozmowa z kursantem: „Przytrzymaj i mów” przy stanowisku lub sesji oraz odsłuch odpowiedzi w całym panelu. */
import { useEffect, useRef, useState } from "react";
import { Mic, Volume2 } from "lucide-react";
import { api, ApiError } from "./api";
import { fromPcm, RATE, Resampler, toPcm } from "./sound";

/** Porcja wysyłana naraz: najwyżej 1,5 s dźwięku (limit centrali to 2 s). */
const MAX_SEND = RATE * 1.5;

const worklet = `registerProcessor("mic", class extends AudioWorkletProcessor {
  process(inputs) { if (inputs[0][0]) this.port.postMessage(inputs[0][0].slice()); return true; }
});`;

type Session = { stop: () => void };

/** Mikrofon → porcje do centrali, aż do stop(). Kolejne porcje czekają, aż poprzednia dojdzie, żeby nie zmieniły kolejności. */
async function speak(
  stations: string[],
  onReady: () => void,
  onError: (text: string) => void,
  onDeaf: (ids: string[]) => void,
): Promise<Session> {
  if (!navigator.mediaDevices?.getUserMedia)
    throw new Error(
      "Przeglądarka udostępnia mikrofon tylko na komputerze centralnym. Otwórz tam panel pod adresem localhost.",
    );
  const stream = await navigator.mediaDevices
    .getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        channelCount: 1,
      },
    })
    .catch((e: DOMException) => {
      throw new Error(
        e.name === "NotFoundError"
          ? "Nie znaleziono mikrofonu."
          : "Przeglądarka nie ma dostępu do mikrofonu. Zezwól na niego obok paska adresu.",
      );
    });
  const context = new AudioContext();
  const url = URL.createObjectURL(
    new Blob([worklet], { type: "text/javascript" }),
  );
  let waiting: number[] = [],
    sending = false,
    stopped = false;
  const close = () => {
    stopped = true;
    stream.getTracks().forEach((t) => t.stop());
    void context.close();
  };
  async function flush() {
    if (sending) return;
    sending = true;
    try {
      while (waiting.length >= RATE / 10 || (stopped && waiting.length)) {
        const part = waiting.slice(0, MAX_SEND);
        waiting = waiting.slice(MAX_SEND);
        const reply = await api<{ deaf: string[] }>(
          `/voice/talk?to=${stations.join(",")}`,
          {
            method: "POST",
            body: toPcm(part),
            headers: { "Content-Type": "application/octet-stream" },
          },
        );
        onDeaf(reply.deaf);
      }
    } catch (e) {
      waiting = [];
      if (!stopped) {
        close();
        onError((e as Error).message);
      }
    } finally {
      sending = false;
    }
  }
  try {
    await context.audioWorklet.addModule(url);
    const node = new AudioWorkletNode(context, "mic", { numberOfOutputs: 0 });
    const resampler = new Resampler(context.sampleRate);
    node.port.onmessage = (e: MessageEvent<Float32Array>) => {
      if (stopped) return;
      waiting.push(...resampler.push(e.data));
      void flush();
    };
    context.createMediaStreamSource(stream).connect(node);
    await context.resume();
  } catch (e) {
    close();
    throw e;
  } finally {
    URL.revokeObjectURL(url);
  }
  onReady();
  return {
    stop: () => {
      if (stopped) return;
      close();
      void flush();
    },
  };
}

export function TalkButton({
  stations,
  label = "Przytrzymaj i mów",
  notify,
}: {
  /** Identyfikatory stanowisk, które mają usłyszeć instruktora. */
  stations: string[];
  label?: string;
  notify: (text: string, error?: boolean) => void;
}) {
  const [state, setState] = useState<"off" | "opening" | "on">("off"),
    [deaf, setDeaf] = useState(false);
  const held = useRef(false),
    session = useRef<Session | null>(null);
  const end = () => {
    held.current = false;
    session.current?.stop();
    session.current = null;
    setState("off");
  };
  async function begin() {
    if (held.current) return;
    held.current = true;
    setDeaf(false);
    setState("opening");
    try {
      const next = await speak(
        stations,
        () => held.current && setState("on"),
        (text) => {
          end();
          notify(text, true);
        },
        (ids) => setDeaf(ids.length > 0),
      );
      // Przycisk puszczony, zanim mikrofon był gotowy.
      if (!held.current || session.current) next.stop();
      else session.current = next;
    } catch (e) {
      end();
      notify((e as Error).message, true);
    }
  }
  // Puszczenie poza przyciskiem, inne okno albo zniknięcie karty kończy rozmowę.
  useEffect(() => {
    if (state === "off") return;
    const stop = () => end();
    const events = ["pointerup", "pointercancel", "blur"];
    events.forEach((e) => window.addEventListener(e, stop));
    return () => events.forEach((e) => window.removeEventListener(e, stop));
  }, [state]);
  useEffect(() => () => end(), []);
  const key = (e: React.KeyboardEvent) => [" ", "Enter"].includes(e.key);
  return (
    <button
      type="button"
      className={`button secondary small talk ${state}`}
      aria-pressed={state === "on"}
      title="Trzymaj przycisk, gdy mówisz. Kursant odpowiada przyciskiem na kierownicy."
      onPointerDown={(e) => {
        if (e.button === 0) void begin();
      }}
      onKeyDown={(e) => {
        if (key(e)) {
          e.preventDefault();
          if (!e.repeat) void begin();
        }
      }}
      onKeyUp={(e) => key(e) && end()}
      onContextMenu={(e) => e.preventDefault()}
    >
      <Mic size={14} />
      {state === "on"
        ? deaf
          ? "Stanowisko nie słucha"
          : "Mów teraz"
        : state === "opening"
          ? "Włączam mikrofon…"
          : label}
    </button>
  );
}

type Heard = {
  station_id: string;
  station: string;
  name: string;
  audio: string;
};

/** Odpowiedzi kursantów słychać na każdej stronie panelu; pasek pokazuje, kto mówi. */
export function TalkListener() {
  const [who, setWho] = useState("");
  useEffect(() => {
    let active = true,
      after: number | null = null,
      context: AudioContext | null = null,
      timer: ReturnType<typeof setTimeout>;
    const abort = new AbortController();
    const next: Record<string, number> = {};
    // Przeglądarka odblokowuje dźwięk dopiero po pierwszym kliknięciu w panelu.
    const unlock = () => {
      context ??= new AudioContext();
      void context.resume();
    };
    window.addEventListener("pointerdown", unlock);
    window.addEventListener("keydown", unlock);
    function play(item: Heard) {
      setWho([item.name, item.station].filter(Boolean).join(", "));
      clearTimeout(timer);
      timer = setTimeout(() => setWho(""), 1500);
      if (!context) return;
      const samples = fromPcm(item.audio);
      const buffer = context.createBuffer(1, samples.length, RATE);
      buffer.copyToChannel(samples, 0);
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(context.destination);
      const late = (next[item.station_id] ?? 0) < context.currentTime;
      const at = late ? context.currentTime + 0.12 : next[item.station_id];
      source.start(at);
      next[item.station_id] = at + buffer.duration;
    }
    async function loop() {
      while (active) {
        try {
          const reply: { next: number; items: Heard[] } = await api(
            `/voice/listen${after == null ? "" : `?after=${after}`}`,
            { signal: abort.signal },
          );
          if (!active) return;
          after = reply.next;
          reply.items.forEach(play);
        } catch (e) {
          if (!active) return;
          if (e instanceof ApiError && [401, 403].includes(e.status)) return;
          after = null;
          await new Promise((r) => setTimeout(r, 3000));
        }
      }
    }
    void loop();
    return () => {
      active = false;
      abort.abort();
      clearTimeout(timer);
      window.removeEventListener("pointerdown", unlock);
      window.removeEventListener("keydown", unlock);
      void context?.close();
    };
  }, []);
  if (!who) return null;
  return (
    <div className="talk-heard" role="status">
      <Volume2 size={17} />
      Mówi: {who}
    </div>
  );
}
