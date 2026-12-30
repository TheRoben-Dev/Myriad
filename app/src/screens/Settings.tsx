import { useState } from "react";
import { useTranslation } from "react-i18next";
import type { Settings } from "../api";

type Props = {
  settings: Settings;
  dataDir: string;
  onSave: (settings: Settings) => Promise<void>;
};

export function SettingsScreen({ settings, dataDir, onSave }: Props) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);

  const change = (update: Partial<Settings>) => {
    setFailed(false);
    onSave({ ...settings, ...update }).catch(() => setFailed(true));
  };

  return (
    <>
      <h1>{t("settings.title")}</h1>
      <div className="field">
        <label htmlFor="theme">{t("settings.theme")}</label>
        <select
          id="theme"
          value={settings.theme}
          onChange={(e) => change({ theme: e.target.value as Settings["theme"] })}
        >
          <option value="system">{t("settings.system")}</option>
          <option value="light">{t("settings.light")}</option>
          <option value="dark">{t("settings.dark")}</option>
        </select>
      </div>
      <div className="field">
        <label htmlFor="language">{t("settings.language")}</label>
        <select
          id="language"
          value={settings.language}
          onChange={(e) => change({ language: e.target.value as Settings["language"] })}
        >
          <option value="system">{t("settings.system")}</option>
          <option value="en" lang="en">
            English
          </option>
          <option value="sv" lang="sv">
            Svenska
          </option>
        </select>
      </div>
      {failed && (
        <p className="problem" role="alert">
          {t("settings.saveFailed")}
        </p>
      )}
      <h2>{t("settings.data")}</h2>
      <p className="mono quiet">{dataDir}</p>
    </>
  );
}
