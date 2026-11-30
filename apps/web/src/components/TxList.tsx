import type { Transaction } from "../contracts/bank";
import { categoryIcon, categoryKey, categoryLabel, categoryReason } from "../format/category";
import { formatDate } from "../format/date";
import { t } from "../texts";
import { BankText } from "./BankText";
import { Duo, duoOf } from "../v4/Duo";
import { Money } from "./Money";

const dayFmt = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Minsk", day: "numeric", month: "long" });
const isoDay = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Minsk", year: "numeric", month: "2-digit", day: "2-digit" });

/** День операции «ГГГГ-ММ-ДД» по Минску: дата без времени берётся как есть. */
export function dayOf(iso: string): string {
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso.slice(0, 10) : isoDay.format(d);
}

/** «Сегодня», «Вчера» или «27 ноября» — заголовок группы операций. */
export function dayLabel(day: string, now: Date = new Date()): string {
  const today = isoDay.format(now);
  const yesterday = isoDay.format(new Date(now.getTime() - 86_400_000));
  if (day === today) return t("lists.today");
  if (day === yesterday) return t("lists.yesterday");
  const [y, m, d] = day.split("-").map(Number);
  if (!y || !m || !d) return formatDate(day);
  const label = dayFmt.format(new Date(Date.UTC(y, m - 1, d, 12)));
  return y === now.getFullYear() ? label : `${label} ${y}`;
}

export function groupByDay(items: Transaction[]): { day: string; items: Transaction[] }[] {
  const groups: { day: string; items: Transaction[] }[] = [];
  for (const tr of items) {
    const day = dayOf(tr.booked_at);
    const last = groups[groups.length - 1];
    if (last && last.day === day) last.items.push(tr);
    else groups.push({ day, items: [tr] });
  }
  return groups;
}

/**
 * Операции группами по дням (docs/11, раздел 4, п. 7): значок и цвет категории, название продавца или
 * контрагента, под ним — категория и назначение; сумма табличными цифрами, поступление — с «+» и зелёным.
 */
export function TxList({ items, limit, compact = false, reasons = false, now }: { items: Transaction[]; limit?: number; compact?: boolean; reasons?: boolean; now?: Date }) {
  const shown = limit ? items.slice(0, limit) : items;
  if (shown.length === 0) return <p className="empty">{t("home.transactions_empty")}</p>;
  return (
    <div className="tx" data-compact={compact ? "true" : undefined}>
      {groupByDay(shown).map((group) => (
        <section key={group.day} className="tx__group">
          <h3 className="tx__day">
            <time dateTime={group.day}>{dayLabel(group.day, now)}</time>
          </h3>
          <ul className="tx__rows">
            {group.items.map((tr) => {
              const key = categoryKey(tr.spending ?? tr.category, tr.direction);
              const reason = reasons ? categoryReason(tr.spending_reason) : null;
              const name = tr.counterparty_name || tr.purpose || categoryLabel(key);
              return (
                <li key={tr.id} className="tx__row">
                  <span className="icon-tile" data-cat={key}>
                    <Duo name={duoOf(categoryIcon(key))} size={20} />
                  </span>
                  <span className="tx__who">
                    <BankText className="tx__name" value={name} />
                    <span className="tx__meta">
                      <span className="tx__cat">{categoryLabel(key)}</span>
                      {reason ? <span className="tx__reason visually-hidden"> ({reason})</span> : null}
                      {!compact && tr.purpose && tr.purpose !== name ? (
                        <>
                          <span className="tx__sep"> · </span>
                          <BankText className="tx__purpose" value={tr.purpose} />
                        </>
                      ) : null}
                    </span>
                  </span>
                  <Money amount={tr.amount} currency={tr.currency} direction={tr.direction === "credit" ? "in" : "out"} className="tx__amount" />
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
