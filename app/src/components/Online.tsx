import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  type Lookup,
  type LookupChoice,
  type Problem,
  type ProjectDetail,
} from "../api";
import { Core } from "./Core";
import { WebLink } from "./Files";
import { asProblem, ProblemText } from "./ProblemText";

const hostOf = (url: string) => {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
};

/** What a lookup is about, in words. */
function useAbout() {
  const { t } = useTranslation();
  return (lookup: Lookup) => {
    if (lookup.kind === "rate") return t("online.rate", { base: lookup.base, quote: lookup.quote });
    if (lookup.kind === "weather") return t("online.weather", { place: lookup.place });
    if (lookup.name) return lookup.name;
    if (lookup.kind === "page") return t("online.page", { site: hostOf(lookup.url ?? "") });
    return t("online.search", { query: lookup.query });
  };
}

/** The address with the words that the user has changed. */
function addressOf(lookup: Lookup, query: string): string {
  if (!lookup.request) return "";
  if (lookup.kind !== "search") return lookup.request.url;
  const url = new URL(lookup.request.url);
  url.searchParams.set("q", query);
  return url.href;
}

/** Core asks if it may look things up. Nothing is sent before the user has said yes. */
export function Approval(props: { lookups: Lookup[]; onDone: (choices: LookupChoice[]) => void }) {
  const { t } = useTranslation();
  const about = useAbout();
  const { lookups } = props;
  const [drafts, setDrafts] = useState<Record<number, { yes: boolean; query: string }>>(() =>
    Object.fromEntries(lookups.map((l) => [l.number, { yes: true, query: l.query ?? "" }])),
  );
  const write = (number: number, update: Partial<{ yes: boolean; query: string }>) =>
    setDrafts((all) => ({ ...all, [number]: { ...all[number], ...update } }));
  const usable = ({ number, kind }: Lookup) =>
    drafts[number].yes && (kind !== "search" || drafts[number].query.trim().length > 1);
  const answer = (all: boolean) =>
    props.onDone(
      lookups.map((lookup) => {
        const { number, query } = lookup;
        const changed = drafts[number].query.trim();
        return {
          number,
          approve: all && usable(lookup),
          // Left out when it is the same, so the backend knows whose words they are.
          query: query !== null && changed !== query ? changed : null,
        };
      }),
    );
  const searches = lookups.some((l) => l.kind === "search");

  return (
    <form
      className="talk approval"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        answer(true);
      }}
    >
      <Core mode="asking" />
      <div>
        <div className="bubble now-asking">
          <span className="label">{t("online.ask")}</span>
          <p className="quiet">{t(searches ? "online.askNote" : "online.askNoteShort")}</p>
        </div>
        <ul>
          {lookups.map((lookup) => {
            const { number, kind, reason, request } = lookup;
            const { yes, query } = drafts[number];
            return (
              <li key={number} className={yes ? "reply" : "reply off"}>
                <label className="option">
                  <input
                    type="checkbox"
                    checked={yes}
                    onChange={(e) => write(number, { yes: e.target.checked })}
                  />
                  <strong>{about({ ...lookup, query })}</strong>
                </label>
                <p>{reason ?? t(`online.why_${kind}`)}</p>
                <details>
                  <summary>{t("online.details")}</summary>
                  {kind === "search" && (
                    <>
                      <label htmlFor={`query-${number}`}>{t("online.words")}</label>
                      <input
                        id={`query-${number}`}
                        className="wide"
                        type="text"
                        maxLength={300}
                        value={query}
                        onChange={(e) => write(number, { query: e.target.value })}
                      />
                    </>
                  )}
                  {request && (
                    <>
                      <p className="quiet">{t("online.exactly", { host: request.host })}</p>
                      <p className="mono">{addressOf(lookup, query)}</p>
                    </>
                  )}
                  <p className="quiet">{t(`online.sees_${kind}`)}</p>
                </details>
              </li>
            );
          })}
        </ul>
        <div className="buttons">
          <button className="primary" disabled={!lookups.some(usable)}>
            {t("online.yes")}
          </button>
          <button type="button" onClick={() => answer(false)}>
            {t("online.no")}
          </button>
        </div>
      </div>
    </form>
  );
}

