import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  type Fact,
  type GivenAnswer,
  type JobKind,
  type Problem,
  type ProjectDetail,
  type SavedPlan,
  type Understanding,
} from "../api";
import { Answers } from "../components/Answers";
import { Conversation, type Said } from "../components/Conversation";
import { Core } from "../components/Core";
import { chooseFiles, fileName, Files, SourceOf } from "../components/Files";
import { Approval, OnlinePanel } from "../components/Online";
import { Picked } from "../components/Picked";
import { asProblem, ProblemText } from "../components/ProblemText";
import { TrackPanel } from "../components/Track";
import { WatchAlert, WatchPanel } from "../components/Watches";
import { Checks, VerdictBox } from "../components/Verdict";
import { useFactValue } from "../format";
import { change } from "../motion";
import { PlanView } from "./Plan";

const REFRESH_MS = 1000;
/** Watched values change slowly. */
const WATCH_MS = 30_000;

type Props = { start: ProjectDetail; problem?: Problem; onBack: () => void; onModels: () => void; onSettings: () => void; onFlags: () => void };

const isWorking = ({ job }: ProjectDetail) =>
  job?.state === "running" || job?.state === "stopping";
/** What decides how the page is laid out. */
const shapeOf = (data: ProjectDetail) =>
  JSON.stringify([
    data.stage, isWorking(data), data.job?.error?.code, data.versions.length,
    data.files.map((f) => f.id), data.lookups.map((l) => [l.number, l.status]), data.facts.map((f) => [f.number, f.status]),
    data.watches.map((w) => [w.id, w.state, w.side]), data.track,
  ]);

