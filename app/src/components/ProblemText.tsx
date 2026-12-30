import { useTranslation } from "react-i18next";
import { RequestProblem, type Problem } from "../api";
import { gigabytes } from "../format";

export function asProblem(error: unknown): Problem {
  return error instanceof RequestProblem
    ? error.problem
    : { code: "other", detail: String(error), values: {} };
}

export function ProblemText({ problem, names }: { problem: Problem; names?: Map<string, string> }) {
  const { t, i18n } = useTranslation();
  const { needed, free, suggestion } = problem.values;
  const size = (bytes?: number) => gigabytes(bytes ?? 0, "storage", i18n.language);
  return (
    <div className="problem" role="alert">
      <p>
        {t([`problems.${problem.code}`, "problems.other"], {
          needed: size(needed),
          free: size(free),
        })}{" "}
        {suggestion && t("problems.suggestion", { name: names?.get(suggestion) ?? suggestion })}
      </p>
      {problem.detail && problem.detail !== problem.code && (
        <p className="mono quiet">{problem.detail}</p>
      )}
    </div>
  );
}
