/** Dźwięk rozmowy: PCM 16 bit, mono, 16 kHz (ten sam format w centrali i na stanowisku). */
export const RATE = 16000;

/** Zmiana częstotliwości próbek z mikrofonu na 16 kHz przez uśrednianie; reszta przechodzi do następnej porcji. */
export class Resampler {
  private step: number;
  private at = 0;
  private sum = 0;
  private count = 0;
  constructor(rate: number) {
    this.step = RATE / rate;
  }
  push(input: Float32Array): number[] {
    const out: number[] = [];
    for (const value of input) {
      this.sum += value;
      this.count += 1;
      this.at += this.step;
      if (this.at >= 1) {
        this.at -= 1;
        out.push(this.sum / this.count);
        this.sum = this.count = 0;
      }
    }
    return out;
  }
}

export const toPcm = (samples: number[]) =>
  Int16Array.from(samples, (v) =>
    Math.round(Math.max(-1, Math.min(1, v)) * 32767),
  );

export function fromPcm(base64: string) {
  const raw = atob(base64);
  const view = new DataView(
    Uint8Array.from(raw, (c) => c.charCodeAt(0)).buffer,
  );
  return Float32Array.from(
    { length: raw.length >> 1 },
    (_, i) => view.getInt16(i * 2, true) / 32768,
  );
}
