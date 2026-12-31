import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import type { Fact, Metric } from "./api";

/** Memory is counted in powers of 1024 and storage in powers of 1000, as macOS does. */
export function gigabytes(bytes: number, kind: "memory" | "storage", language: string): string {
  const value = bytes / (kind === "memory" ? 1024 ** 3 : 1000 ** 3);
  if (value < 0.1) return `${new Intl.NumberFormat(language).format(Math.round(value * 1000))} MB`;
  const digits = value < 10 ? 1 : 0;
  return `${new Intl.NumberFormat(language, { maximumFractionDigits: digits }).format(value)} GB`;
}

export function speed(bytesPerSecond: number, language: string): string {
  const value = bytesPerSecond / 1e6;
  const digits = value < 10 ? 1 : 0;
  return `${new Intl.NumberFormat(language, { maximumFractionDigits: digits }).format(value)} MB/s`;
}

/** Rounded up to whole minutes, or to half hours when it is long. */
export function duration(seconds: number, language: string): string {
  const minutes = Math.max(1, Math.ceil(seconds / 60));
  const long = minutes >= 90;
  return new Intl.NumberFormat(language, {
    style: "unit",
    unit: long ? "hour" : "minute",
    unitDisplay: "long",
  }).format(long ? Math.ceil(minutes / 30) / 2 : minutes);
}

const UNITS = [
  { unit: "minute", days: 1 / 1440, until: 1 / 24 },
  { unit: "hour", days: 1 / 24, until: 1 },
  { unit: "day", days: 1, until: 14 },
  { unit: "week", days: 7, until: 60 },
  { unit: "month", days: 30.44, until: 730 },
  { unit: "year", days: 365.25, until: Infinity },
] as const;

/** `1 to 5 weeks`, or `5 minutes to 4 hours` when the shorter end is too small for that unit. */
export function timeRange(low: number, high: number, language: string, to: string): string {
  const unitFor = (value: number) => UNITS.find((u) => value < u.until)!;
  const count = (value: number, days: number) => Math.max(1, Math.round(value / days));
  const write = (value: number, { unit, days }: (typeof UNITS)[number]) =>
    new Intl.NumberFormat(language, { style: "unit", unit, unitDisplay: "long" }).format(count(value, days));

  const longer = unitFor(high);
  const last = write(high, longer);
  if (low / longer.days < 0.9) return `${write(low, unitFor(low))} ${to} ${last}`;
  const first = count(low, longer.days);
  return first === count(high, longer.days) ? last : `${new Intl.NumberFormat(language).format(first)} ${to} ${last}`;
}

/** The day on this computer, such as `2027-01-31`. */
export function dayText(date: Date): string {
  const two = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
}

/** A day in words. Noon keeps it the same day in every time zone. */
export function longDate(day: string, language: string): string {
  return new Intl.DateTimeFormat(language, { dateStyle: "long" }).format(new Date(`${day}T12:00`));
}

/** `35%`, or `20% to 30%`. Published figures keep one decimal. */
export function percent(low: number, high: number, language: string, to: string, digits = 0): string {
  const format = new Intl.NumberFormat(language, { style: "percent", maximumFractionDigits: digits });
  const [first, last] = [format.format(low), format.format(high)];
  return first === last ? first : `${first} ${to} ${last}`;
}

export function money(value: number, currency: string | null, language: string): string {
  try {
    return new Intl.NumberFormat(language, {
      style: "currency",
      currency: currency ?? "",
      maximumFractionDigits: 0,
    }).format(value);
  } catch {
    // Not a currency code that the system knows.
    return [new Intl.NumberFormat(language).format(Math.round(value)), currency]
      .filter(Boolean)
      .join(" ");
  }
}

/** The month, quarter, half or whole year that ends on this day. */
export function usePeriod() {
  const { t, i18n } = useTranslation();
  return (end: string, span: "month" | "quarter" | "half" | "year"): string => {
    const [year, month] = end.split("-").map(Number);
    if (span === "year") return String(year);
    if (span === "month") {
      const format = new Intl.DateTimeFormat(i18n.language, { month: "long", year: "numeric" });
      return format.format(new Date(`${end}T12:00`));
    }
    return t(`online.span_${span}`, { number: month / (span === "quarter" ? 3 : 6), year });
  };
}

const WEATHER_UNITS = { low: "°C", high: "°C", rain: "mm", wind: "m/s" } as const;

/** Writes a watched number with its unit. */
export function useMeasured() {
  const show = useFactValue();
  return (value: number, { metric, unit }: { metric: Metric; unit: string | null }): string =>
    show({ value, unit: metric === "value" ? unit : WEATHER_UNITS[metric], input: "number" });
}

/** Writes the value of a fact in the user's language, with its unit. */
export function useFactValue() {
  const { t, i18n } = useTranslation();
  return factValue(t, i18n.language);
}

export function factValue(t: TFunction, language: string) {
  return ({ value, unit, input, evidence }: Pick<Fact, "value" | "unit" | "input"> & Partial<Fact>): string => {
    const days = evidence?.online?.days;
    if (days?.length) {
      // Day by day it is long, so that is one level deeper.
      return t("online.weatherShort", {
        low: Math.round(Math.min(...days.map((d) => d.low))),
        high: Math.round(Math.max(...days.map((d) => d.high))),
        wet: days.filter((d) => (d.rain ?? 0) >= 1).length,
        days: days.length,
      });
    }
    if (value === null) return t("interview.notKnown");
    if (typeof value === "number") {
      // `SEK per month` is written `2 100 kr per month`, as people write it.
      const [, currency, period] = unit?.match(/^([A-Z]{3})(?=$|\s|\/)(.*)$/) ?? [];
      // An exchange rate, such as `SEK per USD`, is nothing without its decimals.
      if (currency && / per [A-Z]{3}$/.test(period)) {
        const rate = new Intl.NumberFormat(language, { maximumSignificantDigits: 5 });
        return `${rate.format(value)} ${unit}`;
      }
      // So is a small price, such as `2,41 kr per kWh`.
      if (currency && Math.abs(value) < 100 && !Number.isInteger(value)) {
        const small = { style: "currency", currency, maximumFractionDigits: 2 } as const;
        return new Intl.NumberFormat(language, small).format(value) + period;
      }
      if (currency) return money(value, currency, language) + period;
      const number = new Intl.NumberFormat(language, { maximumFractionDigits: 2 });
      return [number.format(value), unit].filter(Boolean).join(" ");
    }
    if (input !== "date") return value;
    return new Intl.DateTimeFormat(language, { dateStyle: "long" }).format(
      new Date(`${value}T12:00`),
    );
  };
}
