import type { Document } from "../contracts/bank";

const isZero = (amount: string | null | undefined) => !amount || /^-?0+(\.0+)?$/.test(amount);

/**
 * Главное число документа — сколько спишется: сумма вместе с комиссией, а у заявки без суммы — её плата (справка: круг 3, А14:
 * на одной карточке стояли «Деньги не списываются» и «Плата 5,00 BYN», и их сняли). Не спишется ничего — null.
 */
export function mainMoney(doc: Pick<Document, "amount" | "fee" | "total_debit">): { amount: string; fee: boolean } | null {
  const sum = doc.total_debit ?? doc.amount;
  if (sum && !isZero(sum)) return { amount: sum, fee: false };
  return doc.fee && !isZero(doc.fee) ? { amount: doc.fee, fee: true } : null;
}
