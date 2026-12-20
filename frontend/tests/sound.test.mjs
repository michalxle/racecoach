import assert from "node:assert/strict";
import { test } from "node:test";
import { readFile } from "node:fs/promises";
import ts from "typescript";

const source = await readFile(
  new URL("../src/sound.ts", import.meta.url),
  "utf8",
);
const compiled = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
const { Resampler, toPcm, fromPcm } = await import(
  "data:text/javascript;base64," + Buffer.from(compiled).toString("base64")
);

test("mikrofon 48 i 44,1 kHz daje 16 tys. próbek na sekundę bez zmiany poziomu", () => {
  for (const rate of [48000, 44100, 16000]) {
    const resampler = new Resampler(rate);
    let out = [];
    for (let i = 0; i < rate; i += 100)
      out = out.concat(resampler.push(new Float32Array(100).fill(0.5)));
    assert.ok(Math.abs(out.length - 16000) <= 1, `${rate}: ${out.length}`);
    assert.ok(out.every((v) => Math.abs(v - 0.5) < 1e-6));
  }
});

test("dźwięk po drodze się nie zmienia, a zbyt głośny jest obcinany", () => {
  const pcm = toPcm([0, 0.5, -0.5, 2, -2]);
  assert.deepEqual([...pcm], [0, 16384, -16383, 32767, -32767]);
  const back = fromPcm(Buffer.from(pcm.buffer).toString("base64"));
  assert.ok(Math.abs(back[1] - 0.5) < 1e-3 && Math.abs(back[4] + 1) < 1e-3);
});
