import { useState } from "react";
import type { BatchRow } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { formatMoney } from "../format/money";
import { t } from "../texts";
import "./batch.css";

type Item = { counterparty_id?: unknown; amount?: unknown; purpose?: unknown };
type Payee = { id?: unknown; name?: unknown; unp?: unknown };

export interface BatchLine {
  key: string;
  /** Номер строки в файле; у пакета не из файла его нет. */
  row: number | null;
  payee: string;
  unp: string;
  amount: string;
  purpose: string;
  note: string;
  level: "ok" | "warning" | "failed";
}

const str = (v: unknown): string => (v === null || v === undefined ? "" : String(v));
const FIRST = 6;

/**
 * Платежи пакета. Кому, сколько и за что — из самого документа банка: это и подписывает человек, и это входит в
 * отпечаток. От помощника — только номер строки в файле и пометка, и только пока состав пакета тот же, что он готовил.
 */
export function batchLines(doc: Document, rows: BatchRow[] = []): BatchLine[] {
  if (doc.type !== "payment_batch") return [];
  const details = (doc.details ?? {}) as { items?: unknown; payees?: unknown };
  const items = Array.isArray(details.items) ? (details.items as Item[]) : [];
  const payees = new Map((Array.isArray(details.payees) ? (details.payees as Payee[]) : []).map((p) => [str(p.id), p]));
  const taken = rows.filter((r) => r.taken);
  const paired = taken.length === items.length;
  return items.map((item, i) => {
    const payee = payees.get(str(item.counterparty_id));
    const mark = paired ? taken[i] : undefined;
    return {
      key: `${i}-${str(item.counterparty_id)}`,
      row: mark?.row ?? null,
      payee: str(payee?.name),
      unp: str(payee?.unp),
      amount: formatMoney(str(item.amount), doc.currency ?? "BYN"),
      purpose: str(item.purpose),
      note: mark?.note_text ?? "",
      level: mark?.level ?? "ok",
    };
  });
}

/** Строки файла, которые в пакет не вошли: номер, что в файле и почему. */
export function leftRows(rows: BatchRow[] = []): BatchRow[] {
  return rows.filter((r) => !r.taken);
}

function Note({ text, level }: { text: string; level: string }) {
  return (
    <span className="batch__note" data-level={level}>
      <Icon name={level === "failed" ? "stop" : "alert"} size={14} />
      <BankText value={text} />
    </span>
  );
}

function More({ count, total, onClick }: { count: number; total: number; onClick: () => void }) {
  if (total <= count) return null;
  return (
    <button type="button" className="button button--text batch__more" onClick={onClick}>
      {t("sign.batch.show_all", { count: String(total) })}
    </button>
  );
}

/** Таблица строк в карточке пакета: что подписывает человек и что осталось за пакетом. */
export function BatchRows({ doc, rows = [] }: { doc: Document; rows?: BatchRow[] }) {
  const [all, setAll] = useState(false);
  const [allLeft, setAllLeft] = useState(false);
  const lines = batchLines(doc, rows);
  const left = leftRows(rows);
  if (!lines.length && !left.length) return null;
  const shown = all ? lines : lines.slice(0, FIRST);
  const shownLeft = allLeft ? left : left.slice(0, FIRST);
  return (
    <div className="batch">
      {lines.length ? (
        <table className="batch__table">
          <caption className="batch__title">{t("sign.batch.title", { count: String(lines.length) })}</caption>
          <thead className="visually-hidden">
            <tr>
              <th scope="col">{t("sign.batch.col_payee")}</th>
              <th scope="col">{t("sign.batch.col_amount")}</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((line) => (
              <tr key={line.key} className="batch__row" data-level={line.level}>
                <td className="batch__who">
                  <span className="batch__payee">
                    <BankText value={line.payee || t("sign.batch.no_name")} />
                  </span>
                  <span className="batch__sub">
                    <BankText value={line.purpose} />
                  </span>
                  <span className="batch__sub">
                    {line.row !== null ? <span className="batch__n">{t("sign.batch.row", { row: String(line.row) })}</span> : null}
                    {line.unp ? <span className="num">{t("sign.batch.unp", { unp: line.unp })}</span> : null}
                  </span>
                  {line.note ? <Note text={line.note} level={line.level} /> : null}
                </td>
                <td className="batch__sum amount">{line.amount}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      <More count={shown.length} total={lines.length} onClick={() => setAll(true)} />
      {left.length ? (
        <div className="batch__left" role="group" aria-label={t("sign.batch.left_title", { count: String(left.length) })}>
          <p className="batch__title">{t("sign.batch.left_title", { count: String(left.length) })}</p>
          <ul>
            {shownLeft.map((r) => (
              <li key={r.row} className="batch__row" data-level={r.level}>
                <span className="batch__who">
                  <span className="batch__payee">
                    <span className="batch__n">{t("sign.batch.row", { row: String(r.row) })}</span>
                    <BankText value={r.payee_text || "—"} />
                  </span>
                  {r.note_text ? <Note text={r.note_text} level={r.level ?? "warning"} /> : null}
                </span>
                <span className="batch__sum amount">
                  <BankText value={r.amount_text} />
                </span>
              </li>
            ))}
          </ul>
          <More count={shownLeft.length} total={left.length} onClick={() => setAllLeft(true)} />
        </div>
      ) : null}
    </div>
  );
}
