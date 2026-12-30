import { memo } from "react";

/** A goal as a small cube from Core's family, seen from its corner. It fills up as the goal gets
 * further. Its colour is the verdict, which is always written next to it too. */
export type Tone = "open" | "good" | "bad" | "unclear";

const [W, H] = [15.6, 9]; // half the width and height of one cell's top
type Cell = { x: number; y: number; side: 0 | 1 | 2; order: number };

/** Two by two cells on each of the three sides, numbered from the bottom up. */
const CELLS: Cell[] = [];
for (const a of [0, 1]) for (const b of [0, 1]) {
  CELLS.push({ x: (a - b) * W, y: (a + b) * H - 4 * H, side: 0, order: 8 + a * 2 + b });
  CELLS.push({ x: -2 * W + a * W, y: -2 * H + a * H + b * 2 * H, side: 1, order: (1 - b) * 4 + a });
  CELLS.push({ x: a * W, y: -a * H + b * 2 * H, side: 2, order: (1 - b) * 4 + 2 + a });
}
const SHAPES = [
  `M0 0L${W} ${H}L0 ${2 * H}L${-W} ${H}Z`,
  `M0 0L${W} ${H}V${3 * H}L0 ${2 * H}Z`,
  `M0 0L${W} ${-H}V${H}L0 ${2 * H}Z`,
];

export const Emblem = memo(({ tone, filled }: { tone: Tone; filled: number }) => (
  <svg className={`emblem ${tone}`} viewBox="-38 -42 76 84" aria-hidden="true">
    {CELLS.map(({ x, y, side, order }) => (
      <path
        key={`${side}${order}`}
        d={SHAPES[side]}
        transform={`translate(${x} ${y})`}
        style={{ "--n": order } as object}
        className={order < filled ? `cell side${side}` : "cell"}
      />
    ))}
  </svg>
));
