// Числа для рисования графиков и границы периодов. Денег здесь никто не считает: суммы приходят от банка
// строками, а в число превращаются только чтобы узнать длину столбца.

/** «1240.50» → копейки. Только для длины столбца. */
export function kop(amount: string | null | undefined): number {
  const m = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec((amount ?? "").trim());
  if (!m) return 0;
  const value = Number(m[2]) * 100 + Number((m[3] ?? "").padEnd(2, "0") || "0");
  return m[1] ? -value : value;
}

/** Доля от наибольшего, 0…1. */
export function ratio(amount: string, max: number): number {
  if (max <= 0) return 0;
  return Math.max(0, Math.min(1, Math.abs(kop(amount)) / max));
}

const isoDay = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Minsk", year: "numeric", month: "2-digit", day: "2-digit" });

/** Сегодня по Минску, «ГГГГ-ММ-ДД». */
export function todayIso(now: Date = new Date()): string {
  return isoDay.format(now);
}

/** Первое число месяца на `back` месяцев раньше: «три месяца» — текущий и два предыдущих. */
export function monthsBack(today: string, months: number): string {
  const [y, m] = today.split("-").map(Number);
  const index = y * 12 + (m - 1) - (months - 1);
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}-01`;
}

export interface Period {
  from: string;
  to: string;
}

export function lastMonths(months: number, now: Date = new Date()): Period {
  const to = todayIso(now);
  return { from: monthsBack(to, months), to };
}

/** Границы месяца «2026-10» → 01.10–31.10. */
export function monthBounds(month: string): Period {
  const [y, m] = month.split("-").map(Number);
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return { from: `${month}-01`, to: `${month}-${String(last).padStart(2, "0")}` };
}

export interface SpokenMonth extends Period {
  /** «2026-11». */
  key: string;
  /** Номер месяца с нуля — для слов «в ноябре». */
  index: number;
}

/** Меньше стольких операций в месяце — говорить о нём рано: речь о прошлом. */
export const SPOKEN_FROM = 5;

/**
 * О каком месяце говорят «Обзор» и главная: о текущем, а пока операций в нём мало (меньше SPOKEN_FROM) — о прошлом, чтобы в
 * первых числах экран не был пустым. В прошлом их нет совсем (счёт новый) — остаётся текущий. Операции — последние по счёту,
 * из обзора банка. Границы — для запроса к банку: текущий месяц по сегодня, прошлый целиком.
 */
export function spokenMonth(today: string, items: readonly { booked_at: string }[]): SpokenMonth {
  const now = today.slice(0, 7);
  const before = monthsBack(today, 2).slice(0, 7);
  const count = (month: string) => items.filter((x) => x.booked_at.startsWith(month)).length;
  const key = count(now) < SPOKEN_FROM && count(before) > 0 ? before : now;
  return { key, index: Number(key.slice(5, 7)) - 1, from: `${key}-01`, to: key === now ? today : monthBounds(key).to };
}
