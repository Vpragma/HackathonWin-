import type { Api } from "../api";
import type { SpendingReport } from "../contracts/bank_money";
import { monthBounds, monthsBack, type Period } from "./num";

/**
 * О каком месяце говорить: в текущем месяце операций ещё нет — речь о прошлом («Траты в декабре 0,00» первого декабря ничего
 * не говорят). Прошлый месяц — целиком, текущий — по сегодня. `days` — дни операций банка, «ГГГГ-ММ-ДД».
 */
export function talkMonth(today: string, days: readonly string[]): Period {
  const month = today.slice(0, 7);
  if (days.some((day) => day.slice(0, 7) === month)) return { from: `${month}-01`, to: today };
  return monthBounds(monthsBack(today, 2).slice(0, 7));
}

/** Траты этого месяца разговора. Суммы и число трат считает банк; период и отчёт — всегда из одного ответа. */
export interface TalkSpending {
  period: Period;
  report: SpendingReport;
}

/**
 * Операций этого месяца в последних движениях нет — ещё раз спрашиваем сам банк: траты могли быть с другого счёта. Есть —
 * говорим о текущем, нет — о прошлом.
 */
export async function loadTalkSpending(api: Pick<Api, "money">, token: string, today: string, days: readonly string[]): Promise<TalkSpending> {
  const now: Period = { from: `${today.slice(0, 7)}-01`, to: today };
  const period = talkMonth(today, days);
  const current = await api.money.spending(token, now.from, now.to, "category");
  if (period.from === now.from || current.count > 0) return { period: now, report: current };
  return { period, report: await api.money.spending(token, period.from, period.to, "category") };
}
