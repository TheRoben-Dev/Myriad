/** Memory is counted in powers of 1024 and storage in powers of 1000, as macOS does. */
export function gigabytes(bytes: number, kind: "memory" | "storage", language: string): string {
  const value = bytes / (kind === "memory" ? 1024 ** 3 : 1000 ** 3);
  const digits = value < 10 ? 1 : 0;
  return `${new Intl.NumberFormat(language, { maximumFractionDigits: digits }).format(value)} GB`;
}
