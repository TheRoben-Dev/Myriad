import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  type Measured,
  type Outcome,
  type Plan,
  type ProjectDetail,
  type Result,
  type Review,
  type SavedPlan,
  type Track,
} from "../api";
import { dayText, longDate, money } from "../format";
import { change } from "../motion";
import { Core } from "./Core";
import { useAmounts } from "./Ways";

const RESULTS: Result[] = ["reached", "partly", "missed", "dropped"];
const SURPRISES_MAX = 5;

const wayOf = (plan: Plan, way: number) => (way === 0 ? plan : (plan.others?.[way - 1] ?? plan));

type Act = (action: () => Promise<unknown>) => Promise<void>;

/** The plan the user follows, how far they have come, and what came of it. */
export function TrackPanel(props: {
  data: ProjectDetail;
  track: Track;
  latest: SavedPlan;
  onAct: Act;
  /** Set when another plan than the followed one is on the page. */
  onShow?: () => void;
}) {
  const { data, track, latest, onAct, onShow } = props;
  const { t, i18n } = useTranslation();
  const [telling, setTelling] = useState(false);
  const [later, setLater] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [followed, setFollowed] = useState<Plan | null>(
    track.version === latest.version ? latest.plan : null,
  );
  useEffect(() => {
    if (track.version === latest.version) return setFollowed(latest.plan);
    let current = true;
    void onAct(async () => {
      const found = await api.plan(data.id, track.version);
      if (current) setFollowed(found.plan);
    });
    return () => void (current = false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.id, track.version, latest.version]);

  const steps = Object.keys(track.done).length;
  const { outcome } = track;
  const toggle = (set: (on: boolean) => void, on: boolean) => change(() => set(on));
  if (telling && followed) {
    return (
      <OutcomeForm
        track={track}
        plan={followed}
        onCancel={() => toggle(setTelling, false)}
        onSave={(started, told) =>
          onAct(async () => {
            await api.saveOutcome(data.id, started, told);
            setTelling(false);
          })
        }
      />
    );
  }
  if (outcome) {
    return (
      <section className="files track" aria-labelledby="track">
        <OutcomeView track={track} outcome={outcome} plan={followed} />
        <div className="buttons">
          <button disabled={!followed} onClick={() => toggle(setTelling, true)}>
            {t("track.change")}
          </button>
          <button className="plain" onClick={() => onAct(() => api.saveOutcome(data.id, track.started, null))}>
            {t("track.reopen")}
          </button>
        </div>
      </section>
    );
  }
  return (
    <>
      {track.due && !later && (
        <section className="talk alert" role="status">
          <Core mode="asking" />
          <div>
            <div className="bubble now-asking">
              <p>{t(steps >= track.steps ? "track.allDone" : "track.deadline")}</p>
            </div>
            <div className="buttons">
              <button className="primary" disabled={!followed} onClick={() => toggle(setTelling, true)}>
                {t("track.tell")}
              </button>
              <button onClick={() => toggle(setLater, true)}>{t("track.later")}</button>
            </div>
          </div>
        </section>
      )}
      <section className="files track" aria-labelledby="track">
        <h2 id="track">{t("track.title")}</h2>
        <p>
          {t("track.following", { title: track.title })}{" "}
          <span className="quiet">{t("track.since", { date: longDate(track.started, i18n.language) })}</span>
        </p>
        <progress value={steps} max={track.steps} aria-label={t("track.title")} />
        <p className="quiet">{t("track.progress", { done: steps, steps: track.steps })}</p>
        {track.version !== latest.version && <p>{t("track.older", { version: track.version })}</p>}
        <div className="buttons">
          {onShow && <button onClick={onShow}>{t("track.showIt")}</button>}
          {!(track.due && !later) && (
            <button disabled={!followed} onClick={() => toggle(setTelling, true)}>
              {t("track.tell")}
            </button>
          )}
          {leaving ? (
            <span className="confirm">
              <button autoFocus onClick={() => setLeaving(false)}>
                {t("track.cancel")}
              </button>
              <button className="danger" onClick={() => onAct(() => api.stopFollowing(data.id))}>
                {t("track.stopSure")}
              </button>
            </span>
          ) : (
            <button
              className="plain"
              onClick={() => (steps ? setLeaving(true) : onAct(() => api.stopFollowing(data.id)))}
            >
              {t("track.stop")}
            </button>
          )}
        </div>
      </section>
    </>
  );
}

/** Starts following the way that is shown. */
export function Follow(props: { track: Track | null; onFollow: () => void }) {
  const { t } = useTranslation();
  const { track, onFollow } = props;
  const [asking, setAsking] = useState(false);
  if (!track) {
    return (
      <div className="actions follow">
        <button className="primary" onClick={onFollow}>
          {t("track.follow")}
        </button>
        <p className="quiet">{t("track.followNote")}</p>
      </div>
    );
  }
  const loses = track.outcome !== null || Object.keys(track.done).length > 0;
  return asking ? (
    <div className="ask">
      <p>{t("track.insteadNote")}</p>
      <span className="confirm">
        <button autoFocus onClick={() => setAsking(false)}>
          {t("track.cancel")}
        </button>
        <button className="danger" onClick={onFollow}>
          {t("track.outcomeSure")}
        </button>
      </span>
    </div>
  ) : (
    <div className="buttons follow">
      <button onClick={() => (loses ? setAsking(true) : onFollow())}>{t("track.followInstead")}</button>
    </div>
  );
}

/** A box to tick for one step, with the day it was done. */
export function StepMark(props: { number: number; on?: string; onMark: (on: string | null) => Promise<void> }) {
  const { t } = useTranslation();
  const { number } = props;
  // The tick shows at once. If it could not be saved, it goes back.
  const [chosen, setChosen] = useState<string | null>();
  const on = chosen === undefined ? props.on : chosen;
  const onMark = (day: string | null) => {
    setChosen(day);
    void props.onMark(day).finally(() => setChosen(undefined));
  };
  const today = dayText(new Date());
  return (
    <div className="mark">
      <label className="option">
        <input type="checkbox" checked={!!on} onChange={(e) => onMark(e.target.checked ? today : null)} />
        {t("track.mark", { number })}
      </label>
      {on && (
        <label className="arrive">
          {t("track.doneOn")}{" "}
          <input type="date" value={on} max={today} onChange={(e) => e.target.value && onMark(e.target.value)} />
        </label>
      )}
    </div>
  );
}

function OutcomeForm(props: {
  track: Track;
  plan: Plan;
  onSave: (started: string, outcome: Outcome) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const { track, plan } = props;
  const today = dayText(new Date());
  const { risks } = wayOf(plan, track.way);
  const words = plan.understanding.options.length > 0 ? "choices" : "results";
  const lastDone = Object.values(track.done).sort().at(-1);
  const before = track.outcome;
  const [result, setResult] = useState<Result | null>(before?.result ?? null);
  const [started, setStarted] = useState(track.started);
  const [ended, setEnded] = useState(
    before?.ended ?? (Object.keys(track.done).length >= track.steps ? (lastDone ?? today) : today),
  );
  const [cost, setCost] = useState(before?.cost == null ? "" : String(before.cost));
  const [happened, setHappened] = useState(before?.happened ?? []);
  const [surprises, setSurprises] = useState(before?.surprises.join("\n") ?? "");
  const [counts, setCounts] = useState(before?.counts ?? true);

  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!result) return;
    props.onSave(started, {
      result,
      ended,
      cost: cost.trim() === "" ? null : Number(cost),
      happened,
      surprises: surprises
        .split("\n")
        .map((line) => line.trim().slice(0, 300))
        .filter((line) => line.length > 1)
        .slice(0, SURPRISES_MAX),
      counts,
    });
  };
  return (
    <section className="talk alert telling">
      <Core mode="asking" />
      <div>
        <div className="bubble now-asking">
          <p id="how">{t("track.form")}</p>
        </div>
        <form className="reply" onSubmit={save}>
          <div role="radiogroup" aria-labelledby="how" className="question">
            {RESULTS.map((name) => (
              <label key={name} className="option">
                <input
                  type="radio"
                  name="result"
                  required
                  checked={result === name}
                  onChange={() => setResult(name)}
                />
                {t(`track.${words}.${name}`)}
              </label>
            ))}
          </div>
          <div className="pair">
            <div className="question">
              <label htmlFor="started">{t("track.started")}</label>
              <input id="started" type="date" required max={ended || today} value={started} onChange={(e) => setStarted(e.target.value)} />
            </div>
            <div className="question">
              <label htmlFor="ended">{t("track.ended")}</label>
              <input id="ended" type="date" required min={started} max={today} value={ended} onChange={(e) => setEnded(e.target.value)} />
            </div>
            <div className="question">
              <label htmlFor="spent">
                {t("track.cost")}
                {plan.understanding.currency && ` (${plan.understanding.currency})`}
              </label>
              <input id="spent" type="number" min={0} max={1e14} step="any" value={cost} onChange={(e) => setCost(e.target.value)} />
              <p className="quiet">{t("track.costNote")}</p>
            </div>
          </div>
          {risks.length > 0 && (
            <fieldset className="question">
              <legend className="label">{t("track.happened")}</legend>
              {risks.map((risk, index) => (
                <label key={index} className="option">
                  <input
                    type="checkbox"
                    checked={happened.includes(index + 1)}
                    onChange={(e) =>
                      setHappened((all) =>
                        e.target.checked ? [...all, index + 1] : all.filter((n) => n !== index + 1),
                      )
                    }
                  />
                  {risk.description}
                </label>
              ))}
            </fieldset>
          )}
          <div className="question">
            <label htmlFor="surprises">{t("track.surprises")}</label>
            <textarea id="surprises" rows={3} maxLength={1600} value={surprises} onChange={(e) => setSurprises(e.target.value)} />
            <p className="quiet">{t("track.surprisesNote")}</p>
          </div>
          <label className="option">
            <input type="checkbox" checked={counts} onChange={(e) => setCounts(e.target.checked)} />
            {t("track.counts")}
          </label>
          <div className="buttons">
            <button className="primary">{t("track.save")}</button>
            <button type="button" onClick={props.onCancel}>
              {t("track.cancel")}
            </button>
          </div>
        </form>
      </div>
    </section>
  );
}

