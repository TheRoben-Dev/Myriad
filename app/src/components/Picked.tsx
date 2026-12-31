import { useTranslation } from "react-i18next";
import type { Decision, Fact } from "../api";
import { useFactValue } from "../format";
import { SourceOf } from "./Files";

type Props = { facts: Fact[]; again: boolean; onChoose: (decision: Decision) => void };

/** Where sources differed, and what was left out because it may not fit. The user can change both. */
export function Picked(props: Props) {
  return (
    <>
      <LeftOut {...props} unsure={false} />
      <LeftOut {...props} unsure />
    </>
  );
}

function LeftOut(props: Props & { unsure: boolean }) {
  const { t } = useTranslation();
  const show = useFactValue();
  const left = props.facts.filter(
    (f) => f.status === "unused" && f.left_out && (f.left_out === "unsure") === props.unsure,
  );
  if (!left.length) return null;
  const from = (fact: Fact) => fact.evidence?.file ?? t(`interview.your_${fact.source}`);
  const id = props.unsure ? "unsure" : "picked";
  const intro = props.unsure ? "picked.introUnsure" : "picked.intro";
  return (
    <section className={`files picked ${id}`} aria-labelledby={id}>
      <h2 id={id}>{t(props.unsure ? "picked.titleUnsure" : "picked.title")}</h2>
      <p className="quiet">{t(props.again ? `${intro}Again` : intro)}</p>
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
                    {t(used ? "picked.use" : "picked.useThis", { value: show(fact) })}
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