export function ProjectScreen({ start, problem: before, onBack, onModels, onSettings, onFlags }: Props) {
  const { t, i18n } = useTranslation();
  const { id } = start;
  const [data, setData] = useState(start);
  const shape = useRef(shapeOf(start));
  const [problem, setProblem] = useState<Problem | null>(before ?? null);
  const [editing, setEditingNow] = useState(false);
  const setEditing = (on: boolean) => change(() => setEditingNow(on));
  const newest = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);

  const refresh = useCallback(async () => {
    // An older answer that arrives late must not replace a newer one.
    const number = ++newest.current;
    const found = await api.project(id);
    if (number !== newest.current) return;
    // Only a new page moves. A clock that ticks once a second does not.
    const same = shapeOf(found) === shape.current;
    shape.current = shapeOf(found);
    if (same) setData(found);
    else change(() => setData(found));
  }, [id]);

  const working = isWorking(data);
  const reading = data.files.some((f) => f.status === "reading");
  const busy = working || reading;
  const watching = data.watches.length > 0;
  const crossed = data.watches.filter((w) => w.state === "crossed");
  // The menu shows it too.
  useEffect(onFlags, [crossed.length]);
  useEffect(() => {
    refresh().catch((error) => setProblem(asProblem(error)));
    if (!busy && !watching) return;
    const timer = window.setInterval(() => {
      refresh().then(
        () => undefined,
        (error) => setProblem(asProblem(error)),
      );
    }, busy ? REFRESH_MS : WATCH_MS);
    return () => window.clearInterval(timer);
  }, [refresh, busy, watching]);

  // A new step replaces the page, so reading starts from the top again.
  const place = `${data.stage} ${working} ${editing} ${data.versions.length}`;
  useEffect(() => {
    heading.current?.focus();
  }, [place]);

  const act = async (action: () => Promise<unknown>) => {
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem(asProblem(error));
    }
    await refresh().catch((error) => setProblem(asProblem(error)));
  };
  const run = (kind: JobKind, more?: Parameters<typeof api.run>[3]) =>
    api.run(id, kind, i18n.language, more);

  const { stage, understanding, facts, job, latest } = data;
  const open = [
    ...facts.filter((f) => f.status === "unsure"),
    ...facts.filter((f) => f.status === "asked"),
  ];
  const files = <Files id={id} files={data.files} onChange={refresh} />;
  const currency = understanding?.currency ?? null;
  const online = (
    <OnlinePanel
      id={id}
      lookups={data.lookups}
      online={data.online}
      onChange={refresh}
      onSettings={onSettings}
      onAgain={stage === "planned" ? () => act(() => run("plan", { lookUp: "again" })) : undefined}
    />
  );
  const picked = (
    <Picked
      facts={facts}
      again={stage === "planned"}
      onChoose={(decision) =>
        act(async () => {
          await api.saveDecisions(id, [decision]);
          if (stage === "planned") await run("plan", { lookUp: "no" });
        })
      }
    />
  );
  const saveAndRun = (kind: JobKind, { answers, decisions }: Said) =>
    act(async () => {
      await api.saveDecisions(id, decisions);
      await api.saveAnswers(id, answers);
      await run(kind, { lookUp: "no" });
      setEditing(false);
    });
  const blocker = data.blocker && (
    <>
      <VerdictBox verdict={data.blocker} currency={currency} />
      {data.blocker_checks.length > 0 && <Checks checks={data.blocker_checks} facts={facts} />}
    </>
  );

  const page = () => {
    if (job && working) return <Working job={job} onStop={() => act(() => api.cancelRun(id))} />;
    if (stage === "declined" || stage === "support") return <p>{t(`project.${stage}`)}</p>;
    if (stage === "new" || !understanding) {
      if (job?.error) return null; // the error above has the button
      return (
        <>
          <p>{t("project.newIntro")}</p>
          <button className="primary" onClick={() => act(() => run("understand"))}>
            {t("project.start")}
          </button>
        </>
      );
    }
    if (editing) {
      return (
        <Edit
          understanding={understanding}
          facts={facts}
          onCancel={() => setEditing(false)}
          onSave={(changed, answers) =>
            act(async () => {
              await api.saveUnderstanding(id, changed);
              await api.saveAnswers(id, answers);
              await run("plan");
              setEditing(false);
            })
          }
        />
      );
    }
    const makePlan = (
      <button className="primary" onClick={() => act(() => run("plan"))}>
        {t("project.makePlan")}
      </button>
    );
    const change = <button onClick={() => setEditing(true)}>{t("project.change")}</button>;
    if (stage === "understood") {
      return (
        <>
          <p>{t("project.understoodIntro")}</p>
          {blocker}
          <GoalForm understanding={understanding}>
            {(collect) => (
              <div className="buttons">
                <button
                  className="primary"
                  onClick={() =>
                    act(async () => {
                      await api.saveUnderstanding(id, collect());
                      await run("questions");
                    })
                  }
                >
                  {t("project.confirm")}
                </button>
                <button
                  onClick={() =>
                    act(async () => {
                      await api.saveUnderstanding(id, collect());
                      await run("plan", { lookUp: "no" });
                    })
                  }
                >
                  {t("project.planNow")}
                </button>
              </div>
            )}
          </GoalForm>
          {files}
          {online}
        </>
      );
    }
    if (stage === "interview" && open.length > 0) {
      return (
        <div className="interview">
          <Conversation
            key={open.map((f) => f.number).join()}
            facts={open}
            all={facts}
            onFiles={async () => {
              const paths = await chooseFiles(t("files.filter"));
              const added: string[] = [];
              await act(async () => {
                for (const path of paths) {
                  await api.addFile(id, path);
                  added.push(fileName(path));
                }
              });
              return added.join(", ");
            }}
            onDone={(said) => saveAndRun("questions", said)}
            onPlan={(said) => saveAndRun("plan", said)}
          />
          <div>
            <Known understanding={understanding} facts={facts} />
            {picked}
            {files}
            {online}
          </div>
        </div>
      );
    }
    if (stage === "lookups") {
      return (
        <>
          <Approval
            key={data.lookups.map((l) => l.number).join()}
            lookups={data.lookups.filter((l) => l.status === "proposed")}
            onDone={(choices) =>
              act(async () => {
                await api.saveLookups(id, choices);
                await run("plan");
              })
            }
          />
          <Known understanding={understanding} facts={facts} />
        </>
      );
    }
    if (stage === "ready" || stage === "interview") {
      return (
        <>
          <p>{t(stage === "ready" ? "project.readyIntro" : "project.answeredIntro")}</p>
          <div className="buttons">
            {makePlan}
            {stage === "interview" && (
              <button onClick={() => act(() => run("questions"))}>{t("project.moreQuestions")}</button>
            )}
            {change}
          </div>
          <Known understanding={understanding} facts={facts} />
          {picked}
          {files}
          {online}
        </>
      );
    }
    const reread = data.outdated && (
      <div className="notice reread">
        <p>{t("project.outdated")}</p>
        <button className="primary" onClick={() => act(() => run("questions"))}>
          {t("project.reread")}
        </button>
      </div>
    );
    if (stage === "blocked" && reread) {
      return (
        <>
          {reread}
          <Known understanding={understanding} facts={facts} />
        </>
      );
    }
    if (stage === "blocked") {
      // After a restart the reason is gone, so it is calculated again.
      return data.blocker ? (
        <>
          <p>{t("project.blockedIntro")}</p>
          {blocker}
          <div className="buttons">
            <button className="primary" onClick={() => setEditing(true)}>
              {t("project.change")}
            </button>
            <button onClick={() => act(() => run("plan", { goOn: true }))}>{t("project.goOn")}</button>
          </div>
          <Known understanding={understanding} facts={facts} />
        </>
      ) : (
        <div className="buttons">
          {makePlan}
          {change}
        </div>
      );
    }
    return (
      latest && (
        <>
          {(understanding.options.length > 0 || latest.plan.verdict.code !== "feasible") && reread}
          {crossed.length > 0 && (
            <WatchAlert
              watches={crossed}
              onUse={() => act(() => api.useWatched(id, i18n.language))}
              onKeep={() => act(() => api.keepPlan(id))}
            />
          )}
          <Versions key={latest.version} data={data} latest={latest} onAct={act} />
          <h2>{t("project.basedOn")}</h2>
          <div className="buttons">
            {change}
            <button onClick={() => act(() => run("plan"))}>{t("project.again")}</button>
          </div>
          {picked}
          <WatchPanel data={data} onChange={refresh} />
          {files}
          {online}
        </>
      )
    );
  };

  return (
    <>
      <button className="back" onClick={onBack}>
        ← {t("project.back")}
      </button>
      <h1 ref={heading} tabIndex={-1}>
        {understanding?.target ?? data.goal}
      </h1>
      {understanding && understanding.target !== data.goal && (
        <p className="quiet original">{t("project.yourWords", { goal: data.goal })}</p>
      )}
      {!working && job?.error && (
        <>
          <ProblemText
            problem={
              job.error.code === "bad_answer"
                ? { ...job.error, detail: t(`work.short.${job.error.detail}`) }
                : job.error
            }
          />
          <div className="buttons">
            {job.error.code === "no_model" ? (
              <button className="primary" onClick={onModels}>
                {t("project.toModels")}
              </button>
            ) : (
              <button className="primary" onClick={() => act(() => run(job.kind))}>
                {t("models.retry")}
              </button>
            )}
          </div>
        </>
      )}
      {problem && <ProblemText problem={problem} />}
      {page()}
    </>
  );
}

