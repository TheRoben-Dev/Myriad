import { useState } from "react";
import { useTranslation } from "react-i18next";
import type { Range, Risk, SavedPlan, Track, Way } from "../api";
import { Export } from "../components/Export";
import { Forecasts } from "../components/Forecast";
import { Corrected } from "../components/Learned";
import { Timeline } from "../components/Timeline";
import { Follow, StepMark } from "../components/Track";
import { Checks, Options, VerdictBox } from "../components/Verdict";
import {
  ChanceText, daysUntil, Drivers, LevelText, Rates, RateSource, scales, Span, useAmounts, useShare, Ways,
} from "../components/Ways";
import { planDocument } from "../exporting";
import { money } from "../format";
import { change } from "../motion";

export function PlanView(props: {
  saved: SavedPlan;
  /** In the user's own words. */
  goal: string;
  /** The plan that is followed. It can be another one than the plan on the page. */
  track: Track | null;
  onFollow: (way: number) => void;
  onMark: (step: number, on: string | null) => Promise<void>;
  leftOut: string[];
  onLeaveOut: (key: string, out: boolean) => Promise<void>;
}) {
  const { saved, track } = props;
  const { t, i18n } = useTranslation();
  const { plan } = saved;
  const { currency, stakes } = plan.understanding;

  const amounts = useAmounts(currency);
  const time = (range: Range) => amounts.days(range.low, range.high);
  const cost = (range: Range) => amounts.cost(range.low, range.high);
  const ways: Way[] = [plan, ...(plan.others ?? [])];
  const here = track?.version === saved.version;
  const [shown, setShown] = useState(here ? track.way : 0);
  const way = ways[shown] ?? plan;
  const max = scales([way], plan);
  const followed = here && track.way === shown;
  const marking = followed && !track.outcome;
  const list = new Intl.ListFormat(i18n.language);
  /** The middle outcome says something only when the range was simulated. */
  const middle = (range: Range, write: (value: number) => string) =>
    range.coverage && range.high > range.low
      ? `${t("plan.mostly")}, ${t("plan.about", { amount: write(range.typical) })}. `
      : "";
  const number = new Intl.NumberFormat(i18n.language);

  return (
    <article>
      {stakes.length > 0 && (
        <p className="notice" role="note">
          {t("plan.highStakes", {
            topics: new Intl.ListFormat(i18n.language).format(
              stakes.map((topic) => t(`plan.stakes.${topic}`)),
            ),
          })}
        </p>
      )}
      {plan.urgent_safety && (
        <p className="notice urgent" role="alert">
          <strong>{t("plan.urgent")}</strong> {plan.urgent_safety}
        </p>
      )}

      <VerdictBox
        verdict={plan.verdict}
        currency={currency}
        choosing={plan.options?.length > 0}
      />
      {plan.summary && <p className="summary">{plan.summary}</p>}
      {plan.options?.length > 0 && <Options plan={plan} />}
      {!!plan.forecasts?.length && (
        <Forecasts forecasts={plan.forecasts} leftOut={props.leftOut} onLeaveOut={props.onLeaveOut} />
      )}
      {(!!plan.rates?.length || plan.own_rate) && <Rates rates={plan.rates ?? []} own={plan.own_rate} />}
      {(ways.length > 1 || plan.do_nothing) && (
        <Ways
          plan={plan}
          ways={ways}
          shown={shown}
          onShow={(index) => change(() => setShown(index))}
        />
      )}

      <dl>
        <div>
          <dt>{t("plan.time")}</dt>
          <dd>
            {time(way.total_days)}
            <Span range={way.total_days} max={max.days} limit={daysUntil(plan)} />
            <span className="quiet">
              {middle(way.total_days, amounts.days)}
              {t(`plan.source_${way.total_days.source}`)}
              {plan.days_left !== null &&
                ` ${t(plan.days_left === 0 ? "plan.today" : "plan.daysLeft", { days: number.format(plan.days_left) })}`}
            </span>
            <Corrected way={way} what="days" currency={currency} />
          </dd>
        </div>
        <div>
          <dt>{t("plan.cost")}</dt>
          <dd>
            {cost(way.total_cost)}
            <Span range={way.total_cost} max={max.cost} limit={plan.budget} />
            <span className="quiet">
              {middle(way.total_cost, amounts.roughCost)}
              {way.total_cost.high > 0 && t(`plan.source_${way.total_cost.source}`)}
              {plan.budget !== null &&
                ` ${t("plan.budget", { amount: money(plan.budget, currency, i18n.language) })}`}
            </span>
            <Corrected way={way} what="cost" currency={currency} />
          </dd>
        </div>
        {way.chance && (
          <div>
            <dt>{t("plan.chance")}</dt>
            <dd>
              <ChanceText chance={way.chance} />
              <span className="quiet">
                {t("plan.chanceMeans", {
                  what: list.format(way.chance.counts.map((name) => t(`plan.chanceOf.${name}`))),
                })}
              </span>
            </dd>
          </div>
        )}
      </dl>
      {plan.simulation && (
        <details className="how">
          <summary>{t("plan.how")}</summary>
          <p>{t("plan.howText", { runs: number.format(plan.simulation.runs) })}</p>
          <p>
            {t("plan.howRange")}{" "}
            {way.chance &&
              way.chance.source !== "calculated" &&
              t(way.chance.source === "estimate" ? "plan.howEstimate" : "plan.howRate")}
          </p>
        </details>
      )}
      {!!way.drivers?.length && <Drivers way={way} currency={currency} />}
      {plan.checks.length > 0 && (
        <>
          <h2>{t("plan.checks")}</h2>
          <Checks checks={plan.checks} facts={plan.facts} />
        </>
      )}

      <h2>{t("plan.steps")}</h2>
      <p>
        <strong>{way.title}.</strong> {way.approach}
      </p>
      {!followed && <Follow key={`follow ${shown}`} track={track} onFollow={() => props.onFollow(shown)} />}
      <Timeline key={`${saved.version} ${shown}`} way={way} done={followed ? track.done : undefined} />
      <ol className="steps">
        {way.steps.map((step, index) => (
          <li key={index} className={followed && track.done[index + 1] ? "done" : undefined}>
            <span className="node" aria-hidden="true">
              {index + 1}
            </span>
            <h3>{step.action}</h3>
            <p>{step.reason}</p>
            <p className="quiet">
              {[
                step.owner.charAt(0).toUpperCase() + step.owner.slice(1),
                time(step.days),
                step.pays_for ? `${cost(step.cost)} (${step.pays_for})` : cost(step.cost),
                step.after.length > 0 &&
                  t("plan.after", {
                    count: step.after.length,
                    steps: new Intl.ListFormat(i18n.language).format(step.after.map(String)),
                  }),
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            <p>
              <strong>{t("plan.doneWhen")}</strong> {step.done_when}
            </p>
            {step.assumptions.map((text) => (
              <p key={text} className="quiet">
                {t("plan.assumes")} {text}
              </p>
            ))}
            {step.dearer && (
              <p className="dearer">
                {t("plan.dearer", {
                  seller: step.dearer.seller,
                  price: money(step.dearer.price, currency, i18n.language),
                  other: step.dearer.other,
                  otherPrice: money(step.dearer.other_price, currency, i18n.language),
                })}
              </p>
            )}
            {marking && (
              <StepMark
                number={index + 1}
                on={track.done[index + 1]}
                onMark={(on) => props.onMark(index + 1, on)}
              />
            )}
          </li>
        ))}
      </ol>
      <p className="quiet">{t("plan.stepsNote")}</p>

      <Risks risks={way.risks} stakes={stakes.length > 0} time={time} cost={cost} />

      {way.side_effects.length > 0 && (
        <>
          <h2>{t("plan.sideEffects")}</h2>
          <ul>
            {way.side_effects.map((effect) => (
              <li key={effect.description}>
                <strong>{t(`plan.${effect.effect}`)}</strong>{" "}
                {effect.description}
              </li>
            ))}
          </ul>
        </>
      )}
      {way.assumptions.length > 0 && (
        <>
          <h2>{t("plan.assumptions")}</h2>
          <ul>
            {way.assumptions.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </>
      )}
      <Export key={`export ${shown}`} make={() => planDocument(t, i18n.language, saved, shown, track, props.goal)} />
    </article>
  );
}

function Risks(props: {
  risks: Risk[];
  stakes: boolean;
  time: (range: Range) => string;
  cost: (range: Range) => string;
}) {
  const { t } = useTranslation();
  const { risks, time, cost } = props;
  const share = useShare();
  const published = risks.some((r) => r.effect?.chance.rate);
  return (
    <>
      <h2>{t("plan.risks")}</h2>
      {risks.length === 0 && <p>{t("plan.noRisks")}</p>}
      {props.stakes && risks.length > 0 && <p>{t(published ? "plan.someEvidence" : "plan.noEvidence")}</p>}
      <ul className="risks">
        {risks.map((risk, index) => {
          const { effect } = risk;
          const rate = effect?.chance.rate;
          const same = effect?.same_cause_as;
          return (
            <li key={index}>
              <h3>{risk.description}</h3>
              {risk.lesson && (
                <p className="quiet">
                  <span className="tag">{t("learn.tag")}</span> {t("plan.lesson", risk.lesson)}
                </p>
              )}
              <details className="likelihood">
                <summary>
                  {t("plan.likelihood")}: {rate ? share(rate) : <LevelText value={risk.likelihood} />} ·{" "}
                  {t(rate ? "plan.rate.tag" : "plan.estimate")}
                </summary>
                {rate ? (
                  <>
                    <RateSource rate={rate} />
                    <p>{t("plan.rate.widened")}</p>
                  </>
                ) : (
                  <p>{t("plan.likelihoodNote")}</p>
                )}
              </details>
              <p>
                {t("plan.impact")}: <LevelText value={risk.impact} /> ·{" "}
                {[
                  t(`plan.reversible.${risk.reversible}`),
                  risk.step !== null && t("plan.inStep", { step: risk.step }),
                  effect?.stops && t("plan.effect.stops"),
                  effect?.days && t("plan.effect.days", { amount: time(effect.days) }),
                  effect?.cost && t("plan.effect.cost", { amount: cost(effect.cost) }),
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
              {same && risks[same - 1] && (
                <p className="quiet">
                  {t("plan.effect.same", { risk: risks[same - 1].description })}
                </p>
              )}
              <dl>
                {(["cause", "affects", "warning_sign", "prevention", "fallback"] as const).map(
                  (name) => (
                    <div key={name}>
                      <dt>{t(`plan.risk.${name}`)}</dt>
                      <dd>{risk[name]}</dd>
                    </div>
                  ),
                )}
              </dl>
            </li>
          );
        })}
      </ul>
    </>
  );
}
