import { useTranslation } from "react-i18next";
import type { BaseRate, Chance, Driver, Level, Plan, Range, Way } from "../api";
import { money, percent, timeRange } from "../format";
import { WebLink } from "./Files";

const BARS = { low: "▮▯▯", medium: "▮▮▯", high: "▮▮▮" };

/** Three bars and the word, so the level is readable without colour. */
export function LevelText({ value }: { value: Level }) {
  const { t } = useTranslation();
  return (
    <>
      <span aria-hidden="true" className="bars">
        {BARS[value]}
      </span>{" "}
      {t(`plan.level.${value}`)}
    </>
  );
}

/** Writes times and costs the way the user's language does. */
export function useAmounts(currency: string | null) {
  const { t, i18n } = useTranslation();
  const days = (low: number, high = low) => timeRange(low, high, i18n.language, t("plan.to"));
  const cost = (low: number, high = low) => {
    if (high === 0) return t("plan.free");
    const [first, last] = [low, high].map((v) => money(low === high ? v : tidy(v), currency, i18n.language));
    return first === last ? first : `${first} ${t("plan.to")} ${last}`;
  };
  /** One outcome of the simulation. */
  const roughCost = (value: number) => cost(tidy(value));
  return { days, cost, roughCost };
}

/** A simulated 4 873 looks more exact than it is. What the user has said is not touched. */
function tidy(value: number): number {
  if (value < 10) return value;
  const step = 10 ** (Math.floor(Math.log10(value)) - 1);
  return Math.round(value / step) * step;
}

/** A guess is only ever a level. A percentage needs a source. */
export function ChanceText({ chance }: { chance: Chance }) {
  const { t, i18n } = useTranslation();
  if (chance.source !== "estimate") {
    return <>{percent(chance.low, chance.high, i18n.language, t("plan.to"))}</>;
  }
  const { level_low: low, level_high: high } = chance;
  if (low === high) return <LevelText value={low} />;
  return (
    <>
      <span aria-hidden="true" className="bars">
        {BARS[high]}
      </span>{" "}
      {t("plan.levelRange", {
        low: t(`plan.level.${low}`),
        high: t(`plan.level.${high}`).toLowerCase(),
      })}
    </>
  );
}

/** Where a range lies on a scale from nothing to `max`, with the middle outcome and the user's limit.
 * The numbers are always written beside it. */
export function Span({ range, max, limit }: { range: Range; max: number; limit: number | null }) {
  if (max <= 0) return null;
  const at = (value: number) => `${Math.min(100, Math.max(0, (value / max) * 100))}%`;
  return (
    <span className="span" aria-hidden="true">
      <span
        className="reach"
        style={{ left: at(range.low), width: `max(6px, calc(${at(range.high)} - ${at(range.low)}))` }}
      />
      <span className="middle" style={{ left: at(range.typical) }} />
      {/* At the end of the scale, a limit far away would look close. */}
      {limit !== null && limit >= 0 && limit <= max && <span className="limit" style={{ left: at(limit) }} />}
    </span>
  );
}

/** Days until the deadline. When it is today, the rest of the day is left. */
export const daysUntil = (plan: Plan) => (plan.days_left === 0 ? 0.5 : plan.days_left);

/** The scale that all ways share, so that their ranges can be compared. */
export function scales(ways: Way[], plan: Plan) {
  const top = (values: number[], limit: number | null) =>
    // A limit far away would squeeze the ranges into a corner.
    Math.max(...values, limit !== null && limit < 3 * Math.max(...values) ? limit * 1.05 : 0);
  return {
    days: top(ways.map((w) => w.total_days.high), daysUntil(plan)),
    cost: top(ways.map((w) => w.total_cost.high), plan.budget),
  };
}

/** "If you are in a hurry." reads as half a sentence on its own. */
export function bestIf(text: string, t: (key: string, values: { text: string }) => string): string {
  return /^(if|om)\s/i.test(text) ? t("plan.bestIf", { text: text[0].toLowerCase() + text.slice(1) }) : text;
}

