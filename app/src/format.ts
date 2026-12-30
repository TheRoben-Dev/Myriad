/** Memory is counted in powers of 1024 and storage in powers of 1000, as macOS does. */
export function gigabytes(bytes: number, kind: "memory" | "storage", language: string): string {
  const value = bytes / (kind === "memory" ? 1024 ** 3 : 1000 ** 3);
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

/** `1 to 5 weeks`. The unit follows the longer end, so the range is easy to compare. */
export function timeRange(low: number, high: number, language: string, to: string): string {
  const { unit, days } = UNITS.find((u) => high < u.until)!;
  const [a, b] = [low, high].map((value) => Math.max(1, Math.round(value / days)));
  const last = new Intl.NumberFormat(language, { style: "unit", unit, unitDisplay: "long" });
  return a === b ? last.format(b) : `${new Intl.NumberFormat(language).format(a)} ${to} ${last.format(b)}`;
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
