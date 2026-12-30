import { memo } from "react";

/** A goal as a small world of facets. Its colour shows how the goal is doing, which is always
 * written next to it too. */
export type Tone = "open" | "good" | "bad" | "unclear";
type Point = [number, number, number];

const unit = (p: Point): Point => {
  const size = Math.hypot(...p);
  return [p[0] / size, p[1] / size, p[2] / size];
};
const middle = (a: Point, b: Point) => unit([a[0] + b[0], a[1] + b[1], a[2] + b[2]]);

/** The triangles of a ball that face the viewer, made by splitting an octahedron three times. */
const FACETS = (() => {
  let faces: Point[][] = [];
  for (const x of [1, -1]) for (const y of [1, -1]) for (const z of [1, -1]) {
    faces.push([[x, 0, 0], [0, y, 0], [0, 0, z]]);
  }
  for (let n = 0; n < 3; n += 1) {
    faces = faces.flatMap(([a, b, c]) => {
      const [ab, bc, ca] = [middle(a, b), middle(b, c), middle(c, a)];
      return [[a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]];
    });
  }
  const turn = ([x, y, z]: Point): Point => {
    const [x1, z1] = [x * 0.82 - z * 0.57, x * 0.57 + z * 0.82];
    return [x1, y * 0.88 - z1 * 0.47, y * 0.47 + z1 * 0.88];
  };
  return faces
    .map((face) => face.map(turn))
    .map((face) => ({ face, out: unit([0, 1, 2].map((i) => face[0][i] + face[1][i] + face[2][i]) as Point) }))
    .filter(({ out }) => out[2] > 0)
    .map(({ face, out }, n) => {
      const lit = Math.max(0, -0.5 * out[0] - 0.62 * out[1] + 0.6 * out[2]);
      const rim = (1 - out[2]) ** 2.2;
      const uneven = (((n * 7919) % 97) / 97 - 0.5) * 0.3;
      return {
        points: face.map((p) => `${(p[0] * 46).toFixed(1)},${(p[1] * 46).toFixed(1)}`).join(" "),
        light: Math.min(1, Math.max(0.06, lit * 0.72 + rim * 0.75 + uneven)),
      };
    });
})();

export const Sphere = memo(({ tone, open }: { tone: Tone; open: boolean }) => (
  <svg className={`sphere ${tone}`} viewBox="-100 -100 200 200" aria-hidden="true">
    {open && (
      <g className="frame">
        <circle r="66" />
        {Array.from({ length: 16 }, (_, n) => (
          <g key={n} transform={`rotate(${n * 22.5 + 11.25})`}>
            <path d={n % 2 ? "M0-70V-84" : "M0-70V-96"} />
            <circle cy="-66" r="2.2" className="dot" />
          </g>
        ))}
        <path className="edge" d="M0-88 76.200-44V44L0 88-76.200 44V-44Z" />
        <path className="edge" d="M0-81 70-40.500V40.500L0 81-70 40.500V-40.500Z" opacity="0.5" />
      </g>
    )}
    <circle r="46" className="ball" />
    {FACETS.map(({ points, light }, n) => (
      <polygon key={n} points={points} className="facet" style={{ "--lit": `${Math.round(light * 100)}%` } as object} />
    ))}
    <circle r="46.500" className="rim" />
  </svg>
));
