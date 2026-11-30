import type { ReactNode } from "react";
import type { IconName } from "../components/Icon";

/**
 * Предметы плиток, карточек и списков — плоские двухтоновые знаки одного цвета (проверка вида v6, правка 2): основное —
 * цветом текста, второе — тем же цветом вполсилы. Цвет задаёт место (акцент), сетка — 24 px, рисунок стоит по левому краю.
 * Объёмные рисунки штаба остались там, где предмет один и крупный: щит обмана, башня банка, пустые состояния, вход, стенд.
 */
export type DuoName =
  | "document"
  | "scan"
  | "repeat"
  | "card"
  | "bank"
  | "salary"
  | "wallet"
  | "chart"
  | "lock"
  | "house"
  | "box"
  | "signal"
  | "receipt"
  | "fuel"
  | "cart"
  | "cup"
  | "suitcase"
  | "percent"
  | "coins"
  | "income"
  | "transfer"
  | "alert"
  | "list"
  | "grid"
  | "dots"
  | "bus"
  | "check"
  | "shield";

const back = { opacity: 0.38 };
const line = { fill: "none", stroke: "currentColor", strokeWidth: 2.2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };

const G: Record<DuoName, ReactNode> = {
  document: (
    <>
      <path {...back} d="M6 2.5h8.5L20 8v11a2.500 2.500 0 0 1-2.500 2.500h-11A2.500 2.500 0 0 1 4 19V4.500a2 2 0 0 1 2-2Z" />
      <path d="M14.500 2.500 20 8h-4a1.500 1.500 0 0 1-1.500-1.500Z" />
      <rect x="7.500" y="11" width="9" height="2" rx="1" />
      <rect x="7.500" y="15" width="6" height="2" rx="1" />
    </>
  ),
  scan: (
    <>
      <rect {...back} x="7" y="6.500" width="10" height="11" rx="2" />
      <path {...line} d="M3.500 8V5.500a2 2 0 0 1 2-2H8M16 3.500h2.500a2 2 0 0 1 2 2V8M20.500 16v2.500a2 2 0 0 1-2 2H16M8 20.500H5.500a2 2 0 0 1-2-2V16" />
    </>
  ),
  repeat: (
    <>
      <rect {...back} x="3" y="5" width="18" height="16" rx="3.500" />
      <path d="M6.500 5h11A3.500 3.500 0 0 1 21 8.500V10H3V8.500A3.500 3.500 0 0 1 6.500 5Z" />
      <rect x="7" y="2.500" width="2.200" height="5" rx="1.100" />
      <rect x="14.800" y="2.500" width="2.200" height="5" rx="1.100" />
      <rect x="7" y="13" width="4" height="4" rx="1.200" />
    </>
  ),
  card: (
    <>
      <rect {...back} x="2.500" y="5" width="19" height="14.500" rx="3.500" />
      <rect x="2.500" y="8.500" width="19" height="3.200" />
      <rect x="5.800" y="14.500" width="5.500" height="2" rx="1" />
    </>
  ),
  bank: (
    <>
      <path d="M11.100 2.900a2 2 0 0 1 1.800 0l7.600 3.900c.900.500.600 2.200-.500 2.200H4c-1.100 0-1.400-1.700-.500-2.200Z" />
      <path {...back} d="M5 10.500h3V17H5ZM10.500 10.500h3V17h-3ZM16 10.500h3V17h-3Z" />
      <rect x="3" y="18" width="18" height="3" rx="1.500" />
    </>
  ),
  salary: (
    <>
      <circle {...back} cx="15.500" cy="8.500" r="6" />
      <circle cx="9" cy="15" r="6.500" />
    </>
  ),
  wallet: (
    <>
      <path {...back} d="M6 5h11a3 3 0 0 1 3 3v8.500a3.500 3.500 0 0 1-3.500 3.500h-10A3.500 3.500 0 0 1 3 16.500V8a3 3 0 0 1 3-3Z" />
      <rect x="13" y="10" width="9" height="5.500" rx="2.750" />
    </>
  ),
  chart: (
    <>
      <rect {...back} x="3" y="11.500" width="4.600" height="9" rx="1.600" />
      <rect x="9.700" y="3.500" width="4.600" height="17" rx="1.600" />
      <rect {...back} x="16.400" y="8" width="4.600" height="12.500" rx="1.600" />
    </>
  ),
  lock: (
    <>
      <path {...line} {...back} d="M8 10.500V8a4 4 0 0 1 8 0v2.500" />
      <rect x="4.500" y="10" width="15" height="11" rx="3" />
    </>
  ),
  house: (
    <>
      <path {...back} d="M5 10h14v8.500a2.500 2.500 0 0 1-2.500 2.500h-9A2.500 2.500 0 0 1 5 18.500Z" />
      <path d="M10.600 3.200a2.100 2.100 0 0 1 2.800 0l7.300 6.500c.800.700.300 2-.800 2H4.100c-1.100 0-1.600-1.300-.800-2Z" />
      <rect x="10" y="14" width="4" height="7" rx="1" />
    </>
  ),
  box: (
    <>
      <path d="M11 2.900a2 2 0 0 1 2 0l7 3.900L12 11.300 4 6.800Z" />
      <path {...back} d="M3.200 8.600 11 13v8.300l-6.800-3.700a2 2 0 0 1-1-1.800ZM20.800 8.600 13 13v8.300l6.800-3.700a2 2 0 0 0 1-1.800Z" />
    </>
  ),
  signal: (
    <>
      <rect {...back} x="3" y="14" width="4" height="6.500" rx="1.400" />
      <rect {...back} x="10" y="9" width="4" height="11.500" rx="1.400" />
      <rect x="17" y="3.500" width="4" height="17" rx="1.400" />
    </>
  ),
  receipt: (
    <>
      <path {...back} d="M7 2.500h10a2 2 0 0 1 2 2v17l-3.500-2-3.500 2-3.500-2-3.500 2v-17a2 2 0 0 1 2-2Z" />
      <rect x="8" y="7" width="8" height="2" rx="1" />
      <rect x="8" y="11.500" width="5" height="2" rx="1" />
    </>
  ),
  fuel: (
    <>
      <path {...back} d="M6 3h6a2.500 2.500 0 0 1 2.500 2.500V21h-11V5.500A2.500 2.500 0 0 1 6 3Z" />
      <rect x="5.800" y="6" width="6.400" height="4.500" rx="1.200" />
      <path {...line} strokeWidth={2} d="M14.500 12H16a2 2 0 0 1 2 2v3a1.500 1.500 0 0 0 3 0V9l-2.500-2.500" />
    </>
  ),
  cart: (
    <>
      <path {...back} d="M6.500 7H21l-1.600 7.300a2 2 0 0 1-2 1.600H8.300Z" />
      <path {...line} d="M2.500 4h2.300l2.700 11.500" />
      <circle cx="10" cy="19.500" r="1.800" />
      <circle cx="17" cy="19.500" r="1.800" />
    </>
  ),
  cup: (
    <>
      <path {...back} d="M4 9h12.500v7a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4Z" />
      <path {...line} d="M17 11h1a2.500 2.500 0 0 1 0 5h-1.200" />
      <rect x="7.200" y="3" width="2.200" height="4" rx="1.100" />
      <rect x="11.600" y="3" width="2.200" height="4" rx="1.100" />
    </>
  ),
  suitcase: (
    <>
      <rect {...back} x="2.500" y="7.500" width="19" height="13" rx="3.500" />
      <path {...line} d="M8.500 7V5.800A1.800 1.800 0 0 1 10.300 4h3.400a1.800 1.800 0 0 1 1.800 1.800V7" />
      <rect x="2.500" y="12" width="19" height="3" />
    </>
  ),
  percent: (
    <>
      <circle {...back} cx="12" cy="12" r="9.500" />
      <circle cx="9" cy="9.200" r="1.900" />
      <circle cx="15" cy="14.800" r="1.900" />
      <path {...line} strokeWidth={2} d="m8.500 16 7-8" />
    </>
  ),
  coins: (
    <>
      <path {...back} d="M4 14v3.500C4 19.400 7.600 21 12 21s8-1.600 8-3.500V14c0 1.900-3.600 3.500-8 3.500S4 15.900 4 14Z" />
      <path {...back} d="M4 8.800v2.700C4 13.400 7.600 15 12 15s8-1.600 8-3.500V8.800c-1.200 1.700-4.300 2.800-8 2.800s-6.800-1.100-8-2.800Z" />
      <ellipse cx="12" cy="6.300" rx="8" ry="3.500" />
    </>
  ),
  income: (
    <>
      <circle {...back} cx="12" cy="12" r="9.500" />
      <path {...line} d="M12 7v8m-3.500-3.300L12 15.200l3.500-3.500" />
    </>
  ),
  transfer: (
    <>
      <path {...line} d="M4 8.500h15l-4-4" />
      <path {...line} {...back} d="M20 15.500H5l4 4" />
    </>
  ),
  alert: (
    <>
      <path {...back} d="M10.300 3.800a2 2 0 0 1 3.400 0l8 13.700a2 2 0 0 1-1.700 3H4a2 2 0 0 1-1.700-3Z" />
      <rect x="10.900" y="8.500" width="2.200" height="6" rx="1.100" />
      <circle cx="12" cy="17.300" r="1.300" />
    </>
  ),
  list: (
    <>
      <rect x="3" y="4" width="18" height="3.400" rx="1.700" />
      <rect {...back} x="3" y="10.300" width="18" height="3.400" rx="1.700" />
      <rect {...back} x="3" y="16.600" width="11" height="3.400" rx="1.700" />
    </>
  ),
  grid: (
    <>
      <rect x="3" y="3" width="8" height="8" rx="2.400" />
      <rect {...back} x="13" y="3" width="8" height="8" rx="2.400" />
      <rect {...back} x="3" y="13" width="8" height="8" rx="2.400" />
      <rect x="13" y="13" width="8" height="8" rx="2.400" />
    </>
  ),
  dots: (
    <>
      <circle {...back} cx="12" cy="12" r="9.500" />
      <circle cx="7.600" cy="12" r="1.500" />
      <circle cx="12" cy="12" r="1.500" />
      <circle cx="16.400" cy="12" r="1.500" />
    </>
  ),
  bus: (
    <>
      <rect {...back} x="3.500" y="3.500" width="17" height="15" rx="3.500" />
      <rect x="6" y="6.500" width="12" height="5" rx="1.400" />
      <rect x="5.500" y="17" width="3.500" height="4" rx="1.200" />
      <rect x="15" y="17" width="3.500" height="4" rx="1.200" />
    </>
  ),
  check: (
    <>
      <circle {...back} cx="12" cy="12" r="9.500" />
      <path {...line} d="m7.800 12.400 3 3 5.500-6" />
    </>
  ),
  shield: (
    <>
      <path {...back} d="M12 2.500 20 5.500v6c0 5-3.300 8.700-8 10.200-4.700-1.500-8-5.200-8-10.200v-6Z" />
      <path {...line} d="m8.300 12 2.700 2.700 5-5.400" />
    </>
  ),
};

