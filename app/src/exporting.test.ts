import i18next from "i18next";
import { expect, test } from "vitest";
import type { Correction, Forecast, Plan, SavedPlan, Track } from "./api";
import { documentName, planDocument } from "./exporting";
import { axisSteps, writeForecast } from "./forecast";
import en from "./locales/en.json";
import sv from "./locales/sv.json";
import { schedule } from "./planning";
import { writeAdjusted } from "./words";

const range = (low: number, high: number) =>
  ({ low, high, typical: (low + high) / 2, source: "estimate", coverage: 0.8 }) as const;
const step = {
  action: "Buy paint", reason: "It is needed", owner: "you", after: [] as number[], days: range(1, 9),
  cost: range(100, 1000), pays_for: "paint", done_when: "It is at home", assumptions: [],
};
const plan = {
  title: "Room by room", approach: "One at a time.",
  steps: [step, { ...step, action: "Paint", after: [1], dearer: { seller: "Shop A", price: 420, other: "Shop B", other_price: 365 } }],
  total_days: range(7, 28), total_cost: range(200, 2000),
  risks: [{
    description: "Damp walls", cause: "Old house", affects: "You", step: 2, likelihood: "medium", impact: "high",
    warning_sign: "Stains", prevention: "Measure", fallback: "Dry", reversible: "yes",
    lesson: { goal: "Paint the hall", text: "The wall was damp" },
  }],
  side_effects: [], assumptions: ["Free weekends"],
  verdict: { code: "with_changes", choice: null, source: "data", missing: [], change: null,
    reasons: [{ code: "few_reached", values: { reached: 0, total: 6 }, text: null }] },
  summary: "Drying decides.", urgent_safety: null, days_left: null, budget: null, checks: [], options: [], amounts: [],
  understanding: { target: "Paint the kitchen", success: [], constraints: [], options: [], matters: [], reader: 1, deadline: null, currency: "SEK", stakes: [] },
  facts: [{
    number: 1, source: "answer", status: "known", label: "How large is the room?", why: null, input: "number",
    options: [], unit: "m²", value: 12, evidence: null, conflicts_with: null,
  }],
} as unknown as Plan;
const saved: SavedPlan = { version: 2, model_id: "test", created_at: "2026-12-31T10:00:00Z", plan };
const track = {
  version: 2, way: 0, started: "2026-12-01", done: { "1": "2026-12-03" }, title: "", steps: 2, due: false,
  outcome: null, review: null,
} as Track;

