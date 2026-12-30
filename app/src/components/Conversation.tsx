import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import type { Fact, GivenAnswer } from "../api";
import { AnswerField, useDrafts, type Draft } from "./Answers";
import { Core } from "./Core";

/** Core asks one question at a time. Earlier answers stay in view and can be changed. */
export function Conversation(props: {
  facts: Fact[];
  onDone: (answers: GivenAnswer[]) => void;
  onPlan: (answers: GivenAnswer[]) => void;
}) {
  const { t, i18n } = useTranslation();
  const { facts } = props;
  const { drafts, change, collect } = useDrafts(facts);
  const [reached, setReached] = useState(0); // the furthest question that has been asked
  const [current, setCurrent] = useState(0);
  const last = facts.length - 1;

  const next = (event: FormEvent) => {
    event.preventDefault();
    if (current < reached) return setCurrent(reached);
    if (reached === last) return props.onDone(collect());
    setReached(reached + 1);
    setCurrent(reached + 1);
  };

  const said = (fact: Fact, { value, unknown }: Draft) => {
    if (unknown || !value.trim()) return t("interview.unknown");
    if (fact.input === "number") {
      const number = new Intl.NumberFormat(i18n.language).format(Number(value));
      return [number, fact.unit].filter(Boolean).join(" ");
    }
    if (fact.input === "date") {
      const date = new Intl.DateTimeFormat(i18n.language, { dateStyle: "long" });
      return date.format(new Date(`${value}T12:00`));
    }
    return value;
  };

  return (
    <form className="talk" onSubmit={next}>
      <Core mode="asking" />
      <ol aria-live="polite">
        {facts.slice(0, reached + 1).map((fact, index) => {
          const label = `question-${fact.number}`;
          const draft = drafts[fact.number];
          return (
            <li key={fact.number}>
              <div className={index === current ? "bubble now-asking" : "bubble"}>
                <span id={label} className="label">
                  {fact.label}
                </span>
                {fact.why && (
                  <p id={`${label}-why`} className="quiet">
                    {t("interview.why", { why: fact.why })}
                  </p>
                )}
              </div>
              {index === current ? (
                <div className="reply">
                  <AnswerField
                    fact={fact}
                    draft={draft}
                    label={label}
                    why={fact.why ? `${label}-why` : undefined}
                    autoFocus
                    onChange={(changed) => change(fact.number, changed)}
                  />
                </div>
              ) : (
                <button
                  type="button"
                  className="said"
                  aria-label={t("interview.changeThis", { answer: said(fact, draft) })}
                  onClick={() => setCurrent(index)}
                >
                  {said(fact, draft)}
                </button>
              )}
            </li>
          );
        })}
      </ol>
      <div className="buttons">
        <button className="primary">{t("interview.next")}</button>
        <button type="button" onClick={() => props.onPlan(collect())}>
          {t("project.planNow")}
        </button>
        <span className="quiet count">
          {t("interview.count", { number: current + 1, total: facts.length })}
        </span>
      </div>
    </form>
  );
}
