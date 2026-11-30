import type { Obligation } from "../contracts/bank";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { hasText, t } from "../texts";

/**
 * Что помощник заметил по датам: ближайший обязательный платёж на неделю вперёд (проверка вида v6, правка 3). Сумма и
 * срок — из календаря банка; слова складывает код.
 */
export interface Due {
  id: string;
  when: "today" | "late" | "soon";
  line: string;
  /** То же по частям — крупной карточкой на телефоне: срок, сумма, что платим. */
  label: string;
  amount: string;
  /** Сумма строкой API — крупным числом на листе. */
  sum: string;
  currency: string;
  /** Голосом помощника, одной фразой: «Сегодня последний день взносов в ФСЗН». */
  voice: string;
  what: string;
  /** Полное назначение из календаря банка и кому платёж — на бланке. */
  full: string;
  payee: string | null;
  date: string;
  /** Фраза помощнику: что подготовить. */
  ask: string;
}

const DAY = 86_400_000;

/** «Взносы в ФСЗН…» → «взносы в ФСЗН…»; сокращение в начале («ФСЗН, взносы») остаётся как есть. */
const lower = (text: string): string => (/^[А-ЯЁ][а-яё]/.test(text) ? text.charAt(0).toLowerCase() + text.slice(1) : text);

export function nearestDue(obligations: Obligation[], today: string): Due | null {
  const next = obligations.filter((o) => o.status !== "paid").sort((a, b) => a.due_date.localeCompare(b.due_date))[0];
  if (!next) return null;
  const days = Math.round((Date.parse(`${next.due_date}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / DAY);
  if (Number.isNaN(days) || days > 7) return null;
  const when = days === 0 ? "today" : days < 0 ? "late" : "soon";
  const key = `v6.due.kinds.${next.kind}`;
  const what = hasText(key) ? t(key) : next.title;
  return {
    id: next.id,
    when,
    line: t(`v6.due.${when}`, { what, amount: formatMoney(next.amount, next.currency ?? "BYN"), date: formatDate(next.due_date) }),
    label: t(`v6.due.label_${when}`, { date: formatDate(next.due_date) }),
    amount: formatMoney(next.amount, next.currency ?? "BYN"),
    sum: next.amount,
    currency: next.currency ?? "BYN",
    voice: t(`v7.due.${when}`, { of: hasText(`v7.due.of.${next.kind}`) ? t(`v7.due.of.${next.kind}`) : t("v7.due.of.other"), date: formatDate(next.due_date) }),
    what: what.charAt(0).toUpperCase() + what.slice(1),
    full: next.title || what.charAt(0).toUpperCase() + what.slice(1),
    payee: next.kind === "fszn" || next.kind === "tax" ? t(`v7.due.payee.${next.kind}`) : null,
    date: formatDate(next.due_date),
    // полным именем из календаря банка: обязательных платежей с одним словом «налог» бывает два, и помощник спросил бы, какой
    ask: t("v6.due.ask", { what: lower(next.title || what) }),
  };
}
