import { useEffect, useRef } from "react";
import { Astrolabe } from "./Sky";

/**
 * Core, the mascot: a cube of cells with one missing cell as its eye. Its layers turn while Myriad
 * works, and the light inside shows between them. While planning, possible plans project outward.
 * When it asks something it only hovers. The step is always shown as text too.
 */
export type CoreMode = "still" | "asking" | "thinking" | "planning";

type Vector = [number, number, number];
type Face = { depth: number; centre: Vector; u: Vector; v: Vector; tone: number };

const TURN_SECONDS = 0.62;
const REST_SECONDS = 1.4;
const SOLID = "var(--core)";
const INSIDE = "var(--inside)";
const BACK = "var(--core-edge)";

// Axis, layer and direction. The same turns run backwards afterwards, so the cube is solved again.
const FORWARD: Vector[] = [
  [2, 1, 1], [0, 1, -1], [1, -1, 1], [2, 0, -1], [0, -1, 1], [1, 1, 1], [2, -1, 1], [0, 0, 1],
];
const MOVES: Vector[] = [
  ...FORWARD,
  ...[...FORWARD].reverse().map(([axis, layer, way]): Vector => [axis, layer, -way]),
];
const SOLVED = MOVES.length * TURN_SECONDS;
const LOOP = SOLVED + REST_SECONDS;

const NORMALS: Vector[] = [[0, 0, 1], [1, 0, 0], [0, 1, 0], [0, 0, -1], [-1, 0, 0], [0, -1, 0]];
const TONES = [1, 0.7, 0.42, 0.85, 0.56, 0.3];
const CELLS: Vector[] = [-1, 0, 1].flatMap((x) =>
  [-1, 0, 1].flatMap((y) => [-1, 0, 1].map((z): Vector => [x, y, z])),
);

const ease = (x: number) => {
  const t = Math.min(1, Math.max(0, x));
  return t * t * (3 - 2 * t);
};
const sum = (v: Vector) => v[0] + v[1] + v[2];
const round = (v: Vector) => v.map(Math.round) as Vector;

function rotate(v: Vector, axis: number, angle: number): Vector {
  const [i, j] = [(axis + 1) % 3, (axis + 2) % 3];
  const result: Vector = [...v];
  result[i] = v[i] * Math.cos(angle) - v[j] * Math.sin(angle);
  result[j] = v[i] * Math.sin(angle) + v[j] * Math.cos(angle);
  return result;
}

/** The visible faces at a point in the loop, furthest away first. */
function faces(time: number): Face[] {
  const current = Math.min(MOVES.length, Math.floor(time / TURN_SECONDS));
  const part = ease((time - current * TURN_SECONDS) / (TURN_SECONDS * 0.86));
  const result: Face[] = [];
  for (const home of CELLS) {
    if (!home.some(Boolean)) continue;
    let place = home;
    let axes: Vector[] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
    MOVES.slice(0, current + 1).forEach(([axis, layer, way], index) => {
      if (Math.round(place[axis]) !== layer) return;
      const done = index < current;
      const angle = way * (Math.PI / 2) * (done ? 1 : part);
      place = rotate(place, axis, angle);
      axes = axes.map((a) => rotate(a, axis, angle));
      if (done) {
        place = round(place);
        axes = axes.map(round);
      }
    });
    NORMALS.forEach((normal, side) => {
      const out = [0, 1, 2].map(
        (i) => normal[0] * axes[0][i] + normal[1] * axes[1][i] + normal[2] * axes[2][i],
      ) as Vector;
      if (sum(out) < 0.02) return; // turned away from the viewer
      const outside = home[0] * normal[0] + home[1] * normal[1] + home[2] * normal[2] === 1;
      const eye = home[0] === 1 && !home[1] && !home[2] && side === 1;
      result.push({
        depth: sum(place) + sum(out) / 2,
        centre: place.map((x, i) => x + out[i] / 2) as Vector,
        u: side % 3 === 1 ? axes[1] : axes[0],
        v: side % 3 === 0 ? axes[1] : axes[2],
        tone: outside && !eye ? TONES[side] : 0,
      });
    });
  }
  return result.sort((a, b) => a.depth - b.depth);
}

