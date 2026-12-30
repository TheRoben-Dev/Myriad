import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import type { Decision, Fact, GivenAnswer } from "../api";
import { useFactValue } from "../format";
import { change } from "../motion";
import { AnswerField, useDrafts, type Draft } from "./Answers";
import { Core } from "./Core";
import { isOld, SourceOf } from "./Files";

export type Said = { answers: GivenAnswer[]; decisions: Decision[] };

/** Core asks one thing at a time: first about what it found in files, then what is still missing.
 * Earlier answers stay in view and can be changed. */
export function Conversation(props: {
  facts: Fact[];
  /** All facts, to show what something in a file disagrees with. */
  all: Fact[];
  onFiles: () => Promise<string>;
  onDone: (said: Said) => void;
  onPlan: (said: Said) => void;
}) {
  const { t, i18n } = useTranslation();
  const show = useFactValue();
  const { facts } = props;
  const { drafts, change: write, collect: collectAnswers } = useDrafts(
    // What was found is not the user's answer yet.
    facts.map((f) => (f.status === "unsure" ? { ...f, value: null } : f)),
  );
  const collect = (): Said => {
    const found = facts.filter((f) => f.status === "unsure");
    return {
      answers: collectAnswers().filter((a) => !found.some((f) => f.number === a.number)),
      decisions: found
        .filter((f) => drafts[f.number].value)
        .map((f) => ({ number: f.number, choice: drafts[f.number].value as Decision["choice"] })),
    };
  };

  /** The choices for something found in a file. */
  const choices = (fact: Fact): [Decision["choice"], string][] => {
    const other = props.all.find((f) => f.number === fact.conflicts_with);
    if (!other) return [["use", t("interview.use")], ["skip", t(fact.why ? "interview.askMe" : "interview.skip")]];
    const file = fact.evidence?.file;
    const use = t("interview.useThis", { value: show(fact), file });
    const keep = t("interview.keepOther", { value: show(other), other: sourceName(other) });
    return [
      // The goal's own words would still say something else.
      ...(other.source === "goal" ? [] : [["use", use] as [Decision["choice"], string]]),
      ["skip", keep],
      ["both", t("interview.both")],
    ];
  };
  const sourceName = (fact: Fact) => t(`interview.your_${fact.source}`, { file: fact.evidence?.file });
  const [reached, setReached] = useState(0); // the furthest question that has been asked
  const [current, setCurrent] = useState(0);
  const last = facts.length - 1;

  const next = (event: FormEvent) => {
    event.preventDefault();
    if (current < reached) return change(() => setCurrent(reached));
    if (reached === last) return props.onDone(collect());
    change(() => {
      setReached(reached + 1);
      setCurrent(reached + 1);
    });
  };

  const said = (fact: Fact, { value, unknown }: Draft) => {
    if (fact.status === "unsure") return choices(fact).find(([c]) => c === value)?.[1] ?? "";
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
            <li key={fact.number} style={{ viewTransitionName: `question-${fact.number}` }}>
              <div className={index === current ? "bubble now-asking" : "bubble"}>
                {fact.status === "unsure" ? (
                  <Found
                    fact={fact}
                    label={label}
                    current={index === current}
                    other={props.all.find((f) => f.number === fact.conflicts_with)}
                    sourceName={sourceName}
                  />
                ) : (
                  <>
                    <span id={label} className="label">
                      {fact.label}
                    </span>
                    {fact.why && (
                      <p id={`${label}-why`} className="quiet">
                        {t("interview.why", { why: fact.why })}
                      </p>
                    )}
                  </>
                )}
              </div>
              {index === current ? (
                <div className="reply">
                  {fact.status === "unsure" ? (
                    <div role="radiogroup" aria-labelledby={label}>
                      {choices(fact).map(([choice, text], n) => (
                        <label key={choice} className="option">
                          <input
                            type="radio"
                            name={`answer-${fact.number}`}
                            required
                            autoFocus={n === 0}
                            checked={draft.value === choice}
                            onChange={() => write(fact.number, { value: choice, unknown: false })}
                          />
                          {text}
                        </label>
                      ))}
                    </div>
                  ) : (
                    <AnswerField
                      fact={fact}
                      draft={draft}
                      label={label}
                      why={fact.why ? `${label}-why` : undefined}
                      autoFocus
                      onFiles={props.onFiles}
                      onChange={(changed) => write(fact.number, changed)}
                    />
                  )}
                </div>
              ) : (
                <button
                  type="button"
                  className="said"
                  aria-label={t("interview.changeThis", { answer: said(fact, draft) })}
                  onClick={() => change(() => setCurrent(index))}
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

/** What was found in a file, or how it differs from what is known. */
function Found(props: {
  fact: Fact;
  other?: Fact;
  label: string;
  current: boolean;
  sourceName: (fact: Fact) => string;
}) {
  const { t } = useTranslation();
  const show = useFactValue();
  const { fact, other, current } = props;
  const { evidence } = fact;
  const file = evidence?.file;
  const online = evidence?.online;
  return (
    <>
      <p className="quiet">{other ? t("interview.differs") : t(online ? "interview.foundOnline" : "interview.found", { file })}</p>
      <p className="found-label">{fact.label}</p>
      {other ? (
        <dl className="both">
          <div>
            <dt>{t(online ? "interview.onSite" : "interview.inFile", { file })}</dt>
            <dd className="found-value">{show(fact)}</dd>
          </div>
          <div>
            <dt>{t("interview.inOther", { other: props.sourceName(other) })}</dt>
            <dd className="found-value">{show(other)}</dd>
          </div>
        </dl>
      ) : (
        <p className="found-value">{show(fact)}</p>
      )}
      {current && evidence?.quote && <p>{t(online ? "interview.siteSays" : "interview.says", { quote: evidence.quote })}</p>}
      {current && evidence?.sql && <p>{evidence.how ?? t("interview.calculated")}</p>}
      {current && !other && (
        <p className="quiet">
          {evidence?.doubt
            ? t("interview.because", { doubt: evidence.doubt })
            : t(online ? (isOld(evidence) ? "interview.old" : "interview.unsureOnline") : "interview.unsure")}
        </p>
      )}
      {current && other?.source === "goal" && (
        <p className="quiet">{t("interview.goalFixed", { value: show(fact) })}</p>
      )}
      <span id={props.label} className="label">
        {t(other ? "interview.which" : "interview.useIt")}
      </span>
      {current && evidence && <SourceOf evidence={evidence} brief />}
    </>
  );
}
