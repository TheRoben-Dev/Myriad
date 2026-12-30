import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, type Project } from "../api";

export function Home() {
  const { t, i18n } = useTranslation();
  const [goal, setGoal] = useState("");
  const [projects, setProjects] = useState<Project[] | null>(null);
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
      setProjects((all) => [project, ...(all ?? [])]);
      setGoal("");
    } catch {
      setProblem("saveFailed");
    } finally {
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
      <h1>
        <label htmlFor="goal">{t("home.title")}</label>
      </h1>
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
          <li key={project.id}>
            <span className="goal">{project.goal}</span>
            <span className="quiet">{date.format(new Date(project.created_at))}</span>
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
