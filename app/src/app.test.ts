import { expect, test } from "vitest";
import { bestIf } from "./components/Ways";
import { gigabytes, money, percent, timeRange } from "./format";
import { pickLanguage } from "./i18n";
import en from "./locales/en.json";
import sv from "./locales/sv.json";

function keys(value: object, prefix = ""): string[] {
  return Object.entries(value).flatMap(([k, v]) =>
    typeof v === "string" ? [prefix + k] : keys(v, `${prefix}${k}.`),
  );
}

function slots(value: unknown): string[] {
  return (JSON.stringify(value).match(/\{\{\w+\}\}/g) ?? []).sort();
}

test("both languages have the same texts and variables", () => {
  expect(keys(sv).sort()).toEqual(keys(en).sort());
  expect(slots(sv)).toEqual(slots(en));
});

test("language follows the setting, then the system", () => {
  expect(pickLanguage("sv", ["en-US"])).toBe("sv");
  expect(pickLanguage("system", ["de-DE", "sv-SE", "en"])).toBe("sv");
  expect(pickLanguage("system", ["de-DE"])).toBe("en");
});

test("sizes use the units people see on a Mac", () => {
  expect(gigabytes(34359738368, "memory", "en")).toBe("32 GB");
  expect(gigabytes(99_400_000_000, "storage", "en")).toBe("99 GB");
  expect(gigabytes(7_840_000_000, "storage", "sv")).toBe("7,8 GB");
});

test("time ranges share a unit when both ends fit it", () => {
  expect(timeRange(7, 35, "en", "to")).toBe("1 to 5 weeks");
  expect(timeRange(30, 180, "sv", "till")).toBe("1 till 6 månader");
  expect(timeRange(0.001, 0.04, "en", "to")).toBe("1 to 58 minutes");
  expect(timeRange(1, 1, "en", "to")).toBe("1 day");
  expect(timeRange(0.004, 0.16, "en", "to")).toBe("6 minutes to 4 hours");
  expect(timeRange(2, 60, "sv", "till")).toBe("2 dygn till 2 månader");
});

test("when a plan suits best is a whole sentence", () => {
  const t = (_: string, { text }: { text: string }) => `Best ${text}`;
  expect(bestIf("If you are in a hurry.", t)).toBe("Best if you are in a hurry.");
  expect(bestIf("Om du har bråttom.", t)).toBe("Best om du har bråttom.");
  expect(bestIf("You are in a hurry.", t)).toBe("You are in a hurry.");
});

test("money works without a known currency", () => {
  expect(money(1000, "SEK", "sv").replace(/\s/g, " ")).toBe("1 000 kr");
  expect(money(1000, null, "en")).toBe("1,000");
  expect(money(1000, "??", "en")).toBe("1,000 ??");
});

test("shares are written as the language does", () => {
  expect(percent(0.2, 0.304, "en", "to")).toBe("20% to 30%");
  expect(percent(0.088, 0.088, "sv", "till", 1).replace(/\s/g, " ")).toBe("8,8 %");
});
