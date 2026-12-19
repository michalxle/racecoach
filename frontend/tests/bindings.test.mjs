import assert from "node:assert/strict";
import { test } from "node:test";
import { readFile } from "node:fs/promises";
import ts from "typescript";

const source = await readFile(
  new URL("../src/bindings.ts", import.meta.url),
  "utf8",
);
const compiled = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
const { assign, duplicates, pedalValue, sameBinding } = await import(
  "data:text/javascript;base64," + Buffer.from(compiled).toString("base64")
);

const seven = { JOY: "{AAA}", BUTTON: "6" };

test("a taken button or key names the function that uses it", () => {
  const before = { ACTION_HORN: { ...seven, KEY: "0x48" } };
  const button = assign(before, "GLANCELEFT", seven);
  assert.deepEqual(
    button.others.map((o) => [o.section, o.field]),
    [["ACTION_HORN", "BUTTON"]],
  );
  const key = assign(before, "DRS", { KEY: "72" });
  assert.deepEqual(
    key.others.map((o) => [o.section, o.field]),
    [["ACTION_HORN", "KEY"]],
  );
  assert.equal(assign(before, "ACTION_HORN", seven).others.length, 0);
  assert.equal(
    assign(before, "DRS", { JOY: "{BBB}", BUTTON: "6" }).others.length,
    0,
  );
});

test("duplicates cover gears of an active shifter", () => {
  const gears = { JOY: "{aaa}", GEAR_2: "6" };
  const all = (ACTIVE) => ({ KERS: seven, SHIFTER: { ...gears, ACTIVE } });
  assert.equal(duplicates(all("1")).length, 1);
  assert.equal(duplicates(all("0")).length, 0);
  assert.equal(sameBinding(all("1"), "KERS", ["BUTTON"])[0].label, "Bieg 2");
});

test("pedal preview follows the range saved for the game", () => {
  assert.equal(pedalValue(0, "-1", "1"), 0);
  assert.equal(pedalValue(1, "1", "-1"), 0);
  assert.equal(pedalValue(0.02, "1", "-1") > 0.95, true);
  assert.equal(pedalValue(0.98, "0.884", "-0.883"), 0);
  assert.equal(pedalValue(0.5, "1", "1"), 0);
});

test("changing the device clears the section's other bindings", () => {
  const before = { HANDBRAKE: { JOY: "{AAA}", BUTTON: "6", AXLE: "-1" } };
  const next = assign(before, "HANDBRAKE", { JOY: "{BBB}", AXLE: "1" });
  assert.equal(next.sections.HANDBRAKE.BUTTON, "-1");
});

test("session buttons take part in the one button, one function rule", () => {
  const { others } = assign({ ACTION_HORN: seven }, "RACECOACH_PAUSE", seven);
  assert.deepEqual(
    others.map((o) => o.section),
    ["ACTION_HORN"],
  );
});
