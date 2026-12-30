import { useTranslation } from "react-i18next";
import type { Check, Fact, Plan, Reason, Verdict } from "../api";
import { money } from "../format";

const MARKS = {
  feasible: "✓",
  with_changes: "△",
  unrealistic: "✕",
  impossible: "✕",
  undetermined: "?",
  recommended: "✦",
};

/** An amount with its unit. Money is written the way the language does. */
function useAmount() {
  const { t, i18n } = useTranslation();
  return (value: number, unit: string | null) => {
    if (unit && /^[A-Z]{3}$/.test(unit)) return money(value, unit, i18n.language);
    const number = new Intl.NumberFormat(i18n.language, {
      maximumFractionDigits: value < 10 ? 1 : 0,
    }).format(value);
    if (unit === "hours" || unit === "days") return `${number} ${t(`plan.unit.${unit}`)}`;
    return [number, unit].filter(Boolean).join(" ");
  };
}

function ReasonText({ reason, currency }: { reason: Reason; currency: string | null }) {
  const { t, i18n } = useTranslation();
  const amount = useAmount();
  if (reason.text) return <>{reason.text}</>;
  const { values } = reason;
  const unit = reason.code.startsWith("cost_") || reason.code === "more_money" ? currency : "days";
  const shown = Object.fromEntries(
    Object.entries(values).map(([name, value]) => [
      name,
      typeof value === "number"
        ? amount(value, typeof values.unit === "string" ? values.unit : unit)
        : name === "date"
          ? new Intl.DateTimeFormat(i18n.language, { dateStyle: "long" }).format(
              new Date(`${value}T12:00`),
            )
          : value,
    ]),
  );
  return <>{t(`reasons.${reason.code}`, shown)}</>;
}

export function VerdictBox(props: {
  verdict: Verdict;
  currency: string | null;
  /** The goal is to choose, so there is no goal to reach. */
  choosing?: boolean;
}) {
  const { verdict, currency, choosing } = props;
  const { t } = useTranslation();
  return (
    <section className={`verdict ${verdict.code}`} aria-labelledby="verdict">
      <h2 id="verdict">
        <span aria-hidden="true">{MARKS[verdict.code]} </span>
        {t(choosing && !verdict.choice ? "verdict.undecided" : `verdict.${verdict.code}`, {
          choice: verdict.choice,
        })}
      </h2>
      <ul>
        {verdict.reasons.map((reason, index) => (
          <li key={index}>
            <ReasonText reason={reason} currency={currency} />
          </li>
        ))}
      </ul>
      {verdict.missing.length > 0 && (
        <>
          <h3>{t("verdict.missing")}</h3>
          <ul>
            {verdict.missing.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </>
      )}
      {verdict.change && (
        <>
          <h3>{t(choosing ? "verdict.wouldChange" : "verdict.change")}</h3>
          <p>
            <ReasonText reason={verdict.change} currency={currency} />
          </p>
        </>
      )}
      <p className="quiet">{t(`verdict.source_${verdict.source}`)}</p>
    </section>
  );
}

/** Each option with what speaks for and against it, and sums that code has calculated. */
export function Options({ plan }: { plan: Plan }) {
  const { t } = useTranslation();
  const amount = useAmount();
  const list = (title: string, texts: string[]) =>
    texts.length > 0 && (
      <>
        <h4>{title}</h4>
        <ul>
          {texts.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      </>
    );
  return (
    <>
      <h2>{t("plan.compare")}</h2>
      <div className="options">
        {plan.options.map(({ option, good, bad }) => (
          <section key={option} className={option === plan.verdict.choice ? "chosen" : undefined}>
            <h3>{option}</h3>
            {option === plan.verdict.choice && <p className="tag">{t("plan.recommended")}</p>}
            {list(t("plan.for"), good)}
            {list(t("plan.against"), bad)}
          </section>
        ))}
      </div>
      {plan.amounts.length > 0 && (
        <>
          <h3 className="amounts">{t("plan.amounts")}</h3>
          <dl>
            {plan.amounts.map((sum) => (
              <div key={sum.name}>
                <dt>{sum.name}</dt>
                <dd>
                  {amount(sum.value, sum.unit)}
                  <span className="quiet">= {inWords(sum.formula, plan.facts, t)}</span>
                </dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </>
  );
}

/** A formula with the user's own words in place of F1 and F2. */
function inWords(formula: string, facts: Fact[], t: (key: string) => string) {
  const names = new Map(facts.map((f) => [`F${f.number}`, f.label.replace(/\?$/, "")]));
  return formula
    .replace(/F\d+/g, (name) => `“${names.get(name) ?? name}”`)
    .replace(/TIME_LEFT/g, t("plan.timeLeft"))
    .replace(/\*/g, "×")
    .replace(/\//g, "÷");
}

/** What is needed against what there is. */
export function Checks({ checks, facts }: { checks: Check[]; facts: Fact[] }) {
  const { t } = useTranslation();
  const amount = useAmount();
  const words = (formula: string) => inWords(formula, facts, t);
  return (
    <ul className="checks">
      {checks.map((check, index) => (
        <li key={index}>
          <strong>
            {check.name}: {t(check.met ? "plan.enough" : "plan.notEnough")}
          </strong>
          <p>
            {t("plan.needed", { amount: amount(check.needed, check.unit) })}
            <span className="quiet"> = {words(check.needed_formula)}</span>
          </p>
          <p>
            {t("plan.available", { amount: amount(check.available, check.unit) })}
            <span className="quiet"> = {words(check.available_formula)}</span>
          </p>
        </li>
      ))}
    </ul>
  );
}
