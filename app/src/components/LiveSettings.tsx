import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type LiveSource, type Problem, type Settings } from "../api";
import { change as move } from "../motion";
import { WebLink } from "./Files";
import { OwnSources } from "./OwnSources";
import { asProblem, ProblemText } from "./ProblemText";

/** How and where Myriad may look things up online. */
export function LiveSettings(props: {
  settings: Settings;
  /** Saves, and fails with the problem. */
  onSave: (update: Partial<Settings>) => Promise<void>;
}) {
  const { t } = useTranslation();
  const { settings } = props;
  const [sources, setSources] = useState<LiveSource[]>([]);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [address, setAddress] = useState(settings.searxng_url ?? "");
  const [key, setKey] = useState("");
  const [test, setTest] = useState<"testing" | number | null>(null);
  const hasKey = settings.search !== null && settings.keys_saved.includes(settings.search);
  const chosen = sources.find((s) => s.name === settings.search);
  const ready = settings.search === "searxng" ? Boolean(settings.searxng_url) : hasKey;

  useEffect(() => {
    api.sources().then(setSources, (error) => setProblem(asProblem(error)));
  }, []);

  const act = async (action: () => Promise<unknown>) => {
    setProblem(null);
    setTest(null);
    try {
      await action();
    } catch (error) {
      setProblem(asProblem(error));
    }
  };
  const save = (update: Partial<Settings>) => act(() => props.onSave(update));

  return (
    <section>
      <h2>{t("live.title")}</h2>
      <div className="field">
        <label htmlFor="network">{t("live.mode")}</label>
        <select
          id="network"
          value={settings.network}
          onChange={(e) => save({ network: e.target.value as Settings["network"] })}
        >
          {(["ask", "automatic", "offline"] as const).map((mode) => (
            <option key={mode} value={mode}>
              {t(`live.${mode}`)}
            </option>
          ))}
        </select>
      </div>
      <p className="quiet">{t(`live.${settings.network}Note`)}</p>
      <div className="field">
        <label htmlFor="search">{t("live.search")}</label>
        <select
          id="search"
          value={settings.search ?? ""}
          onChange={(e) => save({ search: (e.target.value || null) as Settings["search"] })}
        >
          <option value="">{t("live.noSearch")}</option>
          {sources
            .filter((s) => s.kind === "search")
            .map((s) => (
              <option key={s.name} value={s.name}>
                {t(`live.source.${s.name}.name`)}
              </option>
            ))}
        </select>
      </div>
      <p className="quiet">
        {settings.search ? t(`live.source.${settings.search}.setup`) : t("live.searchNote")}
      </p>

      {settings.search === "searxng" && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void save({ searxng_url: address.trim() || null });
          }}
        >
          <div className="field">
            <label htmlFor="searxng">{t("live.address")}</label>
            <span className="measured">
              <input
                id="searxng"
                type="text"
                inputMode="url"
                placeholder="http://localhost:8888"
                maxLength={300}
                value={address}
                onChange={(e) => setAddress(e.target.value)}
              />
              <button disabled={address.trim() === (settings.searxng_url ?? "")}>
                {t("live.save")}
              </button>
            </span>
          </div>
          <label className="option">
            <input
              type="checkbox"
              checked={settings.searxng_local}
              onChange={(e) => save({ searxng_local: e.target.checked })}
            />
            {t("live.local")}
          </label>
          <p className="quiet">{t("live.localNote")}</p>
        </form>
      )}

      {chosen?.needs_key && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void act(async () => {
              await api.saveKey(chosen.name, key);
              setKey("");
              // The backend knows that there is a key now, so the settings are read again.
              await props.onSave({});
            });
          }}
        >
          <div className="field">
            <label htmlFor="key">{t("live.key")}</label>
            <span className="measured">
              <input
                id="key"
                type="password"
                autoComplete="off"
                spellCheck={false}
                placeholder={hasKey ? t("live.keySaved") : ""}
                value={key}
                onChange={(e) => setKey(e.target.value)}
              />
              <button disabled={key.trim().length < 8}>{t("live.save")}</button>
              {hasKey && (
                <button
                  type="button"
                  className="plain"
                  onClick={() =>
                    act(async () => {
                      await api.removeKey(chosen.name);
                      await props.onSave({});
                    })
                  }
                >
                  {t("live.removeKey")}
                </button>
              )}
            </span>
          </div>
          <p className="quiet">{t("live.keyNote")}</p>
        </form>
      )}

      {settings.search && ready && settings.network !== "offline" && (
        <div className="buttons">
          <button
            disabled={test === "testing"}
            onClick={() =>
              act(async () => {
                setTest("testing");
                const { results } = await api.testSearch();
                move(() => setTest(results));
              })
            }
          >
            {t(test === "testing" ? "live.testing" : "live.test")}
          </button>
          <span className="quiet" role="status">
            {typeof test === "number" && t("live.works", { count: test })}
          </span>
        </div>
      )}
      {problem && <ProblemText problem={problem} />}

      <OwnSources settings={settings} onChange={() => props.onSave({})} />

      <details>
        <summary>{t("live.sources")}</summary>
        <dl className="sources">
          {sources.map((source) => (
            <div key={source.name}>
              <dt>{t(`live.source.${source.name}.name`)}</dt>
              <dd>
                {t(`live.source.${source.name}.about`)}
                <span className="quiet">
                  {t("live.sends", { what: t(`live.source.${source.name}.sends`) })}{" "}
                  {!source.may_store && t("live.notStored")}
                </span>
                {source.terms_url && (
                  <WebLink url={source.terms_url}>{t("live.terms")}</WebLink>
                )}
              </dd>
            </div>
          ))}
        </dl>
      </details>
    </section>
  );
}
