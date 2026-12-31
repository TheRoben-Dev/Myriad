import type { TFunction } from "i18next";
import type { Fact, Range, SavedPlan, Track, Way } from "./api";
import { factValue, longDate, money, percent } from "./format";
import { writeForecast } from "./forecast";
import { bestIf, reasonText, writeAdjusted, writeAmount, writeAmounts, writeFormula, writeShare } from "./words";

/** One part of an exported file. The backend writes it as Markdown or PDF. */
export type Block =
  | { kind: "heading"; level: 2 | 3; text: string }
  | { kind: "text"; text: string; quiet?: boolean }
  | { kind: "list"; items: string[] }
  | { kind: "rows"; rows: [string, string][] };
export type Document = { title: string; footer: string; blocks: Block[] };

/** The plan as it is shown, in the user's language, with where every number comes from. */
export function planDocument(
  t: TFunction,
  language: string,
  saved: SavedPlan,
  shown: number,
  track: Track | null,
  goal: string,
): Document {
  const { plan } = saved;
  const ways: Way[] = [plan, ...(plan.others ?? [])];
  const way = ways[shown] ?? plan;
  const { currency, stakes, options } = plan.understanding;
  const amounts = writeAmounts(t, language, currency);
  const amount = writeAmount(t, language);
  const formula = writeFormula(t, language, plan.facts);
  const value = factValue(t, language);
  const list = new Intl.ListFormat(language);
  const time = (r: Range) => amounts.days(r.low, r.high);
  const cost = (r: Range) => amounts.cost(r.low, r.high);
  const followed = track?.version === saved.version && track.way === shown ? track : null;

  const blocks: Block[] = [];
  const heading = (text: string, level: 2 | 3 = 2) => blocks.push({ kind: "heading", level, text });
  const text = (words: string | null | undefined | false, quiet = false) =>
    words && blocks.push({ kind: "text", text: words, quiet });
  const items = (all: string[]) => all.length > 0 && blocks.push({ kind: "list", items: all });
  const rows = (all: ([string, string] | false | null | undefined)[]) => {
    const found = all.filter((r): r is [string, string] => !!r && !!r[1]);
    if (found.length) blocks.push({ kind: "rows", rows: found });
  };

  text(goal !== plan.understanding.target && t("project.yourWords", { goal }), true);
  text(
    stakes.length > 0 &&
      t("plan.highStakes", { topics: list.format(stakes.map((s) => t(`plan.stakes.${s}`))) }),
  );
  text(plan.urgent_safety && `${t("plan.urgent")} ${plan.urgent_safety}`);

  const { verdict } = plan;
  heading(
    t(options.length && !verdict.choice ? "verdict.undecided" : `verdict.${verdict.code}`, {
      choice: verdict.choice,
    }),
  );
  items(verdict.reasons.map((r) => reasonText(t, language, r, currency)));
  if (verdict.missing.length) {
    text(`${t("verdict.missing")}:`);
    items(verdict.missing);
  }
  text(
    verdict.change &&
      `${t(options.length ? "verdict.wouldChange" : "verdict.change")}: ${reasonText(t, language, verdict.change, currency)}`,
  );
  text(t(`verdict.source_${verdict.source}`), true);
  text(plan.summary);

  if (plan.options.length) {
    heading(t("plan.compare"));
    for (const { option, good, bad } of plan.options) {
      heading(option, 3);
      rows([
        [t("plan.for"), good.join("\n")],
        [t("plan.against"), bad.join("\n")],
      ]);
    }
    rows(
      (plan.comparisons ?? []).map((c) => [
        `${c.option}, ${c.name}`,
        `${amount(c.value, c.unit)}. ${t(
          `plan.${c.kind === "at_least" ? "target" : "limit"}${c.met ? "Met" : "Missed"}`,
          { wanted: amount(c.wanted, c.unit), gap: amount(Math.abs(c.value - c.wanted), c.unit) },
        )}`,
      ]),
    );
    rows(plan.amounts.map((a) => [a.name, `${amount(a.value, a.unit)} = ${formula(a.formula)}`]));
  }

  if (plan.forecasts?.length) {
    heading(t("forecast.title"));
    text(t("forecast.note"), true);
    for (const forecast of plan.forecasts) {
      const words = writeForecast(t, language, forecast);
      heading(forecast.label, 3);
      text(words.result.join(" "));
      text(words.chance && `${words.chanceOf}: ${words.chance}.`);
      text(words.how.join(" "), true);
    }
  }

  const own = plan.own_rate;
  if (plan.rates?.length || own) {
    heading(t(plan.rates?.length ? "plan.rates" : "plan.ownRates"));
    items([
      ...(own
        ? [
            `${t("learn.rate")}: ${t("learn.share", { reached: own.reached, total: own.total })}. ${t("learn.between", { range: percent(own.low, own.high, language, t("learn.and")) })}`,
          ]
        : []),
      ...(plan.rates ?? []).map((r) =>
        [
          `${r.what}: ${writeShare(t, language, { ...r, opposite: false })}.`,
          `${r.population}, ${r.period}.`,
          t(`plan.rate.${r.fit}`),
          r.difference,
          [r.name, r.published, r.url].filter(Boolean).join(", "),
        ].join(" "),
      ),
    ]);
  }

  if (ways.length > 1 || plan.do_nothing) {
    heading(t("plan.ways"));
    items([
      ...ways.map((w) =>
        [
          `${w.title}:`,
          w.best_if && bestIf(w.best_if, t),
          `${t("plan.time")}: ${time(w.total_days)}. ${t("plan.cost")}: ${cost(w.total_cost)}.`,
        ]
          .filter(Boolean)
          .join(" "),
      ),
      ...(plan.do_nothing ? [`${t("plan.nothing")}: ${plan.do_nothing}`] : []),
    ]);
  }

  if (plan.checks.length) {
    heading(t("plan.checks"));
    rows(
      plan.checks.map((c) => [
        `${c.name}: ${t(c.met ? "plan.enough" : "plan.notEnough")}`,
        `${t("plan.needed", { amount: amount(c.needed, c.unit) })} = ${formula(c.needed_formula)}\n` +
          `${t("plan.available", { amount: amount(c.available, c.unit) })} = ${formula(c.available_formula)}`,
      ]),
    );
  }

  heading(t("plan.steps"));
  text(`${way.title}. ${way.approach}`);
  const chance = way.chance;
  rows([
    [t("plan.time"), `${time(way.total_days)}\n${t(`plan.source_${way.total_days.source}`)}`],
    [
      t("plan.cost"),
      `${cost(way.total_cost)}${way.total_cost.high > 0 ? `\n${t(`plan.source_${way.total_cost.source}`)}` : ""}`,
    ],
    chance && [
      t("plan.chance"),
      chance.source !== "estimate"
        ? percent(chance.low, chance.high, language, t("plan.to"))
        : chance.level_low === chance.level_high
          ? t(`plan.level.${chance.level_low}`)
          : t("plan.levelRange", {
              low: t(`plan.level.${chance.level_low}`),
              high: t(`plan.level.${chance.level_high}`).toLowerCase(),
            }),
    ],
    !!plan.understanding.deadline && [
      t("goal.deadline"),
      longDate(plan.understanding.deadline, language),
    ],
    followed && [
      t("track.title"),
      `${t("track.progress", { done: Object.keys(followed.done).length, steps: followed.steps })}. ${t("track.since", { date: longDate(followed.started, language) })}`,
    ],
  ]);
  for (const c of way.corrections ?? []) {
    if (c.state !== "used") continue;
    text(`${t("learn.tag")}: ${writeAdjusted(t, language, way, c).text}`, true);
  }
  way.steps.forEach((step, index) => {
    const done = followed?.done[index + 1];
    heading(`${index + 1}. ${step.action}`, 3);
    text(step.reason);
    rows([
      !!done && [t("track.doneOn"), longDate(done, language)],
      [t("exporting.who"), step.owner],
      [t("track.time"), time(step.days)],
      [t("exporting.cost"), step.pays_for ? `${cost(step.cost)} (${step.pays_for})` : cost(step.cost)],
      step.after.length > 0 && [
        t("exporting.after"),
        list.format(step.after.map((n) => String(n))),
      ],
      [t("plan.doneWhen").replace(/:$/, ""), step.done_when],
      step.assumptions.length > 0 && [
        t("plan.assumes").replace(/:$/, ""),
        step.assumptions.join("\n"),
      ],
      step.dearer && [
        t("exporting.note"),
        t("plan.dearer", {
          seller: step.dearer.seller,
          price: money(step.dearer.price, currency, language),
          other: step.dearer.other,
          otherPrice: money(step.dearer.other_price, currency, language),
        }),
      ],
    ]);
  });
  text(t("plan.stepsNote"), true);

  heading(t("plan.risks"));
  if (!way.risks.length) text(t("plan.noRisks"));
  for (const risk of way.risks) {
    const rate = risk.effect?.chance.rate;
    heading(risk.description, 3);
    text(risk.lesson && t("plan.lesson", risk.lesson), true);
    rows([
      [
        t("plan.likelihood"),
        rate
          ? `${writeShare(t, language, rate)} (${[rate.name, rate.published, rate.url].filter(Boolean).join(", ")})`
          : `${t(`plan.level.${risk.likelihood}`)} (${t("plan.estimate").toLowerCase()})`,
      ],
      [t("plan.impact"), `${t(`plan.level.${risk.impact}`)}. ${t(`plan.reversible.${risk.reversible}`)}.`],
      ...(["cause", "affects", "warning_sign", "prevention", "fallback"] as const).map(
        (name): [string, string] => [t(`plan.risk.${name}`), risk[name]],
      ),
    ]);
  }

  if (way.side_effects.length) {
    heading(t("plan.sideEffects"));
    items(way.side_effects.map((e) => `${t(`plan.${e.effect}`)} ${e.description}`));
  }
  if (way.assumptions.length) {
    heading(t("plan.assumptions"));
    items(way.assumptions);
  }

  const known = plan.facts.filter((f) => f.status === "known" || f.status === "unknown");
  if (known.length) {
    heading(t("interview.known"));
    const from = ({ evidence, source }: Fact) => {
      if (!evidence) return t(`interview.from_${source}`);
      const day = longDate(evidence.found_at.slice(0, 10), language);
      return [evidence.file, evidence.where, evidence.online?.url, day].filter(Boolean).join(", ");
    };
    rows(known.map((f) => [f.label, `${value(f)}\n${from(f)}`]));
  }

  const outcome = followed?.outcome;
  if (outcome) {
    heading(t("track.form"));
    text(`${t(`track.${options.length ? "chosen" : "result"}.${outcome.result}`)}, ${longDate(outcome.ended, language)}.`);
    const { days, cost: paid } = followed.review ?? {};
    rows([
      days && [
        t("track.time"),
        `${t("track.actual", { actual: amounts.days(Math.max(days.actual, 1)) })}. ${t("track.predicted", { range: time(days.predicted) })}`,
      ],
      paid && [
        t("track.cost"),
        `${t("track.actual", { actual: money(paid.actual, currency, language) })}. ${t("track.predicted", { range: cost(paid.predicted) })}`,
      ],
      [t("track.cameTrue"), outcome.happened.map((n) => way.risks[n - 1]?.description).join("\n")],
      [t("track.surprised"), outcome.surprises.join("\n")],
    ]);
  }

  return {
    title: plan.understanding.target,
    footer: t("exporting.footer", {
      date: longDate(saved.created_at.slice(0, 10), language),
      version: saved.version,
      model: saved.model_id,
    }),
    blocks,
  };
}

/** A name that every system accepts. */
export function documentName(title: string): string {
  const name = title.replace(/[\\/:*?"<>|\p{Cc}]+/gu, " ").replace(/\s+/g, " ").trim();
  return name.slice(0, 80).replace(/[. ]+$/, "") || "Myriad";
}
