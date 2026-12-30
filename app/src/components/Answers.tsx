import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { Fact, GivenAnswer } from "../api";

type Draft = { value: string; unknown: boolean };

/** Questions with an input that suits each of them, and "I don't know" for all. */
export function Answers(props: {
  facts: Fact[];
  children: (collect: () => GivenAnswer[]) => ReactNode;
}) {
  const { t } = useTranslation();
  const [drafts, setDrafts] = useState<Record<number, Draft>>(() =>
    Object.fromEntries(
      props.facts.map((f) => [
        f.number,
        { value: String(f.value ?? ""), unknown: f.status === "unknown" },
      ]),
    ),
  );
  const change = (number: number, draft: Draft) => setDrafts({ ...drafts, [number]: draft });

  const collect = () =>
    props.facts
      .map(({ number, input }) => {
        const { value, unknown } = drafts[number];
        const given = unknown || !value.trim() ? null : input === "number" ? Number(value) : value;
        return { number, value: given };
      })
      // Unchanged ones are left out, so they cannot overwrite a number that follows the goal.
      .filter(({ value }, i) => props.facts[i].status === "asked" || value !== props.facts[i].value);

  return (
    <>
      {props.facts.map((fact) => {
        const draft = drafts[fact.number];
        const id = `answer-${fact.number}`;
        const type = (value: string) => change(fact.number, { value, unknown: false });
        const why = fact.why && (
          <p id={`${id}-why`} className="quiet">
            {t("interview.why", { why: fact.why })}
          </p>
        );
        const field = {
          id,
          value: draft.unknown ? "" : draft.value,
          "aria-describedby": fact.why ? `${id}-why` : undefined,
        };
        const options = [
          ...fact.options.map((option) => ({ option, text: option })),
          { option: null, text: t("interview.unknown") },
        ];
        return fact.input === "choice" ? (
          <fieldset key={fact.number} className="question">
            <legend>{fact.label}</legend>
            {why}
            {options.map(({ option, text }) => (
              <label key={text} className="option">
                <input
                  type="radio"
                  name={id}
                  checked={option === null ? draft.unknown : !draft.unknown && draft.value === option}
                  onChange={() =>
                    change(fact.number, { value: option ?? "", unknown: option === null })
                  }
                />
                {text}
              </label>
            ))}
          </fieldset>
        ) : (
          <div key={fact.number} className="question">
            <label htmlFor={id}>{fact.label}</label>
            {why}
            {fact.input === "text" ? (
              <textarea {...field} rows={2} maxLength={2000} onChange={(e) => type(e.target.value)} />
            ) : (
              <span className="measured">
                <input
                  {...field}
                  type={fact.input}
                  step="any"
                  onChange={(e) => type(e.target.value)}
                />
                {fact.unit}
              </span>
            )}
            <label className="option">
              <input
                type="checkbox"
                checked={draft.unknown}
                onChange={(e) =>
                  change(fact.number, { value: draft.value, unknown: e.target.checked })
                }
              />
              {t("interview.unknown")}
            </label>
          </div>
        );
      })}
      {props.children(collect)}
    </>
  );
}
