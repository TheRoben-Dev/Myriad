import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type Hardware } from "../api";
import { gigabytes } from "../format";

export function Computer() {
  const { t, i18n } = useTranslation();
  const [found, setFound] = useState<Hardware | null>(null);
  const [failed, setFailed] = useState(false);

  const refresh = useCallback(() => {
    setFailed(false);
    api.hardware().then(setFound, () => setFailed(true));
  }, []);
  useEffect(refresh, [refresh]);

  const memory = (bytes: number) => gigabytes(bytes, "memory", i18n.language);
  const storage = (bytes: number) => gigabytes(bytes, "storage", i18n.language);
  const cores = (count: number | null) => count !== null && t("computer.cores", { count });

  const rows: [string, string | null, string | false | null][] = found
    ? [
        ["system", `${found.os} ${found.os_version}`, found.arch],
        ["processor", found.cpu, cores(found.cpu_cores)],
        [
          "graphics",
          found.gpu && found.gpu.name,
          found.gpu && [cores(found.gpu.cores), found.gpu.backend].filter(Boolean).join(", "),
        ],
        [
          "memory",
          t("computer.available", {
            free: memory(found.memory_available),
            total: memory(found.memory_total),
          }),
          found.gpu?.unified_memory ? t("computer.shared") : null,
        ],
        [
          "storage",
          t("computer.free", { free: storage(found.disk_free), total: storage(found.disk_total) }),
          null,
        ],
      ]
    : [];

  return (
    <>
      <h1>{t("computer.title")}</h1>
      <p className="quiet">{t("computer.intro")}</p>
      {failed && (
        <p className="problem" role="alert">
          {t("computer.failed")}
        </p>
      )}
      <dl>
        {rows.map(([name, value, note]) => (
          <div key={name}>
            <dt>{t(`computer.${name}`)}</dt>
            <dd>
              {value ?? t("computer.unknown")}
              {note && <span className="quiet">{note}</span>}
            </dd>
          </div>
        ))}
      </dl>
      <button onClick={refresh}>{t("computer.refresh")}</button>
    </>
  );
}
