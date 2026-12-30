import { open } from "@tauri-apps/plugin-dialog";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  RequestProblem,
  type Model,
  type Models,
  type Problem,
  type TestResult,
} from "../api";
import { duration, gigabytes, speed } from "../format";

const REFRESH_MS = 1000;
const CONTEXTS = [4096, 8192, 16384, 32768, 65536, 131072];
const MIB = 1024 ** 2;

/** Runs an action, refreshes the list, and shows a problem next to `place`. */
type Act = (place: string, action: () => Promise<unknown>) => Promise<void>;

export function ModelsScreen() {
  const { t, i18n } = useTranslation();
  const language = i18n.language;
  const [data, setData] = useState<Models | null>(null);
  const [failed, setFailed] = useState(false);
  const [problem, setProblem] = useState<{ place: string; problem: Problem } | null>(null);
  const newest = useRef(0);

  const refresh = useCallback(async () => {
    // An older answer that arrives late must not replace a newer one.
    const number = ++newest.current;
    try {
      const models = await api.models();
      if (number === newest.current) setData(models);
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    let timer = 0;
    let stopped = false;
    let first = true;
    const loop = async () => {
      // A covered window is only read once, so the page is never empty.
      if (first || !document.hidden) await refresh();
      first = false;
      if (!stopped) timer = window.setTimeout(loop, REFRESH_MS);
    };
    void loop();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [refresh]);

  const act: Act = async (place, action) => {
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem({
        place,
        problem:
          error instanceof RequestProblem
            ? error.problem
            : { code: "other", detail: String(error), values: {} },
      });
    }
    await refresh();
  };

  const names = new Map(data?.models.map((m) => [m.id, m.name]));
  const show = (found: Problem | null | undefined) =>
    found && <ProblemText problem={found} names={names} />;
  const at = (place: string) => show(problem?.place === place ? problem.problem : null);

  if (!data) {
    return (
      <>
        <h1>{t("models.title")}</h1>
        {failed && (
          <p className="problem" role="alert">
            {t("models.loadFailed")}
          </p>
        )}
      </>
    );
  }

  const best = data.models.find((m) => m.id === data.recommended);
  const rows = best ? [best, ...data.models.filter((m) => m !== best)] : data.models;
  const memory = gigabytes(data.memory_total, "memory", language);
  const free =
    data.folder_free === null ? "?" : gigabytes(data.folder_free, "storage", language);

  return (
    <>
      <h1>{t("models.title")}</h1>
      <p className="quiet">{t("models.intro")}</p>
      {failed && (
        <p className="problem" role="alert">
          {t("models.loadFailed")}
        </p>
      )}

      <Now data={data} names={names} act={act}>
        {show(data.runtime.error)}
        {at("now")}
      </Now>

      <h2>{t("models.list")}</h2>
      <p>{best ? t("models.why", { name: best.name, memory }) : t("models.none", { memory })}</p>
      <ul className="models">
        {rows.map((model) => (
          <Row
            key={model.id}
            model={model}
            recommended={model.id === data.recommended}
            free={free}
            loadable={!data.runtime.busy && !["loading", "unloading"].includes(data.runtime.state)}
            act={act}
          >
            {show(model.error)}
            {at(model.id)}
          </Row>
        ))}
      </ul>

      <h2>{t("models.import")}</h2>
      <p className="quiet">{t("models.importNote")}</p>
      <button
        onClick={() =>
          act("import", async () => {
            const path = await open({
              filters: [{ name: t("models.importFilter"), extensions: ["gguf"] }],
            });
            if (path) await api.importModel(path);
          })
        }
      >
        {t("models.import")}
      </button>
      {at("import")}

      <h2>{t("models.storage")}</h2>
      <p>
        {t("models.used", { used: gigabytes(data.folder_used, "storage", language), free })}
      </p>
      <p>
        {t("models.folder")} <span className="mono quiet">{data.folder}</span>
      </p>
      <p className="quiet">{t("models.folderNote")}</p>
      <div className="buttons">
        <button
          onClick={() =>
            act("folder", async () => {
              const path = await open({ directory: true });
              if (path) await api.setModelFolder(path);
            })
          }
        >
          {t("models.changeFolder")}
        </button>
        {!data.folder_is_default && (
          <button onClick={() => act("folder", () => api.setModelFolder(null))}>
            {t("models.defaultFolder")}
          </button>
        )}
      </div>
      {at("folder")}
    </>
  );
}

function ProblemText({ problem, names }: { problem: Problem; names: Map<string, string> }) {
  const { t, i18n } = useTranslation();
  const { needed, free, suggestion } = problem.values;
  const size = (bytes?: number) => gigabytes(bytes ?? 0, "storage", i18n.language);
  return (
    <div className="problem" role="alert">
      <p>
        {t([`problems.${problem.code}`, "problems.other"], {
          needed: size(needed),
          free: size(free),
        })}{" "}
        {suggestion && t("problems.suggestion", { name: names.get(suggestion) ?? suggestion })}
      </p>
      {problem.detail && problem.detail !== problem.code && (
        <p className="mono quiet">{problem.detail}</p>
      )}
    </div>
  );
}

/** What is in memory right now. */
function Now(props: {
  data: Models;
  names: Map<string, string>;
  act: Act;
  children: React.ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const { runtime } = props.data;
  const [answer, setAnswer] = useState<TestResult | null>(null);
  const [testing, setTesting] = useState(false);
  const name = runtime.model_id ? (props.names.get(runtime.model_id) ?? "") : "";
  const number = new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 1 });

  // An answer belongs to the model that wrote it.
  useEffect(() => setAnswer(null), [runtime.model_id]);

  const test = () =>
    props.act("now", async () => {
      setAnswer(null);
      setTesting(true);
      try {
        setAnswer(await api.testModel(i18n.language));
      } finally {
        setTesting(false);
      }
    });

  const nothing = runtime.state === "unloaded" && !props.data.models.some((m) => m.path);
  const used = runtime.used_mib ?? runtime.need_mib;
  const facts = runtime.state === "loaded" && [
    runtime.context && t("models.context", { tokens: number.format(runtime.context) }),
    used && t("models.uses", { memory: gigabytes(used * MIB, "memory", i18n.language) }),
    runtime.unload_in_seconds !== null &&
      t("models.idleIn", { time: duration(runtime.unload_in_seconds, i18n.language) }),
  ];

  return (
    <section className="now">
      <p role="status">
        <strong>{t(`models.now.${nothing ? "nothing" : runtime.busy ? "busy" : runtime.state}`, { name })}</strong>
      </p>
      {facts && <p className="quiet">{facts.filter(Boolean).join(", ")}.</p>}
      {runtime.state === "loaded" && runtime.tight && <p>{t("models.tight")}</p>}
      {runtime.notices.map((notice) => (
        <p key={notice.code}>
          {t(`models.notice.${notice.code}`, {
            from: notice.from && number.format(notice.from),
            to: number.format(notice.to ?? 0),
          })}
        </p>
      ))}
      {props.children}
      {(runtime.state === "loaded" || runtime.state === "loading") && (
        <div className="buttons">
          {runtime.state === "loaded" && (
            <button disabled={testing || runtime.busy} onClick={test}>
              {t("models.test")}
            </button>
          )}
          <button disabled={runtime.busy} onClick={() => props.act("now", api.unloadModel)}>
            {t(runtime.state === "loading" ? "models.stopLoading" : "models.unload")}
          </button>
        </div>
      )}
      <div aria-live="polite">
        {testing && <p className="quiet">{t("models.testing")}</p>}
        {answer && (
          <blockquote>
            <p>{answer.text}</p>
            {answer.tokens_per_second !== null && (
              <p className="quiet">
                {t("models.speed", {
                  tokens: answer.tokens,
                  speed: number.format(answer.tokens_per_second),
                })}
              </p>
            )}
          </blockquote>
        )}
      </div>
    </section>
  );
}

