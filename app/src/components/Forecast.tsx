import { useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { Forecast } from "../api";
import { longDate } from "../format";
import { axisSteps, writeForecast } from "../forecast";

const WIDE = 680;
const HIGH = 240;
const LEFT = 76;
const RIGHT = 16;
const TOP = 26;
const BOTTOM = 30;

/** Where the user's own numbers are heading if nothing changes. */
export function Forecasts(props: {
  forecasts: Forecast[];
  /** What the user has left out from the next plan on. */
  leftOut: string[];
  onLeaveOut: (key: string, out: boolean) => Promise<void>;
}) {
  const { t, i18n } = useTranslation();
  return (
    <section className="forecasts">
      <h2>{t("forecast.title")}</h2>
      <p className="quiet">{t("forecast.note")}</p>
      {props.forecasts.map((forecast, index) => {
        const words = writeForecast(t, i18n.language, forecast);
        const out = props.leftOut.includes(forecast.key);
        return (
          <div className="forecast" key={index}>
            <h3>
              {forecast.label} <span className="tag">{t("learn.tag")}</span>
            </h3>
            {words.result.map((text) => (
              <p key={text}>{text}</p>
            ))}
            {words.chance && (
              <p>
                {words.chanceOf}: <strong>{words.chance}</strong>
              </p>
            )}
            {forecast.ahead.length > 0 && <Chart forecast={forecast} />}
            <details>
              <summary>{t("plan.how")}</summary>
              {words.how.map((text) => (
                <p key={text}>{text}</p>
              ))}
            </details>
            {forecast.ahead.length > 0 && <Table forecast={forecast} />}
            <p className="left-out" role="status">
              {out && t("forecast.leftOut")}
            </p>
            <button className="plain" onClick={() => void props.onLeaveOut(forecast.key, !out)}>
              {t(out ? "forecast.takeBack" : "forecast.leaveOut")}
            </button>
          </div>
        );
      })}
    </section>
  );
}

function Table({ forecast }: { forecast: Forecast }) {
  const { t, i18n } = useTranslation();
  const { amount, period } = writeForecast(t, i18n.language, forecast);
  const total = forecast.counts === "total";
  return (
    <details>
      <summary>{t("forecast.table")}</summary>
      <table>
        <thead>
          <tr>
            <th scope="col">{t(`forecast.period.${forecast.period}`)}</th>
            <th scope="col">{t("forecast.middle")}</th>
            <th scope="col">{t("forecast.range")}</th>
          </tr>
        </thead>
        <tbody>
          {forecast.history.map((h) => (
            <tr key={h.start}>
              <th scope="row">{period(h.start)}</th>
              <td>{amount(h.value)}</td>
              <td>{t("forecast.happened")}</td>
            </tr>
          ))}
          {forecast.ahead.map((a) => (
            <tr key={a.start}>
              <th scope="row">{total ? t("forecast.until", { date: period(a.start) }) : period(a.start)}</th>
              <td>{amount(a.middle)}</td>
              <td>{`${amount(a.low)} ${t("plan.to")} ${amount(a.high)}`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

/** What has happened as a solid line, and the forecast as a dashed one inside its range. A total starts today,
 * because what was added up before says nothing about how far it is to the goal. */
function Chart({ forecast }: { forecast: Forecast }) {
  const { t, i18n } = useTranslation();
  const { amount, period, summary } = writeForecast(t, i18n.language, forecast);
  const [at, setAt] = useState<number | null>(null);
  const box = useRef<SVGSVGElement>(null);
  const id = useId();
  const { ahead, aim } = forecast;
  const total = forecast.counts === "total";
  const from = forecast.so_far ?? 0;
  const before = total
    ? [{ start: null, value: from }]
    : forecast.history.map((h) => ({ start: h.start as string | null, value: h.value }));
  const points = [
    ...before.map((h) => ({ start: h.start, low: h.value, middle: h.value, high: h.value })),
    ...ahead,
  ];
  const now = before.length - 1;
  const values = points.flatMap((p) => [p.low, p.high]);
  const [least, most] = [Math.min(...values), Math.max(...values)];
  // An aim far away would press everything else flat. The text says where it is.
  const spread = most - least || Math.abs(most) || 1;
  const near = aim !== null && aim > least - 2 * spread && aim < most + 2 * spread;
  const steps = axisSteps(
    Math.min(least, ...(near ? [aim] : []), ...(total ? [0] : [])),
    Math.max(most, ...(near ? [aim] : [])),
  );
  const [bottom, top] = [steps[0], steps[steps.length - 1]];
  const x = (index: number) => LEFT + (index / (points.length - 1)) * (WIDE - LEFT - RIGHT);
  const y = (value: number) => TOP + (1 - (value - bottom) / (top - bottom || 1)) * (HIGH - TOP - BOTTOM);
  const line = (all: { middle: number }[], first: number) =>
    all.map((p, n) => `${n ? "L" : "M"}${x(first + n).toFixed(1)} ${y(p.middle).toFixed(1)}`).join("");
  const coming = points.slice(now);
  const band =
    coming.map((p, n) => `${n ? "L" : "M"}${x(now + n).toFixed(1)} ${y(p.high).toFixed(1)}`).join("") +
    [...coming.keys()].reverse().map((n) => `L${x(now + n).toFixed(1)} ${y(coming[n].low).toFixed(1)}`).join("") +
    "Z";
  const picked = at === null ? null : points[at];
  const place = (event: React.PointerEvent) => {
    const { left, width } = box.current!.getBoundingClientRect();
    const inside = ((event.clientX - left) / width) * WIDE;
    const index = Math.round(((inside - LEFT) / (WIDE - LEFT - RIGHT)) * (points.length - 1));
    setAt(Math.max(0, Math.min(points.length - 1, index)));
  };
  const nowX = x(now);
  return (
    <div className="chart" onPointerMove={place} onPointerLeave={() => setAt(null)}>
      <svg ref={box} viewBox={`0 0 ${WIDE} ${HIGH}`} role="img" aria-labelledby={id}>
        <title id={id}>{summary}</title>
        {steps.map((value) => (
          <g key={value}>
            <line className="grid" x1={LEFT} x2={WIDE - RIGHT} y1={y(value)} y2={y(value)} />
            <text x={LEFT - 8} y={y(value) + 4} textAnchor="end">
              {amount(value, true)}
            </text>
          </g>
        ))}
        <path className="band" d={band} />
        {near && (
          <>
            <line className="aim" x1={LEFT} x2={WIDE - RIGHT} y1={y(aim)} y2={y(aim)} />
            <text className="aim-name" x={LEFT + 6} y={y(aim) - 6}>
              {t("forecast.aim")}
            </text>
          </>
        )}
        {!total && <line className="now" x1={nowX} x2={nowX} y1={TOP - 8} y2={HIGH - BOTTOM} />}
        <path className="past" d={line(points.slice(0, now + 1), 0)} />
        <path className="coming" d={line(coming, now)} />
        <circle className="end" cx={x(points.length - 1)} cy={y(points[points.length - 1].middle)} r={5} />
        {/* With a total, all of it is the forecast, and the text below the chart says so. */}
        {!total && (
          <text x={nowX > WIDE - 90 ? nowX - 6 : nowX + 6} y={TOP - 12} textAnchor={nowX > WIDE - 90 ? "end" : "start"}>
            {t("forecast.name")}
          </text>
        )}
        <text x={LEFT} y={HIGH - 8}>
          {points[0].start ? period(points[0].start) : t("forecast.today")}
        </text>
        <text x={WIDE - RIGHT} y={HIGH - 8} textAnchor="end">
          {period(points[points.length - 1].start!)}
        </text>
        {picked && (
          <>
            <line className="cross" x1={x(at!)} x2={x(at!)} y1={TOP} y2={HIGH - BOTTOM} />
            <circle className="end" cx={x(at!)} cy={y(picked.middle)} r={4} />
          </>
        )}
      </svg>
      {picked && (
        <div
          className="tip"
          aria-hidden="true"
          style={{ left: `${(x(at!) / WIDE) * 100}%`, translate: at! > points.length / 2 ? "calc(-100% - 10px)" : "10px" }}
        >
          <span className="quiet">{picked.start ? period(picked.start) : t("forecast.today")}</span>
          <strong>{amount(picked.middle)}</strong>
          {at! > now && <span>{`${amount(picked.low)} ${t("plan.to")} ${amount(picked.high)}`}</span>}
        </div>
      )}
      {forecast.until && (
        <p className="quiet">{t("forecast.legend", { date: longDate(forecast.until, i18n.language) })}</p>
      )}
    </div>
  );
}