function Working({ job, onStop }: { job: NonNullable<ProjectDetail["job"]>; onStop: () => void }) {
  const { t } = useTranslation();
  const now = job.steps.indexOf(job.step);
  const planning = ["outline_plans", "generate_plan", "critique_plan", "estimate"].includes(job.step) && !job.loading;
  return (
    <section className="working">
      <Core mode={job.state === "stopping" ? "still" : planning ? "planning" : "thinking"} />
      <p role="status" key={`${job.state} ${job.step} ${job.part} ${job.loading}`} className="arrive">
        {t(
          job.state === "stopping"
            ? "work.stopping"
            : job.loading
              ? "work.loading"
              : job.part
                ? `work.part.${job.step}`
                : `work.${job.step}`,
          { number: job.part?.[0], total: job.part?.[1] },
        )}
      </p>
      {job.steps.length > 1 && (
        <ol>
          {job.steps.map((step, index) => (
            <li key={step} aria-current={index === now ? "step" : undefined}>
              <span aria-hidden="true">{index < now ? "✓" : index === now ? "▸" : "·"}</span>
              {t(`work.short.${step}`)}
              {index < now && <span className="hidden"> {t("work.done")}</span>}
            </li>
          ))}
        </ol>
      )}
      <button disabled={job.state === "stopping"} onClick={onStop}>
        {t("work.stop")}
      </button>
    </section>
  );
}

