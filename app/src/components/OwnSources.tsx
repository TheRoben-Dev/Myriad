import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type Leaf, type NewSource, type Problem, type Settings } from "../api";
import { change as move } from "../motion";
import { asProblem, ProblemText } from "./ProblemText";

type Draft = Omit<NewSource, "path" | "unit" | "key"> & { unit: string; key: string };
const EMPTY: Draft = { name: "", url: "", key_in: null, header: "Authorization", key: "", unit: "", local: false };
const SHOWN = 12;

/** `prices › 1 › amount`, counted from one as people do. */
const pathText = (path: Leaf["path"], last: string) =>
  path.map((p) => (p === -1 ? last : typeof p === "number" ? p + 1 : p)).join(" › ");

/** Addresses that answer with data, such as a price service or a sensor at home. The user picks the value
 * from what the address answers, so nobody has to know how the answer is built. */
export function OwnSources(props: { settings: Settings; onChange: () => Promise<void> }) {
  const { t } = useTranslation();
  const { custom, network } = props.settings;
  const [draft, setDraft] = useState(EMPTY);
  const [adding, setAdding] = useState(false);
  const [values, setValues] = useState<Leaf[] | null>(null);
  const [chosen, setChosen] = useState<number | null>(null);
  const [search, setSearch] = useState("");
  const [looking, setLooking] = useState(false);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);

  // Another address has other values, so what was found no longer counts.
  const write = (update: Partial<Draft>, same = false) => {
    setDraft((all) => ({ ...all, ...update }));
    if (!same) {
      setValues(null);
      setChosen(null);
    }
  };
  const act = async (action: () => Promise<unknown>) => {
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem(asProblem(error));
    }
  };
  const source = (): NewSource => ({
    ...draft,
    name: draft.name.trim(),
    url: draft.url.trim(),
    key: draft.key_in ? draft.key : null,
    unit: draft.unit.trim() || null,
  });
  const close = () =>
    move(() => {
      setAdding(false);
      setDraft(EMPTY);
      setValues(null);
      setChosen(null);
      setSearch("");
    });
  const ready =
    draft.name.trim().length > 1 && draft.url.trim() !== "" && (!draft.key_in || draft.key.trim() !== "");
  const label = (leaf: Leaf) => pathText(leaf.path, t("own.last")) || t("own.whole");
  const matching = (values ?? [])
    .map((leaf, index) => ({ leaf, index }))
    .filter(({ leaf }) =>
      `${label(leaf)} ${leaf.value}`.toLowerCase().includes(search.trim().toLowerCase()),
    );

  return (
    <section className="own">
      <h3>{t("own.title")}</h3>
      <p className="quiet">{t("own.intro")}</p>
      {custom.length > 0 && (
        <ul>
          {custom.map((item) => (
            <li key={item.id}>
              <span>
                <strong>{item.name}</strong>
                <span className="mono quiet">{item.url}</span>
              </span>
              {confirming === item.id ? (
                <span className="confirm">
                  <button autoFocus onClick={() => setConfirming(null)}>
                    {t("home.cancel")}
                  </button>
                  <button
                    className="danger"
                    onClick={() =>
                      act(async () => {
                        await api.removeSource(item.id);
                        setConfirming(null);
                        await props.onChange();
                      })
                    }
                  >
                    {t("own.confirm")}
                  </button>
                </span>
              ) : (
                <button
                  className="plain"
                  aria-label={t("files.removeThis", { name: item.name })}
                  onClick={() => setConfirming(item.id)}
                >
                  {t("files.remove")}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {!adding && <button onClick={() => move(() => setAdding(true))}>{t("own.add")}</button>}
      {adding && (
        <form
          className="arrive"
          onSubmit={(event) => {
            event.preventDefault();
            void act(async () => {
              if (chosen === null || !values) {
                setLooking(true);
                try {
                  const found = await api.lookAtSource(source());
                  move(() => setValues(found.values));
                } finally {
                  setLooking(false);
                }
                return;
              }
              await api.addSource({ ...source(), path: values[chosen].path });
              close();
              await props.onChange();
            });
          }}
        >
          <div className="field">
            <label htmlFor="own-name">{t("own.name")}</label>
            <input
              id="own-name"
              type="text"
              autoFocus
              maxLength={80}
              placeholder={t("own.nameExample")}
              value={draft.name}
              onChange={(e) => write({ name: e.target.value }, true)}
            />
          </div>
          <div className="field">
            <label htmlFor="own-url">{t("live.address")}</label>
            <span className="measured">
              <input
                id="own-url"
                type="text"
                inputMode="url"
                spellCheck={false}
                placeholder="https://"
                maxLength={1000}
                value={draft.url}
                onChange={(e) => write({ url: e.target.value })}
              />
            </span>
          </div>
          <div className="field">
            <label htmlFor="own-key-in">{t("own.keyIn")}</label>
            <select
              id="own-key-in"
              value={draft.key_in ?? ""}
              onChange={(e) => write({ key_in: (e.target.value || null) as NewSource["key_in"] })}
            >
              <option value="">{t("own.key_none")}</option>
              <option value="header">{t("own.key_header")}</option>
              <option value="address">{t("own.key_address")}</option>
            </select>
          </div>
          {draft.key_in && (
            <div className="arrive">
              {draft.key_in === "header" && (
                <div className="field">
                  <label htmlFor="own-header">{t("own.header")}</label>
                  <input
                    id="own-header"
                    type="text"
                    spellCheck={false}
                    maxLength={60}
                    value={draft.header}
                    onChange={(e) => write({ header: e.target.value })}
                  />
                </div>
              )}
              <div className="field">
                <label htmlFor="own-key">{t("live.key")}</label>
                <input
                  id="own-key"
                  type="password"
                  autoComplete="off"
                  spellCheck={false}
                  value={draft.key}
                  onChange={(e) => write({ key: e.target.value })}
                />
              </div>
              <p className="quiet">
                {t([`own.keyNote_${draft.key_in}`], { place: "{key}" })} {t("live.keyNote")}
              </p>
            </div>
          )}
          <label className="option">
            <input
              type="checkbox"
              checked={draft.local}
              onChange={(e) => write({ local: e.target.checked })}
            />
            {t("live.local")}
          </label>
          {values && (
            <fieldset className="values arrive">
              <legend className="label">{t("own.which")}</legend>
              {values.length > SHOWN && (
                <input
                  type="search"
                  aria-label={t("own.filter")}
                  placeholder={t("own.filter")}
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              )}
              {matching.slice(0, SHOWN).map(({ leaf, index }) => (
                <label key={index} className="option">
                  <input
                    type="radio"
                    name="own-value"
                    checked={chosen === index}
                    onChange={() => move(() => setChosen(index))}
                  />
                  <span>
                    <strong>{leaf.value}</strong> <span className="quiet">{label(leaf)}</span>
                  </span>
                </label>
              ))}
              {matching.length === 0 && <p className="quiet">{t("own.none")}</p>}
              {matching.length > SHOWN && (
                <p className="quiet">{t("own.more", { count: matching.length - SHOWN })}</p>
              )}
            </fieldset>
          )}
          {values && chosen !== null && typeof values[chosen].value === "number" && (
            <div className="field arrive">
              <label htmlFor="own-unit">{t("own.unit")}</label>
              <input
                id="own-unit"
                type="text"
                maxLength={40}
                placeholder={t("own.unitExample")}
                value={draft.unit}
                onChange={(e) => write({ unit: e.target.value }, true)}
              />
            </div>
          )}
          {problem && <ProblemText problem={problem} />}
          {network === "offline" && <p className="quiet">{t("problems.offline")}</p>}
          <div className="buttons">
            <button
              className="primary"
              disabled={!ready || looking || network === "offline" || (values !== null && chosen === null)}
            >
              {t(looking ? "own.looking" : chosen === null ? "own.look" : "live.save")}
            </button>
            <button type="button" onClick={close}>
              {t("home.cancel")}
            </button>
          </div>
        </form>
      )}
      {!adding && problem && <ProblemText problem={problem} />}
    </section>
  );
}
