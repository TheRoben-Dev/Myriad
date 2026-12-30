import i18next from "i18next";
import { initReactI18next } from "react-i18next";
import type { Settings } from "./api";
import en from "./locales/en.json";
import sv from "./locales/sv.json";

export function pickLanguage(choice: Settings["language"], system: readonly string[]): "en" | "sv" {
  if (choice !== "system") return choice;
  for (const tag of system) {
    const language = tag.toLowerCase().split("-")[0];
    if (language === "en" || language === "sv") return language;
  }
  return "en";
}

i18next.use(initReactI18next).init({
  resources: { en: { translation: en }, sv: { translation: sv } },
  lng: pickLanguage("system", navigator.languages),
  fallbackLng: "en",
  interpolation: { escapeValue: false },
});

export function applySettings(settings: Settings) {
  const language = pickLanguage(settings.language, navigator.languages);
  void i18next.changeLanguage(language);
  document.documentElement.lang = language;
  if (settings.theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = settings.theme;
}