/** The ways side by side. Choosing one shows its plan below. */
export function Ways(props: {
  plan: Plan;
  ways: Way[];
  shown: number;
  onShow: (index: number) => void;
}) {
  const { plan, ways, shown, onShow } = props;
  const { t, i18n } = useTranslation();
  const { days, cost } = useAmounts(plan.understanding.currency);
  const max = scales(ways, plan);
  const against = ["unrealistic", "impossible"].includes(plan.verdict.code);
  const reasons = (plan.picked_for ?? []).map((code) => t(`plan.why.${code}`));
  return (
    <>
      <h2>{t("plan.ways")}</h2>
      <p>
        {against
          ? t("plan.against_all", { title: ways[0].title })
          : `${t("plan.why.start", { title: ways[0].title })} ${new Intl.ListFormat(i18n.language).format(reasons)}.`}{" "}
        <span className="quiet">
          {t("plan.waysNote")}{" "}
          {(plan.days_left !== null || plan.budget !== null) && t("plan.waysLimit")}
        </span>
      </p>
      <div className="ways">
        {ways.map((way, index) => (
          <button
            key={index}
            aria-pressed={index === shown}
            className={index === shown ? "way chosen" : "way"}
            onClick={() => onShow(index)}
          >
            <span className="way-title">{way.title}</span>
            {index === 0 && (
              <span className="tag">{t(against ? "plan.closest" : "plan.recommended")}</span>
            )}
            {way.best_if && <span className="best">{bestIf(way.best_if, t)}</span>}
            <span className="measure">
              <span className="quiet">{t("plan.time")}</span>
              {days(way.total_days.low, way.total_days.high)}
              <Span range={way.total_days} max={max.days} limit={daysUntil(plan)} />
            </span>
            <span className="measure">
              <span className="quiet">{t("plan.cost")}</span>
              {cost(way.total_cost.low, way.total_cost.high)}
              <Span range={way.total_cost} max={max.cost} limit={plan.budget} />
            </span>
            {way.chance && (
              <span className="measure">
                <span className="quiet">{t("plan.chance")}</span>
                <span>
                  <ChanceText chance={way.chance} />
                </span>
              </span>
            )}
            <span className="go">{t(index === shown ? "plan.shown" : "plan.show")}</span>
          </button>
        ))}
        {plan.do_nothing && (
          <section className="way nothing">
            <h3 className="way-title">{t("plan.nothing")}</h3>
            <p>{plan.do_nothing}</p>
          </section>
        )}
      </div>
    </>
  );
}

/** What was counted, for whom and when, and how well that fits the user. */
export function RateSource({ rate }: { rate: BaseRate }) {
  const { t } = useTranslation();
  return (
    <>
      <p>
        {rate.what}. {t(`plan.rate.${rate.fit}`)} {rate.difference}
      </p>
      {rate.opposite && <p>{t("plan.rate.opposite")}</p>}
      {rate.quote && <blockquote>{rate.quote}</blockquote>}
      <dl>
        <div>
          <dt>{t("plan.rate.who")}</dt>
          <dd>{rate.population}</dd>
        </div>
        <div>
          <dt>{t("plan.rate.when")}</dt>
          <dd>{rate.period}</dd>
        </div>
        <div>
          <dt>{t("plan.rate.from")}</dt>
          <dd>
            {[rate.name, rate.published].filter(Boolean).join(", ")}{" "}
            {rate.url && <WebLink url={rate.url} />}
          </dd>
        </div>
      </dl>
    </>
  );
}

/** The published share, turned round if the source counts the others. */
export function useShare() {
  const { t, i18n } = useTranslation();
  return ({ low, high, opposite }: BaseRate) =>
    percent(opposite ? 1 - high : low, opposite ? 1 - low : high, i18n.language, t("plan.to"), 1);
}

/** How it goes for others with a goal like this. */
export function Rates({ rates }: { rates: BaseRate[] }) {
  const { t } = useTranslation();
  const share = useShare();
  return (
    <>
      <h2>{t("plan.rates")}</h2>
      <ul className="rates">
        {rates.map((rate) => (
          <li key={`${rate.name} ${rate.what}`}>
            {/* The number stands beside what the source counted, so it is not turned round. */}
            <strong className="share">{share({ ...rate, opposite: false })}</strong>
            <div>
              <h3>{rate.what}</h3>
              <p>
                {t(`plan.rate.${rate.fit}`)} {rate.difference}
              </p>
              <details className="source">
                <summary>
                  {[rate.name, rate.published].filter(Boolean).join(", ")}
                </summary>
                {rate.quote && <blockquote>{rate.quote}</blockquote>}
                <p>
                  {rate.population}. {rate.period}.
                </p>
                {rate.url && <WebLink url={rate.url} />}
              </details>
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}

/** The uncertain things that change the total most. */
export function Drivers({ way, currency }: { way: Way; currency: string | null }) {
  const { t } = useTranslation();
  const { days, roughCost } = useAmounts(currency);
  const write = (d: Driver, value: number) => (d.moves === "cost" ? roughCost : days)(value);
  // Two outcomes that are written the same way tell the user nothing.
  const shown = way.drivers!.filter((d) => ["stops", "late"].includes(d.moves) || write(d, d.low) !== write(d, d.high));
  if (!shown.length) return null;
  return (
    <>
      <h2>{t("plan.drivers")}</h2>
      <p>{t("plan.driversNote")}</p>
      <ul className="drivers">
        {shown.map((d) => {
          const text = d.kind === "risk" ? `risk_${d.moves}` : d.kind;
          return (
            <li key={`${d.kind} ${d.number}`}>
              <h3>
                {d.kind === "risk"
                  ? way.risks[d.number - 1].description
                  : t("plan.driver.step", { number: d.number, text: way.steps[d.number - 1].action })}
              </h3>
              <p>{t(`plan.driver.${text}`, { low: write(d, d.low), high: write(d, d.high) })}</p>
            </li>
          );
        })}
      </ul>
    </>
  );
}
