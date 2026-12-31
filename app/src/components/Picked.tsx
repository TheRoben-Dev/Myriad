import { useTranslation } from "react-i18next";
import type { Decision, Fact } from "../api";
import { useFactValue } from "../format";
import { SourceOf } from "./Files";

/** Where sources differed: which one is used, and why. The user can change it. */
export function Picked(props: { facts: Fact[]; again: boolean; onChoose: (decision: Decision) => void }) {
  const { t } = useTranslation();
  const show = useFactValue();
  const left = props.facts.filter((f) => f.status === "unused" && f.left_out);
  if (!left.length) return null;
  const from = (fact: Fact) => fact.evidence?.file ?? t(`interview.your_${fact.source}`);
  return (
    <section className="files picked" aria-labelledby="picked">
      <h2 id="picked">{t("picked.title")}</h2>
      <p className="quiet">{t(props.again ? "picked.introAgain" : "picked.intro")}</p>
      <ul>
        {left.map((fact) => {
          const used = props.facts.find((f) => f.number === fact.conflicts_with);
          const doubt = fact.left_out === "unsure" && fact.evidence?.doubt;
          return (
            <li key={fact.number}>
              <span className="name">{(used ?? fact).label}</span>
              {used && <span>{t("picked.used", { value: show(used), from: from(used) })}</span>}
              <span className="quiet">
                {t("picked.not", { value: show(fact), from: from(fact) })}{" "}
                {doubt || t(`picked.why_${fact.left_out}`)}
              </span>
              {fact.evidence && <SourceOf evidence={fact.evidence} brief />}
              {/* The goal's own words are changed in the goal. */}
              <span className="row">
                {used?.source !== "goal" && (
                  <button
                    className="plain"
                    onClick={() => props.onChoose({ number: fact.number, choice: "use" })}
                  >
                    {t("picked.use", { value: show(fact) })}
                  </button>
                )}
                {used && (
                  <button
                    className="plain"
                    onClick={() => props.onChoose({ number: fact.number, choice: "both" })}
                  >
                    {t("picked.both")}
                  </button>
                )}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
