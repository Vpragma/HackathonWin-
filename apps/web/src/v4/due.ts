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
  /** Фраза помощнику: что подготовить. */
  ask: string;
}

const DAY = 86_400_000;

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
    ask: t("v6.due.ask", { what }),
  };
}
