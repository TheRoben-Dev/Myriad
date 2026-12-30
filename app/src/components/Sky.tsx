import { memo } from "react";

/** The sky behind the app, and the large instrument that turns around Core. Both only decorate. */

/** The same numbers every time, so that the stars stay where they are. */
function numbers(seed: number) {
  let state = seed;
  return () => {
    state = (state * 1664525 + 1013904223) % 4294967296;
    return state / 4294967296;
  };
}

const next = numbers(7);
const STARS = Array.from({ length: 420 }, (_, n) => {
  // Two of three gather along a band from the lower left to the upper right.
  const along = next() * 1600;
  const spread = (next() + next() + next() - 1.5) * 420;
  const [x, y] = n % 3 ? [along, 900 - along * 0.5 + spread] : [along, next() * 1000];
  const size = next() ** 5;
  return { x, y, r: 0.45 + size * 1.5, light: 0.2 + next() * 0.45 + size * 0.3, blue: next() > 0.6 };
});

const LINES = ["M900 1000 1290 240 1600 120", "M1290 240 1010 0", "M1600 640 1180 730 900 1000"];
const NODES = [[1290, 240, 15], [1180, 730, 11], [1010, 62, 8]];

export const Sky = memo(() => (
  <svg className="sky" viewBox="0 0 1600 1000" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <g className="far-lines">
      {LINES.map((d) => (
        <path key={d} d={d} />
      ))}
      <circle cx="1720" cy="420" r="560" strokeDasharray="1 9" strokeLinecap="round" strokeWidth="2" />
      {NODES.map(([x, y, r]) => (
        <g key={x} transform={`translate(${x} ${y})`}>
          <circle r={r} strokeWidth={r / 4} />
          <circle r={r * 1.7} strokeDasharray="2 5" />
        </g>
      ))}
    </g>
    {STARS.map((s, n) => (
      <circle key={n} cx={s.x} cy={s.y} r={s.r} opacity={s.light} className={s.blue ? "star blue" : "star"} />
    ))}
  </svg>
));

const around = (count: number, draw: (index: number) => string, first = 0) =>
  Array.from({ length: count }, (_, n) => (
    <path key={n} transform={`rotate(${first + (n * 360) / count})`} d={draw(n)} />
  ));

// Drawn pointing up, at a distance from the middle.
const spoke = (from: number, to: number, wide: number) =>
  `M0 ${-to}L${wide * 0.12} ${-from - wide * 2.4}Q${wide * 0.2} ${-from - wide} ${wide} ${-from - wide * 0.7}` +
  `Q${wide * 0.25} ${-from - wide * 0.5} 0 ${-from}Q${-wide * 0.25} ${-from - wide * 0.5} ${-wide} ${-from - wide * 0.7}` +
  `Q${-wide * 0.2} ${-from - wide} ${-wide * 0.12} ${-from - wide * 2.4}Z`;
const diamond = (at: number, high: number) =>
  `M0 ${-at - high}L${high * 0.45} ${-at}L0 ${-at + high}L${-high * 0.45} ${-at}Z`;
const triangle = (at: number, size: number, up: boolean) =>
  up
    ? `M0 ${-at - size}L${size} ${-at + size * 0.7}H${-size}Z`
    : `M0 ${-at + size}L${size} ${-at - size * 0.7}H${-size}Z`;
/** A small cube seen from its corner, like Core. */
const cube = (at: number, s: number) =>
  `M0 ${-at - s}L${s * 0.87} ${-at - s / 2}V${-at + s / 2}L0 ${-at + s}L${-s * 0.87} ${-at + s / 2}V${-at - s / 2}Z` +
  `M${-s * 0.87} ${-at - s / 2}L0 ${-at}L${s * 0.87} ${-at - s / 2}M0 ${-at}V${-at + s}`;

export const Astrolabe = memo(() => (
  <svg className="astrolabe" viewBox="-640 -640 1280 1280" aria-hidden="true">
    <g className="ring-line">
      <path d="M0-138 119.500-69V69L0 138-119.500 69V-69Z" />
      <path d="M0-138 119.500-69V69L0 138-119.500 69V-69Z" transform="rotate(30)" />
      <circle r="152" strokeDasharray="1 7" strokeWidth="2" strokeLinecap="round" />
      <circle r="300" />
      <circle r="318" strokeWidth="9" />
      <circle r="342" strokeWidth="3" strokeDasharray="0.1 9" strokeLinecap="round" />
      <circle r="466" strokeWidth="13" />
      <circle r="488" />
      <circle r="600" strokeWidth="4" strokeDasharray="0.1 13" strokeLinecap="round" />
      {around(12, () => cube(404, 24), 15)}
      {around(4, () => "M0-318V-640", 0)}
    </g>
    <g className="ring-fill">
      {around(8, (n) => spoke(168, n % 2 ? 236 : 300, n % 2 ? 13 : 18))}
      {around(24, () => diamond(268, 13), 7.5)}
      {around(12, () => diamond(404, 9))}
      {around(36, () => triangle(530, 11, true), 1.4)}
      {around(36, () => triangle(530, 11, false), 3.9)}
    </g>
  </svg>
));
