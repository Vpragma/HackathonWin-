import { Fragment, useId, useMemo, type ReactNode } from "react";
import { dayOf } from "../components/TxList";
import type { Transaction } from "../contracts/bank";
import { formatMoney } from "../format/money";
import { kop } from "../money/num";

/**
 * Живая картина денег на листе — той же рукой, что защитная сетка шапки: волны идут через всё поле, а под остатком сгущаются.
 * Рисунок строится из настоящих операций; числа рядом — строки банка, сам рисунок ничего не складывает для показа.
 */

const DAY = 86_400_000;

export interface DayBalance {
  day: string;
  /** Копейки — только для высоты рисунка. */
  kop: number;
}

/** Остаток на конец каждого дня: от сегодняшнего назад по операциям выписки. */
export function balanceByDay(closing: string, items: Pick<Transaction, "booked_at" | "amount" | "direction">[], from: string, to: string): DayBalance[] {
  const net = new Map<string, number>();
  for (const x of items) {
    const day = dayOf(x.booked_at);
    net.set(day, (net.get(day) ?? 0) + (x.direction === "credit" ? 1 : -1) * Math.abs(kop(x.amount)));
  }
  const start = Date.parse(`${from}T00:00:00Z`);
  const end = Date.parse(`${to}T00:00:00Z`);
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return [];
  const out: DayBalance[] = [];
  let value = kop(closing);
  for (let at = end; at >= start; at -= DAY) {
    const day = new Date(at).toISOString().slice(0, 10);
    out.unshift({ day, kop: value });
    value -= net.get(day) ?? 0;
  }
  return out;
}

const W = 600;
const H = 120;
/** Сколько места над самой высокой ступенью — под подписи событий. */
const TOP = 30;

/** Высоты ступеней в долях поля: самый большой остаток — под подписями, самый малый — не ниже седьмой части. */
export function heights(days: DayBalance[]): number[] {
  if (!days.length) return [];
  const max = Math.max(...days.map((d) => d.kop));
  const min = Math.min(...days.map((d) => d.kop));
  const span = max - min;
  return days.map((d) => (span <= 0 ? 0.5 : 0.14 + 0.86 * ((d.kop - min) / span)));
}

export interface Event {
  /** Номер дня на оси. */
  at: number;
  text: string;
  kind: "credit" | "debit";
}

/** Самый большой приход и самый большой расход отрезка — их и подписываем. */
export function events(days: DayBalance[], items: Transaction[]): Event[] {
  const index = new Map(days.map((d, i) => [d.day, i]));
  const pick = (kind: "credit" | "debit"): Event | null => {
    const best = items
      .filter((x) => x.direction === kind && index.has(dayOf(x.booked_at)))
      .sort((a, b) => Math.abs(kop(b.amount)) - Math.abs(kop(a.amount)))[0];
    if (!best) return null;
    const signed = kind === "debit" && !best.amount.startsWith("-") ? `-${best.amount}` : best.amount;
    return { at: index.get(dayOf(best.booked_at)) ?? 0, text: formatMoney(signed, undefined, { showPlus: kind === "credit" }), kind };
  };
  return [pick("credit"), pick("debit")].filter((x): x is Event => x !== null);
}

export type Side = "start" | "mid" | "end";

/** С какой стороны от дня стоит подпись: у краёв поля — внутрь. */
export const sideOf = (at: number, days: number): Side => ((at + 0.5) / days > 0.72 ? "end" : (at + 0.5) / days < 0.28 ? "start" : "mid");

/** Сколько точек подпись занимает левее и правее своего дня (кегль 15, «+12 300,00»). */
const REACH: Record<Side, [number, number]> = { start: [12, 76], mid: [44, 44], end: [76, 12] };
/** Самое узкое поле рисунка: телефон 360. */
const NARROW = 336;

/** Подписи, которым тесно друг с другом, не показываем: остаётся приход. */
export function spaced(list: Event[], days: number): Event[] {
  if (list.length < 2 || days < 1) return list;
  const [a, b] = [...list].sort((x, y) => x.at - y.at).map((e) => {
    const x = ((e.at + 0.5) / days) * NARROW;
    const [l, r] = REACH[sideOf(e.at, days)];
    return { from: x - l, to: x + r };
  });
  return b.from - a.to >= 6 ? list : list.slice(0, 1);
}

/** На какой высоте стоит подпись: выше всех ступеней, над которыми она лежит. Иначе она попадёт на толстые линии соседа. */
export function markLevel(level: number[], at: number, side: Side): number {
  const wide = Math.ceil(level.length * 0.25); // ширина подписи на самом узком поле — четверть его
  const from = side === "start" ? at - 2 : side === "end" ? at - wide : at - Math.ceil(wide / 2);
  const to = side === "start" ? at + wide : side === "end" ? at + 2 : at + Math.ceil(wide / 2);
  return Math.max(...level.slice(Math.max(0, from), to + 1));
}

