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