/** What has been looked up for a goal, and what was sent. The user can add a page to read. */
export function OnlinePanel(props: {
  id: string;
  lookups: Lookup[];
  online: ProjectDetail["online"];
  onChange: () => Promise<void>;
  onSettings: () => void;
  onAgain?: () => void;
}) {
  const { t, i18n } = useTranslation();
  const about = useAbout();
  const { id, lookups, online } = props;
  const [link, setLink] = useState("");
  const [own, setOwn] = useState("");
  const [problem, setProblem] = useState<Problem | null>(null);
  const waiting = lookups.filter((l) => l.status === "approved").map((l) => l.custom);
  const sources = online.custom.filter((s) => !waiting.includes(s.id));
  const chosen = sources.find((s) => s.id === own) ?? sources[0];
  const time = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" });
  const offline = online.mode === "offline";

  const act = async (action: () => Promise<unknown>) => {
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem(asProblem(error));
    }
    await props.onChange();
  };
  const status = ({ status, found, error }: Lookup) => {
    if (status === "failed") return t([`problems.${error}`, "problems.other"]);
    if (status === "done") return t("online.found", { count: found });
    return t(`online.status_${status}`);
  };

  return (
    <section className="files online" aria-labelledby="online">
      <h2 id="online">{t("online.title")}</h2>
      <p className="quiet">{t(`online.mode_${online.mode}`)}</p>
      <ul>
        {lookups.map((lookup) => (
          <li key={lookup.number}>
            <span className="name">{about(lookup)}</span>
            <span className={lookup.status === "failed" ? "problem" : "quiet"}>
              {status(lookup)}
            </span>
            {lookup.sent.length > 0 && (
              <details className="source">
                <summary>{t("online.sent")}</summary>
                {lookup.sent.map((sent, index) => (
                  <p key={index}>
                    <WebLink url={sent.url}>{hostOf(sent.url)}</WebLink>{" "}
                    <span className="quiet">
                      {t(sent.cached ? "online.cached" : "online.sentAt", {
                        time: time.format(new Date(sent.at)),
                      })}
                      {sent.error && ` ${t([`problems.${sent.error}`, "problems.other"])}`}
                    </span>
                    <span className="mono address">{sent.url}</span>
                  </p>
                ))}
              </details>
            )}
            {lookup.status === "approved" && (
              <button
                className="plain"
                aria-label={t("files.removeThis", { name: about(lookup) })}
                onClick={() => act(() => api.removeLookup(id, lookup.number))}
              >
                {t("files.remove")}
              </button>
            )}
          </li>
        ))}
      </ul>
      {!offline && (
        <form
          className="link"
          onSubmit={(event) => {
            event.preventDefault();
            if (!link.trim()) return;
            void act(async () => {
              await api.addLink(id, link);
              setLink("");
            });
          }}
        >
          <label htmlFor="link">{t("online.link")}</label>
          <span className="measured">
            <input
              id="link"
              type="text"
              inputMode="url"
              placeholder="https://"
              maxLength={2000}
              value={link}
              onChange={(e) => setLink(e.target.value)}
            />
            <button disabled={!link.trim()}>{t("online.addLink")}</button>
          </span>
        </form>
      )}
      {!offline && chosen && (
        <form
          className="link"
          onSubmit={(event) => {
            event.preventDefault();
            void act(() => api.addOwnSource(id, chosen.id));
          }}
        >
          <label htmlFor="own">{t("online.own")}</label>
          <span className="measured">
            <select id="own" value={chosen.id} onChange={(e) => setOwn(e.target.value)}>
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
            <button>{t("online.addLink")}</button>
          </span>
        </form>
      )}
      {problem && <ProblemText problem={problem} />}
      {!offline && !online.search && <p className="quiet">{t("online.noSearch")}</p>}
      <div className="buttons">
        {!offline && props.onAgain && <button onClick={props.onAgain}>{t("online.again")}</button>}
        {(offline || !online.search) && (
          <button onClick={props.onSettings}>{t("online.toSettings")}</button>
        )}
      </div>
    </section>
  );
}
