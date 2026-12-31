import { useState } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  type Fact,
  type Lookup,
  type Metric,
  type Problem,
  type ProjectDetail,
  type Watch,
} from "../api";
import { duration, useMeasured } from "../format";
import { change } from "../motion";
import { Core } from "./Core";
import { asProblem, ProblemText } from "./ProblemText";

const WEATHER = ["rain", "low", "high", "wind"] as const;

const STATE = { watching: "tells", crossed: "reached", kept: "kept" } as const;

function useName() {
  const { t } = useTranslation();
  return ({ label, metric }: Watch) =>
    metric === "value" ? label : `${label}, ${t(`watch.metric.${metric}`)}`;
}

/** Core says that a watched value has reached its limit. The plan is only changed when the user says so. */
export function WatchAlert(props: { watches: Watch[]; onUse: () => void; onKeep: () => void }) {
  const { t } = useTranslation();
  const measured = useMeasured();
  const nameOf = useName();
  const { watches } = props;
  return (
    <section className="talk alert" role="status">
      <Core mode="asking" />
      <div>
        <div className="bubble now-asking">
          {watches.map((watch) => (
            <div key={watch.id}>
              <span className="label">{nameOf(watch)}</span>
              <p className="found-value">
                {measured(watch.planned, watch)} <span aria-hidden="true">→</span>
                <span className="hidden">{t("watch.toNow")}</span> {measured(watch.value, watch)}
              </p>
              <p className="quiet">
                {t(`watch.reached_${watch.side}`, { limit: measured(watch.threshold, watch) })}
              </p>
            </div>
          ))}
          <p>{t("watch.question")}</p>
        </div>
        <div className="buttons">
          <button className="primary" onClick={props.onUse}>
            {t("watch.use")}
          </button>
          <button onClick={props.onKeep}>{t("watch.keep")}</button>
        </div>
      </div>
    </section>
  );
}

/** What can be asked for again, with how that was done the last time. */
function watchable(data: ProjectDetail): { fact: Fact; lookup: Lookup }[] {
  return data.facts.flatMap((fact) => {
    const online = fact.evidence?.online;
    const lookup = data.lookups.findLast((l) => l.key && l.key === online?.key && l.status === "done");
    const number = typeof fact.value === "number" || Boolean(online?.days?.length);
    return fact.status === "known" && lookup && number ? [{ fact, lookup }] : [];
  });
}

/** The values that Myriad keeps an eye on for a goal. */
export function WatchPanel({ data, onChange }: { data: ProjectDetail; onChange: () => Promise<void> }) {
  const { t, i18n } = useTranslation();
  const measured = useMeasured();
  const nameOf = useName();
  const [adding, setAdding] = useState(false);
  const [checking, setChecking] = useState<string | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const { id, watches } = data;
  const options = watchable(data);
  const offline = data.online.mode === "offline";
  if (!watches.length && (!options.length || offline)) return null;

  const time = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" });
  const act = async (action: () => Promise<unknown>) => {
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem(asProblem(error));
    }
    await onChange();
  };
  return (
    <section className="files watches" aria-labelledby="watches">
      <h2 id="watches">{t("watch.title")}</h2>
      <p className="quiet">{t(offline ? "watch.offline" : "watch.intro")}</p>
      <ul>
        {watches.map((watch) => (
          <li key={watch.id}>
            <span className="name">
              {nameOf(watch)}
            </span>
            <span>{t("watch.now", { value: measured(watch.value, watch) })}</span>
            <span className="quiet">
              {watch.state === "ended"
                ? t("watch.ended")
                : t(`watch.${STATE[watch.state]}_${watch.side}`, {
                    limit: measured(watch.threshold, watch),
                  })}
            </span>
            <span className={watch.error ? "problem" : "quiet"}>
              {watch.error && `${t([`problems.${watch.error}`, "problems.other"])} `}
              {t("watch.checked", { time: time.format(new Date(watch.checked_at)) })}
            </span>
            <span className="row">
              {watch.state !== "ended" && !offline && (
                <button
                  className="plain"
                  disabled={checking !== null}
                  onClick={async () => {
                    setChecking(watch.id);
                    await act(() => api.checkWatch(id, watch.id));
                    setChecking(null);
                  }}
                >
                  {t(checking === watch.id ? "watch.checking" : "watch.check")}
                </button>
              )}
              <button
                className="plain"
                aria-label={t("watch.stopThis", { name: watch.label })}
                onClick={() => act(() => api.removeWatch(id, watch.id))}
              >
                {t("watch.stop")}
              </button>
            </span>
          </li>
        ))}
      </ul>
      {adding ? (
        <NewWatch
          options={options}
          onCancel={() => change(() => setAdding(false))}
          onAdd={(watch) =>
            act(async () => {
              await api.addWatch(id, watch);
              setAdding(false);
            })
          }
        />
      ) : (
        !offline &&
        options.length > 0 && (
          <button onClick={() => change(() => setAdding(true))}>{t("watch.add")}</button>
        )
      )}
      {problem && <ProblemText problem={problem} />}
    </section>
  );
}