for (const [language, texts] of Object.entries({ en, sv })) {
  test(`the whole plan is in the file (${language})`, async () => {
    const i18n = i18next.createInstance();
    await i18n.init({ lng: language, resources: { [language]: { translation: texts } }, interpolation: { escapeValue: false } });
    const file = planDocument(i18n.t, language, saved, 0, track, "paint my kitchen");
    const all = JSON.stringify(file);
    for (const text of ["Paint the kitchen", "paint my kitchen", "1. Buy paint", "2. Paint", "Damp walls", "The wall was damp",
      "Shop B", "Free weekends", "12 m²", "How large is the room?"]) {
      expect(all).toContain(text);
    }
    // Every text is found and filled in.
    expect(all).not.toMatch(/\{\{|undefined|null|NaN|"(plan|track|verdict|learn|exporting)\.\w/);
  });
}

test("the note says how much the total changed, not how much the steps were moved", async () => {
  const i18n = i18next.createInstance();
  await i18n.init({ lng: "en", resources: { en: { translation: en } }, interpolation: { escapeValue: false } });
  const note = (what: "days" | "cost", factor: number, total: number, plain: number | null) => {
    const of = (typical: number) => ({ ...range(1, 9), typical });
    const way = { ...plan, [`total_${what}`]: of(total), [`plain_${what}`]: plain === null ? null : of(plain) };
    return writeAdjusted(i18n.t, "en", way, { what, factor } as Correction).text;
  };
  expect(note("days", 1.35, 13, 10)).toMatch(/^Made 30% longer/);
  expect(note("cost", 0.8, 90, 100)).toMatch(/^Made 10% cheaper/);
  expect(note("days", 1.35, 1, 1)).toMatch(/longer than planned, but that hardly changes the total/);
  expect(note("cost", 1.2, 0, 0)).toMatch(/hardly changes/);
  expect(note("cost", 1.2, 5, null)).toMatch(/^Made 20% more/);
});

test("a file name works on every system", () => {
  expect(documentName('Save 50/50: "now"?')).toBe("Save 50 50 now");
  expect(documentName("...")).toBe("Myriad");
  expect(documentName("x".repeat(300))).toHaveLength(80);
});

test("steps start when the ones before them usually end", () => {
  const days = (typical: number) => ({ ...range(1, 9), typical });
  const bars = schedule([
    { after: [], days: days(2) },
    { after: [1], days: days(5) },
    { after: [1], days: days(1) },
    { after: [2, 3], days: days(3) },
  ]);
  expect(bars.map((b) => [b.start, b.usual])).toEqual([[0, 2], [2, 7], [2, 3], [7, 10]]);
});

const forecast: Forecast = {
  key: "a/b/c/d", label: "Money saved", unit: "SEK", file: "budget.csv", table: "budget", date_column: "month",
  value_column: "saved", only: [], rows: "all", each_period: "sum", counts: "total", period: "month",
  state: "chance", periods: 36, history: [{ start: "2026-11-01", value: 9000 }],
  ahead: [{ start: "2027-01-01", low: 8000, middle: 9871, high: 11000 }], until: "2027-01-31", has_deadline: true, whole_way: true,
  aim: 100000, direction: "at_least", so_far: 5000, chance: { low: 0, middle: 0.01, high: 0.143 },
  method: "lightgbm", error: 812, simple_method: "average", simple_error: 1200, tried: ["lightgbm"], tests: 20,
  inside: 9, ranged: 11,
};

for (const [language, texts] of Object.entries({ en, sv })) {
  test(`a forecast is written in full (${language})`, async () => {
    const i18n = i18next.createInstance();
    await i18n.init({ lng: language, resources: { [language]: { translation: texts } }, interpolation: { escapeValue: false } });
    const write = (f: Partial<Forecast>) => {
      const { result, how, chance, chanceOf } = writeForecast(i18n.t, language, { ...forecast, ...f });
      const all = [...result, ...how, chance, chanceOf].join(" ").replace(/\s/g, " ");
      for (const group of f.only ?? []) expect(result[0]).toContain(group);
      expect(all).not.toMatch(/\{\{|undefined|NaN|forecast\.\w/);
      return all;
    };
    const all = write({});
    // Three figures are as many as a forecast can stand for, and the user's own numbers are exact.
    expect(all).toMatch(/9[, ]870/);
    expect(all).toMatch(/100[, ]000/);
    expect(all).toContain("LightGBM");
    expect(all).toMatch(/0\s?% (to|till) 14\s?%/);
    for (const f of [
      { method: "average", so_far: null, only: ["food", "restaurants"], rows: "out" as const, whole_way: false, chance: null },
      { counts: "level" as const, direction: "at_most" as const, period: "week" as const, chance: null, tests: 1 },
      ...(["too_short", "gaps", "unreliable"] as const).map((state) => ({ state, ahead: [], chance: null, aim: null })),
      ...(["last", "trend", "season", "chronos"] as const).map((method) => ({ method, period: "year" as const })),
    ]) write(f);
    // Nothing is said about a deadline that the user never gave.
    for (const whole_way of [true, false]) {
      const open = write({ has_deadline: false, whole_way, chance: null });
      expect(open).toMatch(/has no deadline|har inget slutdatum/);
      expect(open).not.toMatch(/further away|längre bort|too few numbers|för få siffror/);
    }
    const file = planDocument(i18n.t, language, { ...saved, plan: { ...plan, forecasts: [forecast] } }, 0, null, "");
    expect(JSON.stringify(file)).toContain("Money saved");
  });
}

test("an axis has round numbers around the values", () => {
  expect(axisSteps(0, 58_700)).toEqual([0, 20_000, 40_000, 60_000]);
  expect(axisSteps(79.8, 88.4)).toEqual([77.5, 80, 82.5, 85, 87.5, 90]);
  expect(axisSteps(7, 7)).toEqual([6, 8]);
  expect(axisSteps(-0.3, 0.3)).toEqual([-0.4, -0.2, 0, 0.2, 0.4]);
});