/** What Myriad thinks the goal is, for the user to correct. */
function GoalForm(props: {
  understanding: Understanding;
  children: (collect: () => Understanding) => React.ReactNode;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState(props.understanding);
  const [success, setSuccess] = useState(draft.success.join("\n"));
  const [limits, setLimits] = useState(draft.constraints.join("\n"));
  const [choosing, setChoosing] = useState(props.understanding.options.length > 0);
  const [options, setOptions] = useState(draft.options.join("\n"));
  const [matters, setMatters] = useState(draft.matters.join("\n"));
  const lines = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);
  const collect = () => ({
    ...draft,
    target: draft.target.trim() || props.understanding.target,
    success: lines(success),
    constraints: lines(limits),
    options: lines(options),
    matters: lines(matters),
    deadline: draft.deadline || null,
    currency: draft.currency?.trim().toUpperCase() || null,
  });
  return (
    <form onSubmit={(event: FormEvent) => event.preventDefault()}>
      <div className="question">
        <label htmlFor="target">{t(choosing ? "goal.question" : "goal.target")}</label>
        <textarea
          id="target"
          rows={2}
          maxLength={600}
          value={draft.target}
          onChange={(e) => setDraft({ ...draft, target: e.target.value })}
        />
      </div>
      {!choosing && (
        <button type="button" className="plain" onClick={() => change(() => setChoosing(true))}>
          {t("goal.isChoice")}
        </button>
      )}
      {choosing ? (
        <>
          <div className="question">
            <label htmlFor="options">{t("goal.options")}</label>
            <textarea
              id="options"
              rows={3}
              value={options}
              onChange={(e) => setOptions(e.target.value)}
            />
            <p className="quiet">{t("goal.lines")}</p>
          </div>
          <div className="question">
            <label htmlFor="matters">{t("goal.matters")}</label>
            <textarea
              id="matters"
              rows={3}
              value={matters}
              onChange={(e) => setMatters(e.target.value)}
            />
            <p className="quiet">{t("goal.mattersNote")}</p>
          </div>
        </>
      ) : (
        <div className="question">
          <label htmlFor="success">{t("goal.success")}</label>
          <textarea id="success" rows={2} value={success} onChange={(e) => setSuccess(e.target.value)} />
        </div>
      )}
      <div className="question">
        <label htmlFor="limits">{t("goal.limits")}</label>
        <textarea id="limits" rows={2} value={limits} onChange={(e) => setLimits(e.target.value)} />
        <p className="quiet">{t("goal.lines")}</p>
      </div>
      <div className="pair">
        <div className="question">
          <label htmlFor="deadline">{t("goal.deadline")}</label>
          <input
            id="deadline"
            type="date"
            value={draft.deadline ?? ""}
            onChange={(e) => setDraft({ ...draft, deadline: e.target.value || null })}
          />
        </div>
        <div className="question">
          <label htmlFor="currency">{t("goal.currency")}</label>
          <input
            id="currency"
            type="text"
            maxLength={3}
            value={draft.currency ?? ""}
            onChange={(e) => setDraft({ ...draft, currency: e.target.value })}
          />
        </div>
      </div>
      {props.children(collect)}
    </form>
  );
}