function Row(props: {
  model: Model;
  recommended: boolean;
  free: string;
  loadable: boolean;
  act: Act;
  children: React.ReactNode;
}) {
  const { model, act } = props;
  const { t, i18n } = useTranslation();
  const [asking, setAsking] = useState<"download" | "delete" | null>(null);
  const [context, setContext] = useState("");
  const [layers, setLayers] = useState("");
  const { name, state, progress } = model;
  const known = model.source === "catalog" ? model : null;
  const size = gigabytes(model.size, "storage", i18n.language);
  const tokens = new Intl.NumberFormat(i18n.language);

  const run = (action: () => Promise<unknown>) => {
    setAsking(null);
    return act(model.id, action);
  };
  const download = () => run(() => api.modelAction(model.id, "download"));
  const load = () =>
    run(() =>
      api.loadModel(model.id, {
        context: context ? Number(context) : null,
        gpu_layers: layers === "" ? null : Number(layers),
      }),
    );
  const button = (text: string, onClick: () => void, extra = {}) => (
    <button aria-label={`${text}: ${name}`} onClick={onClick} {...extra}>
      {text}
    </button>
  );
  const started = state === "paused" || (state === "error" && !!progress?.done);

  return (
    <li>
      <div className="model">
        <div>
          <h3>
            {name} {props.recommended && <span className="tag">{t("models.recommended")}</span>}
          </h3>
          <p className="quiet">
            {known
              ? t("models.facts", {
                  size,
                  memory: gigabytes(known.memory_mib * MIB, "memory", i18n.language),
                })
              : t("models.factsImport", { size })}
          </p>
          {known && !known.fits && (
            <p className="quiet">
              {t("models.tooLarge", { memory: `${known.min_memory_gb} GB` })}
            </p>
          )}
          {known?.tested === "header" && <p className="quiet">{t("models.untested")}</p>}
        </div>
        <span className={`state ${state}`}>{t(`models.state.${state}`)}</span>
      </div>

      {progress && state !== "error" && (
        <div className="progress">
          <progress
            aria-label={`${t(`models.state.${state}`)}: ${name}`}
            max={model.size}
            value={progress.done}
          />
          <span className="quiet">
            {[
              t("models.progress", {
                done: gigabytes(progress.done, "storage", i18n.language),
                size,
              }),
              state === "downloading" &&
                progress.speed !== null &&
                speed(progress.speed, i18n.language),
              state === "downloading" &&
                progress.seconds_left !== null &&
                t("models.left", { time: duration(progress.seconds_left, i18n.language) }),
            ]
              .filter(Boolean)
              .join(", ")}
          </span>
        </div>
      )}
      {props.children}

      {asking === "download" && known && (
        <div className="ask">
          <p>{t("models.confirm", { size, repo: known.repo, free: props.free })}</p>
          <p>
            {t("models.license", { license: known.license })}{" "}
            <span className="mono">{known.license_url}</span>
          </p>
          <div className="buttons">
            <button autoFocus onClick={() => setAsking(null)}>
              {t("models.cancel")}
            </button>
            <button className="primary" onClick={download}>
              {t("models.startDownload", { size })}
            </button>
          </div>
        </div>
      )}
      {asking === "delete" && (
        <div className="ask">
          <p>{t(known ? "models.deleteConfirm" : "models.removeConfirm", { name, size })}</p>
          <div className="buttons">
            <button autoFocus onClick={() => setAsking(null)}>
              {t("models.cancel")}
            </button>
            <button className="danger" onClick={() => run(() => api.deleteModel(model.id))}>
              {t(known ? "models.deleteNow" : "models.remove")}
            </button>
          </div>
        </div>
      )}

      {!asking && (
        <div className="buttons">
          {(state === "not_installed" || (state === "missing" && known)) &&
            button(t("models.download"), () => setAsking("download"))}
          {state === "downloading" &&
            button(t("models.pause"), () => run(() => api.modelAction(model.id, "pause")))}
          {state === "paused" && button(t("models.resume"), download)}
          {state === "error" && known && !model.path && button(t("models.retry"), download)}
          {started &&
            button(t("models.cancelDownload"), () =>
              run(() => api.modelAction(model.id, "cancel")),
            )}
          {(state === "ready" || (state === "error" && model.path)) &&
            button(t("models.load"), load, { disabled: !props.loadable })}
          {["ready", "missing", "loaded"].includes(state) &&
            button(t(known ? "models.delete" : "models.remove"), () => setAsking("delete"), {
              disabled: !props.loadable,
            })}
        </div>
      )}

      {state === "ready" && !asking && (
        <details>
          <summary>{t("models.options")}</summary>
          <p className="quiet">{t("models.optionsNote")}</p>
          <div className="field">
            <label htmlFor={`context-${model.id}`}>{t("models.contextChoice")}</label>
            <select
              id={`context-${model.id}`}
              value={context}
              onChange={(e) => setContext(e.target.value)}
            >
              <option value="">{t("models.automatic")}</option>
              {CONTEXTS.filter((n) => !model.context_limit || n <= model.context_limit).map(
                (n) => (
                  <option key={n} value={n}>
                    {tokens.format(n)}
                  </option>
                ),
              )}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`layers-${model.id}`}>{t("models.layers")}</label>
            <input
              id={`layers-${model.id}`}
              type="number"
              min={0}
              max={1000}
              placeholder={t("models.automatic")}
              value={layers}
              onChange={(e) => setLayers(e.target.value)}
            />
          </div>
        </details>
      )}
    </li>
  );
}
