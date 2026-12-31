import type { TFunction } from "i18next";
import type { BaseRate, Correction, Fact, Reason, Way } from "./api";
import { factValue, money, percent, timeRange } from "./format";

// How the numbers of a plan are written, both on the page and in an exported file.

/** Writes times and costs the way the user's language does. */
export function writeAmounts(t: TFunction, language: string, currency: string | null) {
  const days = (low: number, high = low) => timeRange(low, high, language, t("plan.to"));
  const cost = (low: number, high = low) => {
    if (high === 0) return t("plan.free");
    const [first, last] = [low, high].map((v) => money(low === high ? v : tidy(v), currency, language));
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

/** An amount with its unit. Money is written the way the language does. */
export function writeAmount(t: TFunction, language: string) {
  return (value: number, unit: string | null) => {
    if (unit && /^[A-Z]{3}$/.test(unit)) return money(value, unit, language);
    const number = new Intl.NumberFormat(language, {
      maximumFractionDigits: value < 10 ? 1 : 0,
    }).format(value);
    if (unit === "hours" || unit === "days") return `${number} ${t(`plan.unit.${unit}`)}`;
    return [number, unit].filter(Boolean).join(" ");
  };
}

/** A reason in words. The model wrote some of them, and code the others. */
export function reasonText(t: TFunction, language: string, reason: Reason, currency: string | null): string {
  const amount = writeAmount(t, language);
  if (reason.text) return reason.text;
  const { values } = reason;
  if (reason.code === "few_succeed") {
    const share = percent(Number(values.low), Number(values.high), language, t("plan.to"), 1);
    return t("reasons.few_succeed", { share, what: values.what });
  }
  if (reason.code === "few_reached") return t("reasons.few_reached", values);
  const unit = reason.code.startsWith("cost_") || reason.code === "more_money" ? currency : "days";
  const shown = Object.fromEntries(
    Object.entries(values).map(([name, value]) => [
      name,
      typeof value === "number"
        ? amount(value, typeof values.unit === "string" ? values.unit : unit)
        : name === "date"
          ? new Intl.DateTimeFormat(language, { dateStyle: "long" }).format(
              new Date(`${value}T12:00`),
            )
          : value,
    ]),
  );
  return t(`reasons.${reason.code}`, shown);
}

/** A formula with the amounts in place of F1 and F2, and a few words on what each one is. */
export function writeFormula(t: TFunction, language: string, facts: Fact[]) {
  const show = factValue(t, language);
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

/** The published share, turned round if the source counts the others. */
export function writeShare(t: TFunction, language: string, { low, high, opposite }: BaseRate): string {
  return percent(opposite ? 1 - high : low, opposite ? 1 - low : high, language, t("plan.to"), 1);
}

/** Like the backend, which makes no smaller change than this. */
const NOTICEABLE = 0.05;

/** How much the user's history changed the total of this way. That is often less than the steps were moved,
 * because known times and prices, and what risks add, are not. */
export function writeAdjusted(t: TFunction, language: string, way: Way, { what, factor }: Correction) {
  const [total, plain] =
    what === "days" ? [way.total_days, way.plain_days] : [way.total_cost, way.plain_cost];
  const times = !plain ? factor : plain.typical > 0 ? total.typical / plain.typical : 1;
  const change = Math.abs(times - 1);
  const direction = factor > 1 ? "up" : "down";
  const seen = change >= NOTICEABLE;
  const key = `learn.${what}_${direction}${seen ? "" : "_same"}`;
  return { seen, text: t(key, { by: percent(change, change, language, "") }) };
}

/** "If you are in a hurry." reads as half a sentence on its own. */
export function bestIf(text: string, t: (key: string, values: { text: string }) => string): string {
  return /^(if|om)\s/i.test(text) ? t("plan.bestIf", { text: text[0].toLowerCase() + text.slice(1) }) : text;
}
