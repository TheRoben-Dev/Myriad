import { useTranslation } from "react-i18next";
import type { Check, Fact, Reason, Verdict } from "../api";
import { money } from "../format";

const MARKS = {
  feasible: "✓",
  with_changes: "△",
  unrealistic: "✕",
  impossible: "✕",
  undetermined: "?",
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

export function VerdictBox({ verdict, currency }: { verdict: Verdict; currency: string | null }) {
  const { t } = useTranslation();
  return (
    <section className={`verdict ${verdict.code}`} aria-labelledby="verdict">
      <h2 id="verdict">
        <span aria-hidden="true">{MARKS[verdict.code]} </span>
        {t(`verdict.${verdict.code}`)}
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
          <h3>{t("verdict.change")}</h3>
          <p>
            <ReasonText reason={verdict.change} currency={currency} />
          </p>
        </>
      )}
      <p className="quiet">{t(`verdict.source_${verdict.source}`)}</p>
    </section>
  );
}

/** The calculation with the user's own words in place of F1 and F2. */
export function Checks({ checks, facts }: { checks: Check[]; facts: Fact[] }) {
  const { t } = useTranslation();
  const amount = useAmount();
  const names = new Map(facts.map((f) => [`F${f.number}`, f.label.replace(/\?$/, "")]));
  const words = (formula: string) =>
    formula
      .replace(/F\d+/g, (name) => `“${names.get(name) ?? name}”`)
      .replace(/TIME_LEFT/g, t("plan.timeLeft"))
      .replace(/\*/g, "×")
      .replace(/\//g, "÷");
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
