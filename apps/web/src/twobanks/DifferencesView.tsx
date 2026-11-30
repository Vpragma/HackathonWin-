import { useState } from "react";
import { bankName } from "../bankChoice";
import { BankMark, Icon } from "../components/Icon";
import { t } from "../texts";
import { reportLine, type DifferenceGroup, type GroupKey } from "./differences";
import type { BanksReport } from "./types";
import { BANKS } from "./useTwoBanks";

/** Сколько строк раздела видно сразу; остальные — по кнопке «Ещё». */
const FEW: Partial<Record<GroupKey, number>> = { fees: 4, documents: 4 };
/** Что слева: два столбца одной высоты помещаются в экран проектора без прокрутки. */
const LEFT: ReadonlySet<GroupKey> = new Set<GroupKey>(["format", "fees"]);

export function Differences({ groups, report, failed, onRetry }: { groups: DifferenceGroup[]; report: BanksReport | null; failed: boolean; onRetry: () => void }) {
  const [open, setOpen] = useState<readonly GroupKey[]>([]);
  const notice = failed ? (
    <div className="notice notice--danger" role="alert">
      <p>{t("twobanks.errors.silent")}</p>
      <button type="button" className="button button--secondary" onClick={onRetry}>
        {t("actions.retry")}
      </button>
    </div>
  ) : null;
  if (!groups.length) {
    return (
      notice ?? (
        <p className="tb-empty" role="status">
          {t("twobanks.diff.loading")}
        </p>
      )
    );
  }
  const table = (g: DifferenceGroup) => {
    const rows = open.includes(g.key) ? g.rows : g.rows.slice(0, FEW[g.key]);
    return (
      <section key={g.key} className="tb-group" data-group={g.key} aria-labelledby={`tb-group-${g.key}`}>
        <table className="tb-table">
          <thead>
            <tr>
              <th scope="col" id={`tb-group-${g.key}`} className="tb-table__group">
                {t(`twobanks.diff.groups.${g.key}`)}
              </th>
              {BANKS.map((id) => (
                <th key={id} scope="col">
                  <span className="tb-table__bank">
                    <BankMark bank={id} size={18} />
                    {bankName(id)}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.what}>
                <th scope="row">{r.what}</th>
                <td data-code={g.key === "format" ? "true" : undefined}>{r.a}</td>
                <td data-code={g.key === "format" ? "true" : undefined}>{r.b}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length < g.rows.length ? (
          <button type="button" className="tb-more" onClick={() => setOpen((prev) => [...prev, g.key])}>
            {t("twobanks.diff.more", { count: String(g.rows.length - rows.length) })}
          </button>
        ) : null}
      </section>
    );
  };
  return (
    <>
      {notice}
      <div className="tb-diff">
        <div>
          {groups.filter((g) => LEFT.has(g.key)).map(table)}
          {report?.adapter.items.length ? (
            <section className="tb-group" data-group="files" aria-labelledby="tb-group-files">
              <table className="tb-table">
                <thead>
                  <tr>
                    <th scope="col" id="tb-group-files" className="tb-table__group">
                      {t("twobanks.diff.files")}
                    </th>
                    <th scope="col">{t("twobanks.diff.lines")}</th>
                  </tr>
                </thead>
                <tbody>
                  {report.adapter.items.map((x) => (
                    <tr key={x.path}>
                      <th scope="row" data-code="true">
                        {x.path}
                      </th>
                      <td className="num">{x.lines}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          ) : null}
        </div>
        <div>{groups.filter((g) => !LEFT.has(g.key)).map(table)}</div>
      </div>
    </>
  );
}

/** Строка итога: числа посчитал код по файлам, здесь только слова. */
export function Total({ report }: { report: BanksReport }) {
  const line = reportLine(report);
  return (
    <footer className="tb-total">
      <Icon name="check" size={24} />
      <p>
        <span>{line.adapter}</span> <strong>{line.core}</strong>
      </p>
    </footer>
  );
}
