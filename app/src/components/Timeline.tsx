import { useTranslation } from "react-i18next";
import type { Way } from "../api";
import { schedule } from "../planning";
import { useAmounts } from "./Ways";

/** The steps along one line of time. The numbers are read out as text too. */
export function Timeline({ way, done }: { way: Way; done?: Record<string, string> }) {
  const { t } = useTranslation();
  const { days } = useAmounts(null);
  const bars = schedule(way.steps);
  const end = Math.max(...bars.map((b) => b.most));
  if (bars.length < 2 || end <= 0) return null;
  const at = (value: number) => `${(value / end) * 100}%`;
  return (
    <section className="timeline" aria-labelledby="timeline">
      <h3 id="timeline">{t("plan.timeline")}</h3>
      <ol>
        {bars.map(({ start, usual, most }, index) => {
          const length = days(way.steps[index].days.typical);
          return (
            <li key={index} className={done?.[index + 1] ? "done" : undefined}>
              <span className="name">
                <span aria-hidden="true">{index + 1}</span> {way.steps[index].action}
              </span>
              <span className="hidden">
                {start > 0
                  ? t("plan.timelineStep", { start: days(start), days: length })
                  : t("plan.timelineFirst", { days: length })}
              </span>
              <span className="lane" aria-hidden="true" style={{ "--n": index } as object}>
                <span className="most" style={{ left: at(start), width: at(most - start) }} />
                <span className="usual" style={{ left: at(start), width: `max(4px, ${at(usual - start)})` }} />
              </span>
            </li>
          );
        })}
      </ol>
      <p className="scale quiet" aria-hidden="true">
        <span>{t("plan.start")}</span>
        <span>{days(end / 2)}</span>
        <span>{days(end)}</span>
      </p>
      <p className="quiet">{t("plan.timelineNote")}</p>
    </section>
  );
}