/**
 * Остаток по дням гравюрой. Волны — по всему полю, толстые — под остатком; верхний край — чернилами; справа — сегодня.
 * label — что нарисовано, словами: рисунок читается с экрана одной фразой.
 */
export function MoneyNet({ days, items, label, left, right }: { days: DayBalance[]; items: Transaction[]; label: string; left: ReactNode; right: ReactNode }) {
  const id = useId().replace(/:/g, "");
  const level = useMemo(() => heights(days), [days]);
  const marks = useMemo(() => spaced(events(days, items), days.length), [days, items]);
  const waves = useMemo(() => {
    let d = "";
    for (let y = 2; y < H + 8; y += 5) for (let x = 0; x <= W; x += 10) d += `${x ? "L" : "M"}${x} ${(y + 1.6 * Math.sin(x / 46 + y / 17)).toFixed(1)}`;
    return d;
  }, []);
  if (days.length < 2) return null;
  const step = W / days.length;
  const y = (h: number) => H - h * (H - TOP);
  const edge = level.map((h, i) => `${i ? "L" : "M"}${(i * step).toFixed(1)} ${y(h).toFixed(1)}L${((i + 1) * step).toFixed(1)} ${y(h).toFixed(1)}`).join("");
  return (
    <figure className="m7" role="img" aria-label={label}>
      <div className="m7__field">
        <svg className="m7__net" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true" focusable="false">
          <defs>
            <clipPath id={id}>
              <path d={`${edge}L${W} ${H + 4}L0 ${H + 4}Z`} />
            </clipPath>
          </defs>
          <path className="m7__thin" d={waves} />
          <g clipPath={`url(#${id})`}>
            <path className="m7__thick" d={waves} />
          </g>
          <path className="m7__edge" d={edge} />
        </svg>
        {marks.map((m) => {
          const left = `${((m.at + 0.5) / days.length) * 100}%`;
          const side = sideOf(m.at, days.length);
          const at = ((level[m.at] * (H - TOP)) / H) * 100;
          const up = ((markLevel(level, m.at, side) * (H - TOP)) / H) * 100;
          return (
            <Fragment key={m.kind}>
              {up - at > 4 ? <i className="m7__lead" style={{ left, bottom: `${at}%`, height: `${up - at}%` }} /> : null}
              <span className="m7__mark num" data-kind={m.kind} data-side={side} style={{ left, bottom: `${up}%` }}>
                {m.text}
              </span>
            </Fragment>
          );
        })}
      </div>
      <figcaption className="m7__axis">
        <span>{left}</span>
        <span>{right}</span>
      </figcaption>
    </figure>
  );
}

/** Штриховка части: у каждой свой рисунок одними чернилами — как поля на бланке, а не набор цветов. */
export const HATCHES = 6;

export interface Part {
  key: string;
  name: string;
  /** Доля в процентах строкой банка — только для ширины. */
  share: string;
}

/** Лента: из чего сложилась сумма. Части — штриховкой, мелочь — последней частью без рисунка. */
export function Ribbon({ parts, label }: { parts: Part[]; label: string }) {
  const shown = parts.slice(0, HATCHES);
  const rest = Math.max(0, 100 - shown.reduce((sum, p) => sum + Number(p.share), 0));
  return (
    <div className="r7" role="img" aria-label={label}>
      {shown.map((p, i) => (
        <span key={p.key} className="r7__part h7" data-hatch={i} style={{ flexGrow: Math.max(1, Number(p.share)) }} />
      ))}
      {rest > 1 ? <span className="r7__part h7" data-hatch="rest" style={{ flexGrow: rest }} /> : null}
    </div>
  );
}

/** Те же штриховки для рисунков SVG: `${id}-1` … `${id}-5`; нулевая часть — сплошная. Цвет — currentColor. */
export function HatchDefs({ id }: { id: string }) {
  return (
    <defs>
      <pattern id={`${id}-1`} width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="2.6" height="5" fill="currentColor" />
      </pattern>
      <pattern id={`${id}-2`} width="4" height="4" patternUnits="userSpaceOnUse">
        <rect width="4" height="1.5" fill="currentColor" />
      </pattern>
      <pattern id={`${id}-3`} width="5" height="5" patternUnits="userSpaceOnUse">
        <circle cx="2.5" cy="2.5" r="1.35" fill="currentColor" />
      </pattern>
      <pattern id={`${id}-4`} width="5" height="5" patternUnits="userSpaceOnUse">
        <rect width="1.5" height="5" fill="currentColor" />
      </pattern>
      <pattern id={`${id}-5`} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)">
        <rect width="1" height="6" fill="currentColor" />
      </pattern>
    </defs>
  );
}
