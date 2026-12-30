import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, isStartError, type Health, type Settings, type StartError } from "./api";
import { applySettings } from "./i18n";
import { Sky } from "./components/Sky";
import { Computer } from "./screens/Computer";
import { Home } from "./screens/Home";
import { ModelsScreen } from "./screens/Models";
import { ProjectScreen } from "./screens/Project";
import { SettingsScreen } from "./screens/Settings";

const SCREENS = ["home", "models", "computer", "settings"] as const;
type Screen = (typeof SCREENS)[number];

// Drawn in a 20 by 20 square.
const ICONS: Record<Screen, string> = {
  home: "M10 2 12 8 18 10 12 12 10 18 8 12 2 10 8 8Z",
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
  const [project, setProject] = useState<string | null>(null);
  const show = (name: Screen) => {
    setScreen(name);
    setProject(null);
  };

  const start = useCallback(async () => {
    setState({ step: "starting" });
    try {
      const [health, settings] = await Promise.all([api.health(), api.settings()]);
      applySettings(settings);
      setState({ step: "ready", health, settings });
    } catch (error) {
      setState({
        step: "failed",
        error: isStartError(error) ? error : { code: "other", detail: String(error), log: "" },
      });
    }
  }, []);

  useEffect(() => void start(), [start]);

  if (state.step === "starting") {
    return (
      <main className="center">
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
    applySettings(saved);
    setState({ ...state, settings: saved });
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
          </button>
        ))}
      </nav>
      <main>
        {screen === "home" &&
          (project ? (
            <ProjectScreen
              key={project}
              id={project}
              onBack={() => setProject(null)}
              onModels={() => show("models")}
            />
          ) : (
            <Home onOpen={setProject} />
          ))}
        {screen === "models" && <ModelsScreen />}
        {screen === "computer" && <Computer />}
        {screen === "settings" && (
          <SettingsScreen settings={state.settings} dataDir={state.health.data_dir} onSave={save} />
        )}
      </main>
    </div>
  );
}