function Edit(props: {
  understanding: Understanding;
  facts: Fact[];
  onSave: (understanding: Understanding, answers: GivenAnswer[]) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  return (
    <GoalForm understanding={props.understanding}>
      {(goal) => (
        <Answers facts={props.facts.filter((f) => !["unsure", "unused"].includes(f.status))}>
          {(answers) => (
            <div className="buttons">
              <button className="primary" onClick={() => props.onSave(goal(), answers())}>
                {t("project.newPlan")}
              </button>
              <button onClick={props.onCancel}>{t("home.cancel")}</button>
            </div>
          )}
        </Answers>
      )}
    </GoalForm>
  );
}

function Known({ understanding, facts }: { understanding: Understanding; facts: Fact[] }) {
  const { t, i18n } = useTranslation();
  const date = new Intl.DateTimeFormat(i18n.language, { dateStyle: "long" });
  const value = useFactValue();
  const show = (fact: Fact) => {
    if (fact.status === "known") return value(fact);
    if (fact.status === "unsure") return t("interview.notConfirmed");
    if (fact.status === "unused") return t("interview.notUsed", { value: value(fact) });
    return t("interview.notKnown");
  };
  return (
    <aside className="known" aria-labelledby="known">
      <h2 id="known">{t("interview.known")}</h2>
      <dl>
        {understanding.deadline && (
          <div>
            <dt>{t("goal.deadline")}</dt>
            <dd>{date.format(new Date(`${understanding.deadline}T12:00`))}</dd>
          </div>
        )}
        {(understanding.matters ?? []).length > 0 && (
          <div>
            <dt>{t("goal.matters")}</dt>
            <dd>{understanding.matters.join(", ")}</dd>
          </div>
        )}
        {understanding.constraints.length > 0 && (
          <div>
            <dt>{t("goal.limits")}</dt>
            <dd>{understanding.constraints.join(", ")}</dd>
          </div>
        )}
        {facts
          .filter((f) => f.status !== "asked")
          .map((fact) => (
            <div key={fact.number}>
              <dt>{fact.label}</dt>
              <dd>
                {show(fact)}
                {fact.evidence ? (
                  <SourceOf evidence={fact.evidence} />
                ) : (
                  <span className="quiet">{t(`interview.from_${fact.source}`)}</span>
                )}
              </dd>
            </div>
          ))}
      </dl>
    </aside>
  );
}

/** The latest plan, with a choice to read an earlier one. */
function Versions(props: {
  data: ProjectDetail;
  latest: SavedPlan;
  onAct: (action: () => Promise<unknown>) => Promise<void>;
}) {
  const { data, latest, onAct } = props;
  const { id, track } = data;
  const { t, i18n } = useTranslation();
  const [shown, setShown] = useState(latest);
  const [problem, setProblem] = useState<Problem | null>(null);
  const time = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" });
  const { understanding, facts } = shown.plan;
  const show = (version: number) =>
    api.plan(id, version).then(
      (found) => {
        setProblem(null);
        change(() => setShown(found));
      },
      (error) => setProblem(asProblem(error)),
    );
  return (
    <>
      {track && (
        <TrackPanel
          data={data}
          track={track}
          latest={latest}
          onAct={onAct}
          onShow={track.version === shown.version ? undefined : () => void show(track.version)}
        />
      )}
      {data.versions.length > 1 && (
        <div className="field">
          <label htmlFor="version">{t("project.version")}</label>
          <select
            id="version"
            value={shown.version}
            onChange={(e) => void show(Number(e.target.value))}
          >
            {data.versions.map((v) => (
              <option key={v.version} value={v.version}>
                {`${v.version}: ${time.format(new Date(v.created_at))}, ${t(`verdict.short.${v.verdict}`)}`}
              </option>
            ))}
          </select>
        </div>
      )}
      {problem && <ProblemText problem={problem} />}
      <PlanView
        key={shown.version}
        saved={shown}
        goal={data.goal}
        track={track}
        onFollow={(way) => onAct(() => api.follow(id, shown.version, way))}
        onMark={(step, on) => onAct(() => api.markStep(id, step, on))}
        leftOut={data.not_forecast}
        onLeaveOut={(key, out) => onAct(() => api.leaveOutForecast(id, key, out))}
      />
      <Known understanding={understanding} facts={facts} />
    </>
  );
}