/** Какой знак у строки списка: категории операций, виды платежей и разделы говорят одним языком. */
const FROM_ICON: Partial<Record<IconName, DuoName>> = {
  "cat-groceries": "cart",
  "cat-cafe": "cup",
  "cat-fuel": "fuel",
  "cat-transport": "bus",
  "cat-travel": "suitcase",
  "cat-telecom": "signal",
  "cat-rent": "house",
  "cat-suppliers": "box",
  "cat-ads": "dots",
  "cat-taxes": "bank",
  "cat-salary": "salary",
  "cat-fees": "percent",
  "cat-cash": "coins",
  "cat-other": "dots",
  "cat-none": "dots",
  "cat-income": "income",
  "cat-transfer": "transfer",
  "cat-credit": "percent",
  receipt: "receipt",
  transfer: "transfer",
  calendar: "repeat",
  credit: "percent",
  alert: "alert",
  documents: "document",
  statement: "list",
  analytics: "chart",
  grid: "grid",
  home: "house",
};

export function duoOf(icon: IconName): DuoName {
  return FROM_ICON[icon] ?? "dots";
}

export function Duo({ name, size = 24, className }: { name: DuoName; size?: number; className?: string }) {
  return (
    <svg className={className ? `duo ${className}` : "duo"} data-duo={name} width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" focusable="false">
      {G[name]}
    </svg>
  );
}
