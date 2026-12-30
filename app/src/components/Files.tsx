import { open } from "@tauri-apps/plugin-dialog";
import { openUrl } from "@tauri-apps/plugin-opener";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type Evidence, type Problem, type UserFile } from "../api";
import { asProblem, ProblemText } from "./ProblemText";

const KINDS = [
  "csv", "tsv", "xlsx", "json", "parquet", "pdf", "docx", "txt", "md", "markdown",
  "png", "jpg", "jpeg",
];

/** Asks for files. Only their paths are passed on, and the backend reads them. */
export async function chooseFiles(filter: string): Promise<string[]> {
  return (await open({ multiple: true, filters: [{ name: filter, extensions: KINDS }] })) ?? [];
}

export const fileName = (path: string) => path.split(/[\\/]/).pop() ?? path;

/** The files of a goal: what was read in each of them, and buttons to add and remove. */
export function Files(props: { id: string; files: UserFile[]; onChange: () => Promise<void> }) {
  const { t, i18n } = useTranslation();
  const [problem, setProblem] = useState<Problem | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const number = new Intl.NumberFormat(i18n.language);

  const act = async (action: () => Promise<unknown>) => {
    setProblem(null);
    setConfirming(null);
    try {
      await action();
    } catch (error) {
      setProblem(asProblem(error));
    }
    await props.onChange();
  };
  const add = () =>
    act(async () => {
      for (const path of await chooseFiles(t("files.filter"))) await api.addFile(props.id, path);
    });

  const about = (file: UserFile) => {
    if (file.status === "reading") return t("files.reading");
    if (file.status === "failed") return t([`problems.${file.error}`, "problems.other"]);
    const { searched } = file;
    return [
      ...file.tables.map((table) =>
        t("files.table", { name: table.name, count: table.rows, rows: number.format(table.rows) }),
      ),
      ...file.notes.map((note) => t(`files.note.${note}`)),
      searched === null
        ? t("files.new")
        : searched.read < searched.parts
          ? t("files.partly", { read: searched.read, parts: searched.parts })
          : t("files.searched"),
    ].join(" · ");
  };

  return (
    <section className="files" aria-labelledby="files">
      <h2 id="files">{t("files.title")}</h2>
      {props.files.length === 0 && <p className="quiet">{t("files.empty")}</p>}
      <ul>
        {props.files.map((file) => (
          <li key={file.id}>
            <span className="name">{file.name}</span>
            <span className={file.status === "failed" ? "problem" : "quiet"}>{about(file)}</span>
            {confirming === file.id ? (
              <span className="confirm">
                <span className="quiet">{t("files.removeNote")}</span>
                <button autoFocus onClick={() => setConfirming(null)}>
                  {t("home.cancel")}
                </button>
                <button
                  className="danger"
                  onClick={() => act(() => api.removeFile(props.id, file.id))}
                >
                  {t("files.remove")}
                </button>
              </span>
            ) : (
              <button
                className="plain"
                aria-label={t("files.removeThis", { name: file.name })}
                onClick={() => setConfirming(file.id)}
              >
                {t("files.remove")}
              </button>
            )}
          </li>
        ))}
      </ul>
      {problem && <ProblemText problem={problem} />}
      <button onClick={add}>{t("files.add")}</button>
    </section>
  );
}

/** Whether it was so long ago that it may have changed. */
export const isOld = (evidence?: Evidence | null) =>
  Boolean(evidence?.online && evidence.online.old_after <= new Date().toISOString().slice(0, 10));

/** Where on the internet a fact was found, and when it was true. */
function OnlineSource({ evidence, brief }: { evidence: Evidence; brief?: boolean }) {
  const { t, i18n } = useTranslation();
  const day = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" });
  const time = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" });
  const { url, title, observed, fetched_at } = evidence.online!;
  const rate = evidence.place === "rate";
  return (
    <details className="source">
      <summary>
        {brief ? t("files.source") : t("files.from", { file: evidence.file })}
        {observed && `, ${day.format(new Date(`${observed}T12:00`))}`}
        {isOld(evidence) && <strong className="old"> {t("online.old")}</strong>}
      </summary>
      {evidence.quote && !brief && <blockquote>{evidence.quote}</blockquote>}
      <p>{rate ? t("online.rateNote") : title}</p>
      <p className="quiet">
        {observed
          ? t(rate ? "online.rateDay" : "online.published", {
              date: day.format(new Date(`${observed}T12:00`)),
            })
          : t("online.noDate")}{" "}
        {t("online.fetched", { time: time.format(new Date(fetched_at)) })}
      </p>
      <WebLink url={url} />
    </details>
  );
}

/** Opens in the user's own browser. */
export function WebLink({ url, children }: { url: string; children?: ReactNode }) {
  const { t } = useTranslation();
  return (
    <a
      href={url}
      title={url}
      onClick={(event) => {
        event.preventDefault();
        void openUrl(url).catch(() => undefined);
      }}
    >
      {children ?? t("online.open")}
    </a>
  );
}

/** Where in a file a fact was found, with the words or the calculation it rests on. `brief` leaves
 * out what the text around it already says. */
export function SourceOf({ evidence, brief }: { evidence: Evidence; brief?: boolean }) {
  const { t, i18n } = useTranslation();
  const date = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" });
  if (evidence.online) return <OnlineSource evidence={evidence} brief={brief} />;
  return (
    <details className="source">
      <summary>
        {brief ? t("files.source") : t("files.from", { file: evidence.file })}
        {evidence.where && `, ${t(`files.place.${evidence.place}`, { where: evidence.where })}`}
      </summary>
      {evidence.quote && !brief && <blockquote>{evidence.quote}</blockquote>}
      {evidence.sql && !brief && <p>{evidence.how ?? t("interview.calculated")}</p>}
      {evidence.scanned && <p>{t("files.scanned")}</p>}
      <p className="quiet">
        {t("files.dates", {
          changed: date.format(new Date(evidence.file_changed_at)),
          found: date.format(new Date(evidence.found_at)),
        })}
      </p>
      {evidence.sql && (
        <details>
          <summary>{t("files.calculated")}</summary>
          <p className="mono">{evidence.sql}</p>
        </details>
      )}
    </details>
  );
}
