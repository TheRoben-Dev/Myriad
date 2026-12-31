import { useState } from "react";
import { useTranslation } from "react-i18next";
import { LEARNED, type History, type Learned, type Level, type Settings } from "../api";
import { Core } from "../components/Core";
import { Compared } from "../components/Track";
import { LevelText } from "../components/Ways";
import { longDate } from "../format";

/** The goals that are finished, how well the plans held, and what Myriad may use of it. */
export function HistoryScreen(props: {
  history: History;
  settings: Settings;
  onSave: (settings: Settings) => Promise<void>;
  onOpen: (id: string) => Promise<void>;
}) {
  const { t, i18n } = useTranslation();
  const { settings, onSave, onOpen } = props;
  const { goals, calibration } = props.history;
  const [failed, setFailed] = useState<"settings.saveFailed" | "home.openFailed" | null>(null);
  const said = !calibration.goals ? "none" : calibration.goals < calibration.needed ? "few" : "enough";

  const learn = (name: Learned, on: boolean) => {
    setFailed(null);
    const chosen = LEARNED.filter((l) => (l === name ? on : settings.learn.includes(l)));
    onSave({ ...settings, learn: chosen }).catch(() => setFailed("settings.saveFailed"));
  };

  return (
    <>
      <h1>{t("history.title")}</h1>
      <section className="talk alert">
        <Core mode="asking" />
        <div className="bubble">
          <p>{t(`history.${said}`, { count: calibration.goals, needed: calibration.needed })}</p>
        </div>
      </section>
      {failed && (
        <p className="problem" role="alert">
          {t(failed)}
        </p>
      )}
      {said === "enough" && <Calibration calibration={calibration} />}

      <h2>{t("history.use")}</h2>
      <p>{t("history.useNote")}</p>
      <ul className="switches">
        {LEARNED.map((name) => (
          <li key={name}>
            <label className="option">
              <input
                type="checkbox"
                role="switch"
                checked={settings.learn.includes(name)}
                onChange={(e) => learn(name, e.target.checked)}
              />
              <strong>{t(`history.learn.${name}`)}</strong>
            </label>
            <p className="quiet">{t(`history.learnNote.${name}`)}</p>
          </li>
        ))}
      </ul>
      <p className="quiet">{t("history.from")}</p>

      {goals.length > 0 && (
        <>
          <h2>{t("history.goals")}</h2>
          <ul className="finished">
            {goals.map((goal) => (
              <li key={goal.id}>
                <h3>
                  <button
                    className="link-like"
                    aria-label={t("history.open", { goal: goal.goal })}
                    onClick={() => onOpen(goal.id).catch(() => setFailed("home.openFailed"))}
                  >
                    {goal.goal}
                  </button>
                </h3>
                <p className="quiet">
                  {t(`track.${goal.choosing ? "chosen" : "result"}.${goal.outcome.result}`)} ·{" "}
                  {longDate(goal.outcome.ended, i18n.language)}
                </p>
                <Compared review={goal.review} currency={goal.currency} />
                {!goal.outcome.counts && <p className="quiet">{t("track.notCounted")}</p>}
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function Calibration({ calibration }: { calibration: History["calibration"] }) {
  const { t } = useTranslation();
  const share = (part: number, total: number) =>
    total ? t("history.of", { part, total }) : t("history.nothing");
  const bar = (part: number, total: number) => (
    <span className="span" aria-hidden="true">
      {total > 0 && <span className="reach" style={{ left: 0, width: `${(part / total) * 100}%` }} />}
    </span>
  );
  const levels: Level[] = ["low", "medium", "high"];
  return (
    <>
      <h2>{t("history.calibration")}</h2>
      <dl>
        {(["days", "cost"] as const).map((what) => {
          const { inside, total } = calibration[what];
          return (
            <div key={what}>
              <dt>{t(`history.${what}`)}</dt>
              <dd>
                {share(inside, total)}
                {bar(inside, total)}
              </dd>
            </div>
          );
        })}
      </dl>
      <p className="quiet">{t("history.rangeNote")}</p>
      <div className="options">
        <section>
          <h3>{t("history.risks")}</h3>
          {levels.map((level) => {
            const { happened, total } = calibration.risks[level];
            return (
              <p key={level}>
                <LevelText value={level} />: {share(happened, total)}
                {bar(happened, total)}
              </p>
            );
          })}
          <p className="quiet">{t("history.risksNote")}</p>
        </section>
        <section>
          <h3>{t("history.chances")}</h3>
          {levels.map((level) => {
            const { kept, total } = calibration.chances[level];
            return (
              <p key={level}>
                <LevelText value={level} />: {share(kept, total)}
                {bar(kept, total)}
              </p>
            );
          })}
          <p className="quiet">{t("history.chancesNote")}</p>
        </section>
      </div>
    </>
  );
}
