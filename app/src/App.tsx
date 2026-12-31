import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  isStartError,
  type History,
  type Health,
  type Problem,
  type Project,
  type ProjectDetail,
  type Settings,
  type StartError,
} from "./api";
import { Core } from "./components/Core";
import { applySettings } from "./i18n";
import { change } from "./motion";
import { Sky } from "./components/Sky";
import { Computer } from "./screens/Computer";
import { HistoryScreen } from "./screens/History";
import { Home } from "./screens/Home";
import { ModelsScreen } from "./screens/Models";
import { ProjectScreen } from "./screens/Project";
import { SettingsScreen } from "./screens/Settings";

const SCREENS = ["home", "history", "models", "computer", "settings"] as const;
type Screen = (typeof SCREENS)[number];

// Drawn in a 20 by 20 square.
const ICONS: Record<Screen, string> = {
  home: "M10 2 12 8 18 10 12 12 10 18 8 12 2 10 8 8Z",
  history: "M3 17 7.500 11 11 13.500 17 5M12.500 5H17V9.500",
  models: "M10 2.500 16.500 6.250V13.750L10 17.500 3.500 13.750V6.250ZM3.500 6.250 10 10 16.500 6.250M10 10V17.500",
  computer: "M3 4.500H17V13H3ZM7 16.500H13M10 13V16.500",
  settings: "M3 6H9M13 6H17M3 14H7M11 14H17M11 4V8M9 12V16",
};

type State =
  | { step: "starting" }
  | { step: "failed"; error: StartError }
  | { step: "ready"; health: Health; settings: Settings };

export function App() {
  const { t } = useTranslation();
  const [state, setState] = useState<State>({ step: "starting" });
  const [screen, setScreen] = useState<Screen>("home");
  const [project, setProject] = useState<{ data: ProjectDetail; problem?: Problem } | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [history, setHistory] = useState<History | null>(null);
  const [left, setLeft] = useState<string>(); // the goal that was open last
  // What the next page shows is fetched first, so that it can glide into place whole.
  const show = async (name: Screen) => {
    const found = name === "home" ? await api.projects().catch(() => projects) : projects;
    const past = name === "history" ? await api.history().catch(() => history) : history;
    if (name === "history" && !past) return;
    change(() => {
      setProjects(found);
      setHistory(past);
      setLeft(project?.data.id);
      setScreen(name);
      setProject(null);
    });
  };
  const open = async (id: string, problem?: Problem) => {
    const data = await api.project(id);
    change(() => {
      setScreen("home");
      setProject({ data, problem });
    });
  };

  const start = useCallback(async () => {
    setState({ step: "starting" });
    try {
      const [health, settings, found] = await Promise.all([
        api.health(),
        api.settings(),
        api.projects(),
      ]);
      applySettings(settings);
      change(() => {
        setProjects(found);
        setState({ step: "ready", health, settings });
      });
    } catch (error) {
      setState({
        step: "failed",
        error: isStartError(error) ? error : { code: "other", detail: String(error), log: "" },
      });
    }
  }, []);

  useEffect(() => void start(), [start]);

  // A watched value can reach its limit at any time, so every page shows it.
  const ready = state.step === "ready";
  const lookForFlags = useCallback(() => {
    api.projects().then(
      (found) =>
        setProjects((before) => {
          const flags = (all: Project[]) => JSON.stringify(all.map((p) => [p.id, p.flagged]));
          return flags(before) === flags(found) ? before : found;
        }),
      () => undefined,
    );
  }, []);
  useEffect(() => {
    if (!ready) return;
    const timer = window.setInterval(lookForFlags, 30_000);
    return () => window.clearInterval(timer);
  }, [ready, lookForFlags]);
  const flagged = projects.some((p) => p.flagged);

  if (state.step === "starting") {
    return (
      <main className="center">
        <Core mode="thinking" />
        <p role="status">{t("start.starting")}</p>
      </main>
    );
  }

  if (state.step === "failed") {
    const { code, detail, log } = state.error;
    return (
      <main className="center">
        <div className="failure" role="alert">
          <h1>{t("start.failed")}</h1>
          <p>{t([`start.${code}`, "start.other"])}</p>
          <p className="mono quiet">{detail}</p>
          {log && (
            <p className="quiet">
              {t("start.log")}: <span className="mono">{log}</span>
            </p>
          )}
          <button className="primary" onClick={start}>
            {t("start.retry")}
          </button>
        </div>
      </main>
    );
  }

  const save = async (settings: Settings) => {
    const saved = await api.saveSettings(settings);
    change(() => {
      applySettings(saved);
      setState({ ...state, settings: saved });
    });
  };

  return (
    <div className="shell">
      <Sky />
      <nav aria-label={t("nav.label")}>
        <span className="wordmark">myriad</span>
        {SCREENS.map((name) => (
          <button
            key={name}
            aria-current={screen === name ? "page" : undefined}
            onClick={() => show(name)}
          >
            <svg viewBox="0 0 20 20" aria-hidden="true">
              <path d={ICONS[name]} />
            </svg>
            {t(`nav.${name}`)}
            {name === "home" && flagged && (
              <span className="dot arrive">
                <span className="hidden">{t("watch.flag")}</span>
              </span>
            )}
          </button>
        ))}
      </nav>
      <main>
        {screen === "home" &&
          (project ? (
            <ProjectScreen
              key={project.data.id}
              start={project.data}
              problem={project.problem}
              onBack={() => show("home")}
              onModels={() => show("models")}
              onSettings={() => show("settings")}
              onFlags={lookForFlags}
            />
          ) : (
            <Home start={projects} left={left} onOpen={open} />
          ))}
        {screen === "history" && history && (
          <HistoryScreen history={history} settings={state.settings} onSave={save} onOpen={open} />
        )}
        {screen === "models" && <ModelsScreen />}
        {screen === "computer" && <Computer />}
        {screen === "settings" && (
          <SettingsScreen settings={state.settings} dataDir={state.health.data_dir} onSave={save} />
        )}
      </main>
    </div>
  );
}
