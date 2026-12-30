import { useTranslation } from "react-i18next";
import type { Level, Plan, Range, SavedPlan } from "../api";
import { Checks, Options, VerdictBox } from "../components/Verdict";
import { money, timeRange } from "../format";

export function PlanView({ saved }: { saved: SavedPlan }) {
  const { t, i18n } = useTranslation();
  const { plan } = saved;
  const { currency, stakes } = plan.understanding;

  const time = (range: Range) => timeRange(range.low, range.high, i18n.language, t("plan.to"));
  const cost = (range: Range) => {
    if (range.high === 0) return t("plan.free");
    const [low, high] = [range.low, range.high].map((v) => money(v, currency, i18n.language));
    return low === high ? low : `${low} ${t("plan.to")} ${high}`;
  };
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

      <dl>
        <div>
          <dt>{t("plan.time")}</dt>
          <dd>
            {time(plan.total_days)}
            <span className="quiet">
              {t(`plan.source_${plan.total_days.source}`)}
              {plan.days_left !== null &&
                ` ${t("plan.daysLeft", { days: number.format(plan.days_left) })}`}
            </span>
          </dd>
        </div>
        <div>
          <dt>{t("plan.cost")}</dt>
          <dd>
            {cost(plan.total_cost)}
            <span className="quiet">
              {plan.total_cost.high > 0 && t(`plan.source_${plan.total_cost.source}`)}
              {plan.budget !== null &&
                ` ${t("plan.budget", { amount: money(plan.budget, currency, i18n.language) })}`}
            </span>
          </dd>
        </div>
      </dl>
      {plan.checks.length > 0 && (
        <>
          <h2>{t("plan.checks")}</h2>
          <Checks checks={plan.checks} facts={plan.facts} />
        </>
      )}

      <h2>{t("plan.steps")}</h2>
      <p>
        <strong>{plan.title}.</strong> {plan.approach}
      </p>
      <ol className="steps">
        {plan.steps.map((step, index) => (
          <li key={index}>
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
          </li>
        ))}
      </ol>
      <p className="quiet">{t("plan.stepsNote")}</p>

      <Risks plan={plan} />

      {plan.side_effects.length > 0 && (
        <>
          <h2>{t("plan.sideEffects")}</h2>
          <ul>
            {plan.side_effects.map((effect) => (
              <li key={effect.description}>
                <strong>{t(`plan.${effect.effect}`)}</strong>{" "}
                {effect.description}
              </li>
            ))}
          </ul>
        </>
      )}
      {plan.assumptions.length > 0 && (
        <>
          <h2>{t("plan.assumptions")}</h2>
          <ul>
            {plan.assumptions.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </>
      )}
    </article>
  );
}

function Risks({ plan }: { plan: Plan }) {
  const { t } = useTranslation();
  // Three bars and the word, so the level is readable without colour.
  const level = (value: Level) => (
    <>
      <span aria-hidden="true" className="bars">
        {{ low: "▮▯▯", medium: "▮▮▯", high: "▮▮▮" }[value]}
      </span>{" "}
      {t(`plan.level.${value}`)}
    </>
  );
  return (
    <>
      <h2>{t("plan.risks")}</h2>
      {plan.understanding.stakes.length > 0 && <p>{t("plan.noEvidence")}</p>}
      <ul className="risks">
        {plan.risks.map((risk, index) => (
          <li key={index}>
            <h3>{risk.description}</h3>
            <details className="likelihood">
              <summary>
                {t("plan.likelihood")}: {level(risk.likelihood)} · {t("plan.estimate")}
              </summary>
              <p>{t("plan.likelihoodNote")}</p>
            </details>
            <p>
              {t("plan.impact")}: {level(risk.impact)} · {t(`plan.reversible.${risk.reversible}`)}
              {risk.step !== null && ` · ${t("plan.inStep", { step: risk.step })}`}
            </p>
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
        ))}
      </ul>
    </>
  );
}
