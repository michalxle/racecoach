import assert from "node:assert/strict";
import { test } from "node:test";
import { readFile } from "node:fs/promises";
import ts from "typescript";

const source = await readFile(
  new URL("../src/listing.ts", import.meta.url),
  "utf8",
);
const compiled = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
const L = await import(
  "data:text/javascript;base64," + Buffer.from(compiled).toString("base64")
);

const scenario = (id, more = {}) => ({
  id,
  title: id,
  track_id: "monza",
  track_name: "Monza",
  car: "abarth",
  mode: "either",
  duration: 15,
  conditions: { rain: 0 },
  created: 0,
  last_used: null,
  drill: null,
  ...more,
});

test("search ignores case, order of words and Polish letters", () => {
  assert.ok(L.matches("monza ŁÓDŹ", "Łódź · Monza"));
  assert.ok(L.matches("lodz", "Łódź"));
  assert.ok(!L.matches("monza spa", "Monza"));
  assert.ok(L.matches("   ", "cokolwiek"));
});

test("scenarios are filtered by track, car, weather and drill", () => {
  const list = [
    scenario("a"),
    scenario("b", { track_id: "spa", track_name: "Spa" }),
    scenario("c", { car: "mx5", conditions: { rain: 0.4 } }),
    scenario("d", { drill: { name: "Zakręt 1" } }),
  ];
  const ids = (f) =>
    L.filterScenarios(list, { ...L.noFilter, ...f }).map((e) => e.id);
  assert.deepEqual(ids({ track: "spa" }), ["b"]);
  assert.deepEqual(ids({ car: "mx5" }), ["c"]);
  assert.deepEqual(ids({ weather: "rain" }), ["c"]);
  assert.deepEqual(ids({ weather: "dry", kind: "drill" }), ["d"]);
  assert.deepEqual(ids({ kind: "laps", track: "monza" }), ["a", "c"]);
  assert.equal(
    L.activeFilters({ ...L.noFilter, track: "spa", sort: "name" }),
    1,
  );
});

test("scenarios sort by date, last use, name and track", () => {
  const list = [
    scenario("Beta", { created: 10, last_used: 50, track_name: "Spa" }),
    scenario("Alfa", { created: 30, last_used: null, track_name: "Monza" }),
    scenario("Ćma", { created: null, last_used: 90, track_name: "Imola" }),
  ];
  const order = (sort) =>
    L.filterScenarios(list, { ...L.noFilter, sort }).map((e) => e.id);
  assert.deepEqual(order("newest"), ["Alfa", "Beta", "Ćma"]);
  assert.deepEqual(order("used"), ["Ćma", "Beta", "Alfa"]);
  assert.deepEqual(order("name"), ["Alfa", "Beta", "Ćma"]);
  assert.deepEqual(order("track"), ["Ćma", "Alfa", "Beta"]);
});

test("plan for the day skips done, passed and group sessions", () => {
  const items = [
    {
      id: "1",
      title: "a",
      exercise_id: "e",
      mode: "either",
      status: "ready",
      scheduled: "2026-12-22",
      sequence: 2,
    },
    {
      id: "2",
      title: "b",
      exercise_id: "e",
      mode: "either",
      status: "done",
      scheduled: "2026-12-22",
      sequence: 1,
    },
    {
      id: "3",
      title: "c",
      exercise_id: "e",
      mode: "multiplayer",
      status: "planned",
      scheduled: "2026-12-22",
      sequence: 3,
    },
    {
      id: "4",
      title: "d",
      exercise_id: "e",
      mode: "individual",
      status: "cut",
      scheduled: "2026-12-22",
      sequence: 0,
    },
    {
      id: "5",
      title: "e",
      exercise_id: "e",
      mode: "either",
      status: "planned",
      scheduled: "2026-12-23",
      sequence: 4,
    },
    {
      id: "6",
      title: "f",
      exercise_id: "e",
      mode: "either",
      status: "planned",
      scheduled: null,
      sequence: 5,
    },
  ];
  assert.deepEqual(
    L.planForDay(items, "2026-12-22").map((i) => i.id),
    ["4", "1"],
  );
  assert.deepEqual(
    L.itemsOn(items, "2026-12-22").map((i) => i.id),
    ["4", "1", "3", "2"],
  );
  assert.deepEqual(
    L.itemsOn(items, null).map((i) => i.id),
    ["6"],
  );
  const marks = L.dayMarks(items);
  assert.deepEqual(marks.get("2026-12-22"), { open: 3, done: 1 });
  assert.equal(marks.has("null"), false);
});

test("month grid starts on Monday and drops an empty last week", () => {
  const december = L.monthGrid(2026, 11);
  assert.equal(december.length % 7, 0);
  assert.equal(december[1], "2026-12-01"); // 1 grudnia 2026 to wtorek
  assert.equal(december.filter(Boolean).length, 31);
  const february = L.monthGrid(2027, 1); // 1 lutego 2027 to poniedziałek
  assert.equal(february[0], "2027-02-01");
  assert.equal(february.length, 28);
  assert.equal(L.clock(75), "1:15");
  assert.equal(L.clock(-3), "0:00");
});