function cube(x: number, y: number, size: number, time: number, outline: boolean, opacity: number) {
  const corners = (face: Face, edge: number) =>
    [[-edge, -edge], [edge, -edge], [edge, edge], [-edge, edge]]
      .map(([a, b]) => {
        const p = face.centre.map((c, i) => c + face.u[i] * a + face.v[i] * b);
        const left = x + (p[0] - p[1]) * 0.866 * size;
        const top = y + ((p[0] + p[1]) / 2 - p[2]) * size;
        return `${left.toFixed(1)},${top.toFixed(1)}`;
      })
      .join(" ");
  const drawn = faces(time).map((face) => {
    if (outline) {
      return face.tone
        ? `<polygon points="${corners(face, 0.43)}" fill="none" stroke="${SOLID}"/>`
        : "";
    }
    return (
      `<polygon points="${corners(face, 0.505)}" fill="${BACK}"/>` +
      (face.tone
        ? `<polygon points="${corners(face, 0.455)}" fill="${SOLID}" opacity="${face.tone}"/>`
        : `<polygon points="${corners(face, 0.505)}" fill="${INSIDE}" opacity="0.92"/>`)
    );
  });
  return `<g opacity="${opacity.toFixed(2)}">${drawn.join("")}</g>`;
}

/** Two thin orbits. The far half is drawn before the cube and the near half after it. */
function orbits(x: number, y: number, seconds: number, near: boolean): string {
  return [[94, 30, -18, 11], [84, 40, 28, -15]]
    .map(([wide, high, tilt, period]) => {
      const angle = (seconds / period) * 2 * Math.PI + tilt;
      const [px, py] = [Math.cos(angle) * wide, Math.sin(angle) * high];
      const arc = `<path d="M${-wide} 0A${wide} ${high} 0 0 ${near ? 0 : 1} ${wide} 0" class="orbit"/>`;
      const body = py > 0 === near ? `<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="2.4" class="body"/>` : "";
      return `<g transform="translate(${x} ${y}) rotate(${tilt})">${arc}${body}</g>`;
    })
    .join("");
}

function picture(mode: CoreMode, seconds: number): string {
  if (mode === "still" || mode === "asking") {
    const y = 105 + (mode === "asking" ? Math.sin(seconds * 1.1) * 2.5 : 0);
    return (
      orbits(100, 105, seconds, false) + cube(100, y, 20, SOLVED, false, 1) + orbits(100, 105, seconds, true)
    );
  }
  const bob = Math.sin(seconds * 1.3) * 1.5;
  let plans = "";
  if (mode === "planning") {
    const time = seconds % 7;
    const fade = 1 - ease(time - 6);
    [[232, 48], [256, 105], [232, 162]].forEach(([x, y], index) => {
      const near = ease(time - 0.3 - index * 0.45) * fade;
      const far = ease(time - 1.3 - index * 0.45) * fade;
      if (near > 0.02) {
        plans += cube(x - (1 - near) * 70, y + (1 - near) * (105 - y), 9, SOLVED, true, near * 0.9);
      }
      if (far > 0.02) {
        plans += cube(x + 82 - (1 - far) * 60, y + (y - 105) * 0.12, 6, SOLVED, true, far * 0.5);
      }
    });
  }
  return (
    orbits(100, 105, seconds, false) +
    plans +
    cube(100, 105 + bob, 20, seconds % LOOP, false, 1) +
    orbits(100, 105, seconds, true)
  );
}

export function Core({ mode }: { mode: CoreMode }) {
  const svg = useRef<SVGSVGElement>(null);

  useEffect(() => {
    const element = svg.current;
    if (!element) return;
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)");
    let frame = 0;
    let start = 0;
    let odd = false;
    const draw = (now: number) => {
      start ||= now;
      // Hovering is slow, so every second frame is enough and spares the graphics chip.
      odd = !odd;
      if (mode !== "asking" || odd) element.innerHTML = picture(mode, (now - start) / 1000);
      frame = requestAnimationFrame(draw);
    };
    const restart = () => {
      cancelAnimationFrame(frame);
      element.innerHTML = picture("still", 0);
      if (mode !== "still" && !calm.matches) frame = requestAnimationFrame(draw);
    };
    restart();
    calm.addEventListener("change", restart);
    return () => {
      cancelAnimationFrame(frame);
      calm.removeEventListener("change", restart);
    };
  }, [mode]);

  // The wide drawing makes room for the projected plans.
  return (
    <div className={`core ${mode}`}>
      {(mode === "asking" || mode === "still") && <Astrolabe />}
      <svg
        ref={svg}
        viewBox={mode === "planning" ? "0 0 360 210" : "0 25 200 160"}
        aria-hidden="true"
      />
    </div>
  );
}
