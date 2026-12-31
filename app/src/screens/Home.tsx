import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, type Problem, type Project } from "../api";
import { Core } from "../components/Core";
import { Emblem, type Tone } from "../components/Emblem";
import { change } from "../motion";
import { chooseFiles, fileName } from "../components/Files";
import { asProblem } from "../components/ProblemText";

const tone = ({ verdict }: Project): Tone => {
  if (!verdict) return "open";
  if (verdict === "recommended" || verdict === "feasible" || verdict === "with_changes") return "good";
  return verdict === "undetermined" ? "unclear" : "bad";
};
/** How much of the cube is filled: understood, asked about, ready, planned. */
const FILLED: Record<Project["stage"], number> = {
  new: 0, declined: 0, support: 0, understood: 2, interview: 4, ready: 8, lookups: 8, blocked: 8, planned: 12,
};

export function Home(props: {
  start: Project[];
  /** The goal that was open last. Its title glides back into the list. */
  left?: string;
  onOpen: (id: string, problem?: Problem) => Promise<void>;
}) {
  const { t, i18n } = useTranslation();
  const [goal, setGoal] = useState("");
  const [projects, setProjects] = useState(props.start);
  // A flag can come while the page is open.
  useEffect(() => setProjects(props.start), [props.start]);
  const [moving, setMoving] = useState(props.left);
  const [files, setFiles] = useState<string[]>([]);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [problem, setProblem] = useState<"saveFailed" | "deleteFailed" | "openFailed" | null>(null);
  const [saving, setSaving] = useState(false);

  const open = (id: string) => {
    setMoving(id);
    props.onOpen(id).catch(() => setProblem("openFailed"));
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!goal.trim() || saving) return;
    setSaving(true);
    setProblem(null);
    try {
      const project = await api.createProject(goal);
      let refused: Problem | undefined;
      for (const path of files) {
        await api.addFile(project.id, path).catch((error) => (refused = asProblem(error)));
      }
      // If this fails, the goal is saved and its page offers to start again.
      await api.run(project.id, "understand", i18n.language).catch(() => {});
      await props.onOpen(project.id, refused);
    } catch {
      setProblem("saveFailed");
      setSaving(false);
    }
  };

  const remove = async (id: string) => {
    setProblem(null);
    try {
      await api.deleteProject(id);
      change(() => setProjects((all) => all.filter((p) => p.id !== id)));
    } catch {
      setProblem("deleteFailed");
    } finally {
      setConfirming(null);
    }
  };

  const date = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" });

  return (
    <>
      <header className="hero">
        <Core mode="asking" />
        <h1>
          <label htmlFor="goal">{t("home.title")}</label>
        </h1>
      </header>
      <form onSubmit={save}>
        <textarea
          id="goal"
          autoFocus
          rows={4}
          maxLength={10000}
          value={goal}
          placeholder={t("home.placeholder")}
          onChange={(e) => setGoal(e.target.value)}
        />
        <div className="actions">
          <button className="primary" disabled={!goal.trim() || saving}>
            {t("home.save")}
          </button>
          <button
            type="button"
            onClick={async () => {
              const more = await chooseFiles(t("files.filter")).catch(() => []);
              change(() => setFiles((all) => [...new Set([...all, ...more])]));
            }}
          >
            {t("home.attach")}
          </button>
          <p className="quiet">{t("home.notice")}</p>
        </div>
        {files.length > 0 && (
          <ul className="attached">
            {files.map((path) => (
              <li key={path}>
                {fileName(path)}
                <button
                  type="button"
                  className="plain"
                  aria-label={t("files.removeThis", { name: fileName(path) })}
                  onClick={() => change(() => setFiles((all) => all.filter((p) => p !== path)))}
                >
                  {t("files.remove")}
                </button>
              </li>
            ))}
          </ul>
        )}
      </form>
      {problem && (
        <p className="problem" role="alert">
          {t(`home.${problem}`)}
        </p>
      )}
      <h2>{t("home.recent")}</h2>
      {projects.length === 0 && <p className="quiet">{t("home.empty")}</p>}
      <ul className="goals">
        {projects.map((project) => (
          <li key={project.id} style={{ viewTransitionName: `goal-${project.id}` }}>
            <button className={project.flagged ? "goal flagged" : "goal"} onClick={() => open(project.id)}>
              <Emblem tone={tone(project)} filled={FILLED[project.stage]} />
              <span className="title">
                <span
                  className={project.id === moving ? "words moving" : "words"}
                >
                  {project.goal}
                </span>
                <span className="quiet">
                  {project.track?.result
                    ? t(`track.result.${project.track.result}`)
                    : project.verdict
                      ? t(`verdict.short.${project.verdict}`)
                      : t(`home.stage.${project.stage}`)}
                  {project.track && !project.track.result && ` · ${t("home.progress", project.track)}`}
                  {" · "}
                  {date.format(new Date(project.updated_at))}
                </span>
              </span>
              {(project.flagged || project.track?.due) && (
                <span className="flag">{t(project.flagged ? "watch.flag" : "home.due")}</span>
              )}
              <span className="go">{t("home.open")} →</span>
            </button>
            {confirming === project.id ? (
              <span className="confirm">
                <button autoFocus onClick={() => setConfirming(null)}>
                  {t("home.cancel")}
                </button>
                <button className="danger" onClick={() => remove(project.id)}>
                  {t("home.confirm")}
                </button>
              </span>
            ) : (
              <button
                className="plain"
                aria-label={t("home.deleteThis", { goal: project.goal })}
                onClick={() => setConfirming(project.id)}
              >
                {t("home.delete")}
              </button>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}