function NewWatch(props: {
  options: { fact: Fact; lookup: Lookup }[];
  onAdd: (watch: { fact: number; metric: Metric; side: Watch["side"]; threshold: number }) => void;
  onCancel: () => void;
}) {
  const { t, i18n } = useTranslation();
  const measured = useMeasured();
  const [number, setNumber] = useState(props.options[0].fact.number);
  const [weather, setWeather] = useState<(typeof WEATHER)[number]>("rain");
  const [side, setSide] = useState<Watch["side"]>("above");
  const [limit, setLimit] = useState("");
  const { fact, lookup } = props.options.find((o) => o.fact.number === number) ?? props.options[0];
  const days = fact.evidence?.online?.days ?? [];
  const metric: Metric = days.length ? weather : "value";
  const about = { metric, unit: fact.unit };
  const values = days.map((d) => d[weather]).filter((v): v is number => v != null);
  const now =
    metric === "value"
      ? Number(fact.value)
      : values.length
        ? Math[metric === "low" ? "min" : "max"](...values)
        : null;
  // People write decimals with a comma in Swedish.
  const threshold = Number(limit.replace(",", ".").replace("−", "-").replace(/\s/g, ""));
  const usable = limit.trim() !== "" && Number.isFinite(threshold) && now !== null;
  const already = usable && (side === "above" ? now >= threshold : now <= threshold);
  const unit = measured(0, about).replace(/^0\s*/, "");

  return (
    <form
      className="arrive new-watch"
      onSubmit={(event) => {
        event.preventDefault();
        if (usable && !already) props.onAdd({ fact: fact.number, metric, side, threshold });
      }}
    >
      <div className="field">
        <label htmlFor="watch-fact">{t("watch.what")}</label>
        <select id="watch-fact" value={fact.number} onChange={(e) => setNumber(Number(e.target.value))}>
          {props.options.map((o) => (
            <option key={o.fact.number} value={o.fact.number}>
              {o.fact.label.charAt(0).toUpperCase() + o.fact.label.slice(1)}
            </option>
          ))}
        </select>
      </div>
      {days.length > 0 && (
        <div className="field">
          <label htmlFor="watch-metric">{t("watch.which")}</label>
          <select
            id="watch-metric"
            value={weather}
            onChange={(e) => {
              const chosen = e.target.value as typeof weather;
              setWeather(chosen);
              setSide(chosen === "low" ? "below" : "above");
            }}
          >
            {WEATHER.map((name) => (
              <option key={name} value={name}>
                {t(`watch.metric.${name}`)}
              </option>
            ))}
          </select>
        </div>
      )}
      <div className="field">
        <label htmlFor="watch-side">{t("watch.tellMe")}</label>
        <span className="measured">
          <select id="watch-side" value={side} onChange={(e) => setSide(e.target.value as Watch["side"])}>
            <option value="above">{t("watch.side_above")}</option>
            <option value="below">{t("watch.side_below")}</option>
          </select>
          <input
            aria-label={t("watch.limit")}
            type="text"
            inputMode="decimal"
            maxLength={16}
            autoFocus
            value={limit}
            onChange={(e) => setLimit(e.target.value)}
          />
          {unit}
        </span>
      </div>
      {now !== null && (
        <p className={already ? "problem" : "quiet"} role="status">
          {t(already ? "watch.already" : "watch.isNow", { value: measured(now, about) })}
        </p>
      )}
      <p className="quiet">
        {t("watch.often", { every: duration(lookup.every ?? 86400, i18n.language) })}
      </p>
      <details>
        <summary>{t("watch.sends")}</summary>
        {lookup.sent.map((sent) => (
          <p key={sent.url} className="mono">
            {sent.url}
          </p>
        ))}
        {lookup.kind === "weather" && <p className="quiet">{t("watch.sendsDates")}</p>}
      </details>
      <div className="buttons">
        <button className="primary" disabled={!usable || already}>
          {t("watch.start")}
        </button>
        <button type="button" onClick={props.onCancel}>
          {t("home.cancel")}
        </button>
      </div>
    </form>
  );
}
