import { useTranslation } from "react-i18next";
import type { Correction, OwnRate, Way } from "../api";
import { percent } from "../format";
import { useAmounts } from "./Ways";

/** How the user's own finished goals moved a range, or why they did not. */
export function Corrected({ way, what, currency }: { way: Way; what: Correction["what"]; currency: string | null }) {
  const { t, i18n } = useTranslation();
  const amounts = useAmounts(currency);
  const found = way.corrections?.find((c) => c.what === what);
  if (!found) return null;
  const { factor, state, goals } = found;
  const write = what === "days" ? amounts.days : amounts.roughCost;
  const range = what === "days" ? amounts.days : amounts.cost;
  const plain = what === "days" ? way.plain_days : way.plain_cost;
  const number = new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 1 });
  const by = percent(Math.abs(factor - 1), Math.abs(factor - 1), i18n.language, "");
  return (
    <details className="learned">
      <summary>
        <span className="tag">{t("learn.tag")}</span>{" "}
        {state === "used"
          ? t(`learn.${what}_${factor > 1 ? "up" : "down"}`, { by })
          : t(`learn.${state}`, { count: goals.length })}
      </summary>
      {state === "used" && (
        <>
          {plain && <p>{t("learn.without", { range: range(plain.low, plain.high) })}</p>}
          <p>{t("learn.usual", { usual: number.format(found.usual) })}</p>
          <p>{t("learn.tested", { closer: found.closer, tested: found.tested })}</p>
        </>
      )}
      <ul>
        {goals.map((g) => (
          <li key={g.id}>
            {t("learn.goal", { goal: g.goal, planned: write(g.planned), actual: write(g.actual) })}
          </li>
        ))}
      </ul>
      <p className="quiet">{t("learn.switch")}</p>
    </details>
  );
}

/** The share of similar goals the user has reached, beside the published ones. */
export function Own({ rate }: { rate: OwnRate }) {
  const { t, i18n } = useTranslation();
  return (
    <li>
      <strong className="share">{t("learn.share", { reached: rate.reached, total: rate.total })}</strong>
      <div>
        <h3>
          {t("learn.rate")} <span className="tag">{t("learn.tag")}</span>
        </h3>
        <p>
          {t("learn.between", { range: percent(rate.low, rate.high, i18n.language, t("learn.and")) })}{" "}
          {!rate.enough && t("learn.notEnough")}
        </p>
        <details className="source">
          <summary>{t("learn.which")}</summary>
          <ul>
            {rate.goals.map((goal, index) => (
              <li key={index}>{goal}</li>
            ))}
          </ul>
          <p className="quiet">{t("learn.switch")}</p>
        </details>
      </div>
    </li>
  );
}
