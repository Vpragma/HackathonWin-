import type { Transaction } from "../contracts/bank";
import { groupByDay } from "../components/TxList";

// Итог дня. Суммы приходят строками; складываются точно, в целых копейках (BigInt), без дробных чисел.

const AMOUNT = /^(-?)(\d+)(?:\.(\d{1,2}))?$/;

/** «1250.5» → 125050n; строка не по договору — null: такую сумму в итог не берём. */
export function toKop(amount: string): bigint | null {
  const m = AMOUNT.exec(amount.trim());
  if (!m) return null;
  const value = BigInt(m[2]) * 100n + BigInt((m[3] ?? "").padEnd(2, "0") || "0");
  return m[1] ? -value : value;
}

export function fromKop(value: bigint): string {
  const abs = value < 0n ? -value : value;
  return `${value < 0n ? "-" : ""}${abs / 100n}.${String(abs % 100n).padStart(2, "0")}`;
}

export interface Day {
  /** ГГГГ-ММ-ДД по Минску. */
  day: string;
  items: Transaction[];
  /** Пришло минус ушло; в дне разные валюты или сумма не по договору — итога нет. */
  total: string | null;
  currency: string;
}

/** Сумма поступлений минус сумма списаний. */
export function net(items: readonly Transaction[]): string | null {
  const currency = items[0]?.currency;
  let sum = 0n;
  for (const tr of items) {
    const value = toKop(tr.amount);
    if (value === null || tr.currency !== currency) return null;
    sum += tr.direction === "credit" ? value : -value;
  }
  return fromKop(sum);
}

/** Операции по дням с итогом каждого дня. */
export function byDays(items: Transaction[]): Day[] {
  return groupByDay(items).map((g) => ({ day: g.day, items: g.items, total: net(g.items), currency: g.items[0]?.currency ?? "BYN" }));
}

/** Самая большая из сумм: от неё — длина полос. */
export function largest(amounts: readonly string[]): string {
  return fromKop(amounts.reduce((max, x) => ((toKop(x) ?? 0n) > max ? toKop(x)! : max), 0n));
}

/** Доля для полосы, 0…100: только рисование. */
export function percent(part: string, whole: string): number {
  const a = toKop(part);
  const b = toKop(whole);
  if (a === null || b === null || b <= 0n) return 0;
  return Math.max(0, Math.min(100, Number((a * 1000n) / b) / 10));
}
