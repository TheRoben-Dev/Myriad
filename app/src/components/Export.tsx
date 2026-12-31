import { save } from "@tauri-apps/plugin-dialog";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type Problem } from "../api";
import { documentName, type Document } from "../exporting";
import { change } from "../motion";
import { fileName } from "./Files";
import { asProblem, ProblemText } from "./ProblemText";

const KINDS = ["pdf", "md"] as const;

/** Saves the plan as a file where the user wants it. */
export function Export({ make }: { make: () => Document }) {
  const { t } = useTranslation();
  const [saved, setSaved] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const write = async (kind: (typeof KINDS)[number]) => {
    setBusy(true);
    setProblem(null);
    setSaved(null);
    try {
      const document = make();
      const path = await save({
        defaultPath: `${documentName(document.title)}.${kind}`,
        filters: [{ name: t(`exporting.kind_${kind}`), extensions: [kind] }],
      });
      if (path) {
        const { path: written } = await api.exportPlan(path, kind, document);
        change(() => setSaved(fileName(written)));
      }
    } catch (error) {
      setProblem(asProblem(error));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="files export" aria-labelledby="export">
      <h2 id="export">{t("exporting.title")}</h2>
      <p className="quiet">{t("exporting.note_private")}</p>
      <div className="buttons">
        {KINDS.map((kind) => (
          <button key={kind} disabled={busy} onClick={() => void write(kind)}>
            {t(`exporting.save_${kind}`)}
          </button>
        ))}
      </div>
      {saved && (
        <p className="arrive" role="status">
          {t("exporting.saved", { name: saved })}
        </p>
      )}
      {problem && <ProblemText problem={problem} />}
    </section>
  );
}
