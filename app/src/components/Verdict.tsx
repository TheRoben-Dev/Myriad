import { useTranslation } from "react-i18next";
import type { Check, Fact, Plan, Reason, Verdict } from "../api";
import { money, percent, useFactValue } from "../format";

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
  if (reason.code === "few_succeed") {
    const share = percent(Number(values.low), Number(values.high), i18n.language, t("plan.to"), 1);
    return <>{t("reasons.few_succeed", { share, what: values.what })}</>;
  }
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
  const words = useFormula(plan.facts);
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
      {!!plan.comparisons?.length && (
        <>
          <h3 className="amounts">{t("plan.comparisons")}</h3>
          <dl>
            {plan.comparisons.map((c) => {
              const result = c.kind === "at_least" ? "target" : "limit";
              return (
                <div key={`${c.option} ${c.name} ${c.wanted}`}>
                  <dt>{c.option}</dt>
                  <dd>
                    <span className={c.met ? "met" : "missed"}>
                      {t(`plan.${result}${c.met ? "Met" : "Missed"}`, {
                        wanted: amount(c.wanted, c.unit),
                        gap: amount(Math.abs(c.value - c.wanted), c.unit),
                      })}
                    </span>
                    <span className="quiet">
                      {c.name}: {amount(c.value, c.unit)}
                    </span>
                  </dd>
                </div>
              );
            })}
          </dl>
        </>
      )}
      {plan.amounts.length > 0 && (
        <>
          <h3 className="amounts">{t("plan.amounts")}</h3>
          <dl>
            {plan.amounts.map((sum) => (
              <div key={sum.name}>
                <dt>{sum.name}</dt>
                <dd>
                  {amount(sum.value, sum.unit)}
                  <span className="quiet">= {words(sum.formula)}</span>
                </dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </>
  );
}

/** A formula with the amounts in place of F1 and F2, and a few words on what each one is. */
function useFormula(facts: Fact[]) {
  const { t } = useTranslation();
  const show = useFactValue();
  const about = (name: string) => {
    const fact = facts.find((f) => `F${f.number}` === name);
    if (!fact) return name;
    // A whole question is too long to read inside a sum.
    const words = fact.name ?? (fact.source === "answer" ? null : fact.label);
    return words ? `${show(fact)} (${words})` : show(fact);
  };
  return (formula: string) =>
    formula
      .replace(/\s-\s/g, " − ")
      .replace(/\*/g, "×")
      .replace(/\//g, "÷")
      .replace(/F\d+/g, about)
      .replace(/TIME_LEFT/g, t("plan.timeLeft"));
}

/** What is needed against what there is. */
export function Checks({ checks, facts }: { checks: Check[]; facts: Fact[] }) {
  const { t } = useTranslation();
  const amount = useAmount();
  const words = useFormula(facts);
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
