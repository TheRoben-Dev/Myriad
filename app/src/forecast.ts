import type { TFunction } from "i18next";
import type { Forecast } from "./api";
import { factValue, longDate, percent } from "./format";

/** Three to six round numbers that cover the values, for an axis. */
export function axisSteps(low: number, high: number): number[] {
  const span = high - low || Math.abs(high) || 1;
  const rough = span / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((n) => n * power).find((n) => n >= rough)!;
  const first = Math.floor(low / step);
  const last = Math.max(Math.ceil(high / step), first + 1);
  // Counted in whole steps, because 0.1 + 0.2 is not quite 0.3.
  return Array.from({ length: last - first + 1 }, (_, n) => Number(((first + n) * step).toPrecision(12)));
}

/** Three figures are as many as a forecast can stand for. */
const rounded = (value: number) => Number(value.toPrecision(3));

/** Everything the plan page and the exported file say about a forecast. */
export function writeForecast(t: TFunction, language: string, f: Forecast) {
  const value = factValue(t, language);
  const each = t(`forecast.per.${f.period}`);
  const adds = f.each_period === "sum" || f.each_period === "count";
  const unit = adds && f.counts === "level" ? `${f.unit} ${each}` : f.unit;
  const amount = (number: number, short = false) =>
    short
      ? new Intl.NumberFormat(language, { maximumSignificantDigits: 4 }).format(number)
      : value({ value: rounded(number), unit, input: "number" });
  const exact = (number: number) => value({ value: number, unit, input: "number" });
  const period = (start: string) => {
    const day = new Date(`${start}T12:00`);
    if (f.period === "year") return start.slice(0, 4);
    const parts =
      f.period === "month"
        ? ({ month: "short", year: "numeric" } as const)
        : ({ day: "numeric", month: "short", year: "numeric" } as const);
    return new Intl.DateTimeFormat(language, parts).format(day);
  };
  const end = f.ahead[f.ahead.length - 1];
  const until = f.until ? longDate(f.until, language) : "";
  const count = t(`forecast.count.${f.period}`, { count: f.periods });
  const method = (name: string) => t(`forecast.method.${name}`);

  const result: string[] = [];
  // Said first, because the name of the forecast can promise more than it counts.
  if (f.only.length) {
    const groups = f.only.map((name) => t("forecast.quoted", { name }));
    result.push(t("forecast.only", { only: new Intl.ListFormat(language).format(groups) }));
  }
  if (f.rows !== "all") result.push(t(`forecast.rows_${f.rows}`));
  if (end) {
    result.push(
      t(f.counts === "total" ? "forecast.total" : "forecast.level", {
        middle: amount(end.middle), low: amount(end.low), high: amount(end.high), date: until,
      }),
    );
    if (f.aim !== null) {
      result.push(t(`forecast.wanted_${f.direction}`, { aim: exact(f.aim) }));
    }
    if (!f.has_deadline) {
      if (f.aim !== null) result.push(t("forecast.noDeadline", { date: until }));
    } else if (!f.whole_way) result.push(t("forecast.notWholeWay", { date: until }));
    else if (f.aim !== null && !f.chance) result.push(t("forecast.noChance"));
  } else {
    result.push(t(`forecast.none.${f.state}`, { file: f.file, count }));
  }

  const how = [
    t("forecast.from", {
      each: t(`forecast.each.${f.each_period}`), value: f.value_column, date: f.date_column, file: f.file, count,
    }),
  ];
  if (f.so_far !== null) how.push(t("forecast.soFar", { amount: exact(f.so_far) }));
  if (f.method && f.simple_method && f.error !== null && f.simple_error !== null) {
    how.push(t("forecast.tests", { count: f.tests }));
    const best = { method: method(f.method), error: amount(f.error) };
    if (f.method !== f.simple_method) {
      how.push(t("forecast.fitted", { ...best, simple: method(f.simple_method), other: amount(f.simple_error) }));
    } else {
      how.push(t("forecast.simple", best));
      if (f.tried.length) {
        const models = new Intl.ListFormat(language).format(f.tried.map(method));
        how.push(t("forecast.lost", { models }));
      }
    }
    if (f.ranged) how.push(t("forecast.held", { inside: f.inside, ranged: f.ranged }));
    how.push(t("forecast.limits"));
  }
  return {
    amount,
    period,
    result,
    how,
    chance: f.chance && percent(f.chance.low, f.chance.high, language, t("plan.to")),
    chanceOf: f.chance && t(`forecast.chance_${f.direction}`, { aim: exact(f.aim!), date: until }),
    summary: [f.label, ...result].join(". ").replace(/\.\./g, "."),
  };
}
