import type { Way } from "./api";

export type Bar = { start: number; usual: number; most: number };

/** When each step starts and ends, in days from the start, if every step takes its usual time. */
export function schedule(steps: Pick<Way["steps"][number], "after" | "days">[]): Bar[] {
  const bars: Bar[] = [];
  for (const { after, days } of steps) {
    const start = Math.max(0, ...after.map((n) => bars[n - 1]?.usual ?? 0));
    bars.push({ start, usual: start + days.typical, most: start + days.high });
  }
  return bars;
}
