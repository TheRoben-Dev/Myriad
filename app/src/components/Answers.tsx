import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { Fact, GivenAnswer } from "../api";

export type Draft = { value: string; unknown: boolean };

const draftOf = (f: Fact): Draft => ({
  value: String(f.value ?? ""),
  unknown: f.status === "unknown",
});

/** What the user has typed so far, and the changed answers in the form the backend wants. */
export function useDrafts(facts: Fact[]) {
  const [drafts, setDrafts] = useState<Record<number, Draft>>(() =>
    Object.fromEntries(facts.map((f) => [f.number, draftOf(f)])),
  );
  const change = (number: number, draft: Draft) => setDrafts((all) => ({ ...all, [number]: draft }));
  const collect = (): GivenAnswer[] =>
    facts
      .map(({ number, input }) => {
        const { value, unknown } = drafts[number];
        const given = unknown || !value.trim() ? null : input === "number" ? Number(value) : value;
        return { number, value: given };
      })
      // Unchanged ones are left out, so they cannot overwrite a number that follows the goal.
      .filter(({ value }, i) => facts[i].status === "asked" || value !== facts[i].value);
  return { drafts, change, collect };
}

/** An input that suits the question, and "I don't know". The question itself has the id `label`. */
export function AnswerField(props: {
  fact: Fact;
  draft: Draft;
  label: string;
  why?: string;
  autoFocus?: boolean;
  /** Lets the user choose files, and returns their names. */
  onFiles?: () => Promise<string>;
  onChange: (draft: Draft) => void;
}) {
  const { t } = useTranslation();
  const { fact, draft, onChange } = props;
  const id = `answer-${fact.number}`;
  if (fact.input === "choice") {
    const options = [
      ...fact.options.map((option) => ({ option, text: option })),
      { option: null, text: t("interview.unknown") },
    ];
    return (
      <div role="radiogroup" aria-labelledby={props.label} aria-describedby={props.why}>
        {options.map(({ option, text }, index) => (
          <label key={text} className="option">
            <input
              type="radio"
              name={id}
              autoFocus={props.autoFocus && index === 0}
              checked={option === null ? draft.unknown : !draft.unknown && draft.value === option}
              onChange={() => onChange({ value: option ?? "", unknown: option === null })}
            />
            {text}
          </label>
        ))}
      </div>
    );
  }
  const field = {
    id,
    value: draft.unknown ? "" : draft.value,
    autoFocus: props.autoFocus,
    "aria-labelledby": props.label,
    "aria-describedby": props.why,
  };
  const type = (value: string) => onChange({ value, unknown: false });
  return (
    <>
      {fact.input === "file" && props.onFiles ? (
        <span className="measured">
          <button
            type="button"
            autoFocus={props.autoFocus}
            onClick={() => props.onFiles?.().then((names) => names && type(names))}
          >
            {t("files.choose")}
          </button>
          {field.value}
        </span>
      ) : fact.input === "text" || fact.input === "file" ? (
        <textarea {...field} rows={2} maxLength={2000} onChange={(e) => type(e.target.value)} />
      ) : (
        <span className="measured">
          <input {...field} type={fact.input} step="any" onChange={(e) => type(e.target.value)} />
          {fact.unit}
        </span>
      )}
      <label className="option">
        <input
          type="checkbox"
          checked={draft.unknown}
          onChange={(e) => onChange({ value: draft.value, unknown: e.target.checked })}
        />
        {t("interview.unknown")}
      </label>
    </>
  );
}

/** All answers in one form, for changing them later. */
export function Answers(props: {
  facts: Fact[];
  children: (collect: () => GivenAnswer[]) => ReactNode;
}) {
  const { t } = useTranslation();
  const { drafts, change, collect } = useDrafts(props.facts);
  return (
    <>
      {props.facts.map((fact) => {
        const label = `question-${fact.number}`;
        return (
          <div key={fact.number} className="question">
            <span id={label} className="label">
              {fact.label}
            </span>
            {fact.why && (
              <p id={`${label}-why`} className="quiet">
                {t("interview.why", { why: fact.why })}
              </p>
            )}
            <AnswerField
              fact={fact}
              draft={drafts[fact.number]}
              label={label}
              why={fact.why ? `${label}-why` : undefined}
              onChange={(draft) => change(fact.number, draft)}
            />
          </div>
        );
      })}
      {props.children(collect)}
    </>
  );
}
