import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, type Project } from "../api";
import { Core } from "../components/Core";
import { Sphere, type Tone } from "../components/Sphere";

const tone = ({ verdict }: Project): Tone => {
  if (!verdict) return "open";
  if (verdict === "feasible" || verdict === "with_changes") return "good";
  return verdict === "undetermined" ? "unclear" : "bad";
};

export function Home({ onOpen }: { onOpen: (id: string) => void }) {
  const { t, i18n } = useTranslation();
  const [goal, setGoal] = useState("");
  const [projects, setProjects] = useState<Project[] | null>(null);
  // The goal that is pointed at is the lit one. At first it is the latest.
  const [lit, setLit] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [problem, setProblem] = useState<"saveFailed" | "deleteFailed" | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api.projects().then(setProjects, () => setProjects([]));
  }, []);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!goal.trim() || saving) return;
    setSaving(true);
    setProblem(null);
    try {
      const project = await api.createProject(goal);
      // If this fails, the goal is saved and its page offers to start again.
      await api.run(project.id, "understand", i18n.language).catch(() => {});
      onOpen(project.id);
    } catch {
      setProblem("saveFailed");
      setSaving(false);
    }
  };

  const remove = async (id: string) => {
    setProblem(null);
    try {
      await api.deleteProject(id);
      setProjects((all) => (all ?? []).filter((p) => p.id !== id));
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
          <p className="quiet">{t("home.notice")}</p>
        </div>
      </form>
      {problem && (
        <p className="problem" role="alert">
          {t(`home.${problem}`)}
        </p>
      )}
      <h2>{t("home.recent")}</h2>
      {projects?.length === 0 && <p className="quiet">{t("home.empty")}</p>}
      <ul className="goals">
        {projects?.map((project) => (
          <li
            key={project.id}
            className={project.id === (lit ?? projects[0].id) ? "lit" : undefined}
            onPointerEnter={() => setLit(project.id)}
            onFocus={() => setLit(project.id)}
          >
            <button className="goal" onClick={() => onOpen(project.id)}>
              <span className="title">{project.goal}</span>
              <span className="quiet">
                {project.verdict
                  ? t(`verdict.short.${project.verdict}`)
                  : t(`home.stage.${project.stage}`)}
                {" · "}
                {date.format(new Date(project.updated_at))}
              </span>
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
            <button className="world" tabIndex={-1} aria-hidden="true" onClick={() => onOpen(project.id)}>
              <Sphere tone={tone(project)} open={project.id === (lit ?? projects[0].id)} />
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}