function OutcomeView({ track, outcome, plan }: { track: Track; outcome: Outcome; plan: Plan | null }) {
  const { t } = useTranslation();
  const words = plan?.understanding.options.length ? "chosen" : "result";
  const risks = plan ? wayOf(plan, track.way).risks : [];
  return (
    <>
      <h2 id="track">{t(`track.${words}.${outcome.result}`)}</h2>
      {track.review && <Compared review={track.review} currency={plan?.understanding.currency ?? null} />}
      {outcome.happened.length > 0 && risks.length > 0 && (
        <>
          <h3>{t("track.cameTrue")}</h3>
          <ul className="plain-list">
            {outcome.happened.map((n) => (
              <li key={n}>{risks[n - 1]?.description}</li>
            ))}
          </ul>
        </>
      )}
      {outcome.surprises.length > 0 && (
        <>
          <h3>{t("track.surprised")}</h3>
          <ul className="plain-list">
            {outcome.surprises.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </>
      )}
      {!outcome.counts && <p className="quiet">{t("track.notCounted")}</p>}
    </>
  );
}

/** What the plan said beside what happened, on the same scale. */
export function Compared({ review, currency }: { review: Review; currency: string | null }) {
  const { t, i18n } = useTranslation();
  const amounts = useAmounts(currency);
  const row = (
    name: "time" | "cost",
    { predicted, actual, inside }: Measured,
    range: string,
    became: string,
  ) => {
    const top = Math.max(predicted.high, actual) * 1.05 || 1;
    const at = (value: number) => `${(value / top) * 100}%`;
    return (
      <div key={name}>
        <dt>{t(`track.${name}`)}</dt>
        <dd>
          {t("track.actual", { actual: became })}
          <span className="span" aria-hidden="true">
            <span className="reach" style={{ left: at(predicted.low), width: `max(6px, ${at(predicted.high - predicted.low)})` }} />
            <span className={actual > predicted.high && !inside ? "became outside" : "became"} style={{ left: at(actual) }} />
          </span>
          <span className="quiet">
            {t("track.predicted", { range })}{" "}
            {t(inside ? "track.inside" : actual > predicted.high ? "track.over" : "track.under")}.
          </span>
        </dd>
      </div>
    );
  };
  const { days, cost, on_time } = review;
  if (!days && !cost) return null;
  return (
    <>
      <dl className="compared">
        {days && row("time", days, amounts.days(days.predicted.low, days.predicted.high), amounts.days(Math.max(days.actual, 1)))}
        {cost &&
          row(
            "cost",
            cost,
            amounts.cost(cost.predicted.low, cost.predicted.high),
            cost.actual ? money(cost.actual, currency, i18n.language) : t("plan.free"),
          )}
      </dl>
      {on_time !== null && <p className="quiet">{t(on_time ? "track.onTime" : "track.late")}</p>}
    </>
  );
}
