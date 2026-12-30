import { expect, test } from "vitest";
import { gigabytes } from "./format";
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
