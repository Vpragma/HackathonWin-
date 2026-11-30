import type { ReactNode } from "react";

/**
 * Значки интерфейса (docs/11, раздел 4): свои, линейные, на сетке 24 px, толщина 1,75. Цвет — currentColor.
 * Чужих наборов и эмодзи нет. Значок — украшение рядом со словом: aria-hidden; где слова нет — title.
 */
export type IconName =
  | "home"
  | "documents"
  | "statement"
  | "analytics"
  | "card"
  | "credit"
  | "assistant"
  | "send"
  | "chevron-right"
  | "chevron-down"
  | "check"
  | "alert"
  | "stop"
  | "lock"
  | "phone"
  | "download"
  | "search"
  | "logout"
  | "clock"
  | "calendar"
  | "pen"
  | "sliders"
  | "arrow-in"
  | "arrow-out"
  | "info"
  | "close"
  | "table"
  | "wallet"
  | "shield"
  | "thumb-up"
  | "thumb-down"
  // категории расходов и доходов
  | "cat-groceries"
  | "cat-cafe"
  | "cat-fuel"
  | "cat-transport"
  | "cat-travel"
  | "cat-telecom"
  | "cat-rent"
  | "cat-suppliers"
  | "cat-ads"
  | "cat-taxes"
  | "cat-salary"
  | "cat-fees"
  | "cat-cash"
  | "cat-other"
  | "cat-income"
  | "cat-transfer"
  | "cat-credit"
  | "cat-none"
  // второй вид (docs/12): тема, шапка, поле ввода
  | "sun"
  | "moon"
  | "bell"
  | "plus"
  | "paperclip"
  | "camera"
  | "arrow-up"
  | "arrow-right"
  | "user"
  | "grid"
  | "transfer"
  | "receipt"
  | "sparkle"
  | "ring"
  | "bars";

const P: Record<IconName, ReactNode> = {
  sun: (
    <>
      <circle cx="12" cy="12" r="3.800" />
      <path d="M12 3v1.800M12 19.200V21M3 12h1.800M19.200 12H21M5.600 5.600l1.300 1.300M17.100 17.100l1.300 1.300M5.600 18.400l1.300-1.300M17.100 6.900l1.300-1.300" />
    </>
  ),
  moon: <path d="M19.500 14.300A7.800 7.800 0 0 1 9.700 4.500a7.800 7.800 0 1 0 9.800 9.800Z" />,
  bell: (
    <>
      <path d="M6.500 16.500V11a5.500 5.500 0 0 1 11 0v5.500l1.500 1.500H5Z" />
      <path d="M10 20.500a2.200 2.200 0 0 0 4 0" />
    </>
  ),
  plus: <path d="M12 5v14M5 12h14" />,
  paperclip: <path d="m19 11.500-6.900 6.900a4.500 4.500 0 0 1-6.400-6.400l7.200-7.200a3 3 0 0 1 4.200 4.200l-7.100 7.100a1.500 1.500 0 0 1-2.100-2.100l6.600-6.600" />,
  camera: (
    <>
      <path d="M4 8.500h3.200L8.800 6h6.400l1.600 2.500H20v10H4Z" />
      <circle cx="12" cy="13.200" r="3.200" />
    </>
  ),
  "arrow-up": <path d="M12 19V5M6 11l6-6 6 6" />,
  "arrow-right": <path d="M5 12h14M13 6l6 6-6 6" />,
  user: (
    <>
      <circle cx="12" cy="8.500" r="3.500" />
      <path d="M5 19.500a7 7 0 0 1 14 0" />
    </>
  ),
  grid: (
    <>
      <rect x="4" y="4" width="7" height="7" rx="2" />
      <rect x="13" y="4" width="7" height="7" rx="2" />
      <rect x="4" y="13" width="7" height="7" rx="2" />
      <rect x="13" y="13" width="7" height="7" rx="2" />
    </>
  ),
  transfer: <path d="M5 8.500h13l-3.500-3.500M19 15.500H6l3.500 3.500" />,
  receipt: (
    <>
      <path d="M6 3.500h12V21l-2-1.300-2 1.300-2-1.300-2 1.300-2-1.300L6 21Z" />
      <path d="M9 8h6M9 11.500h6M9 15h3.500" />
    </>
  ),
  sparkle: <path d="M12 3.500c.600 4.300 2.700 6.400 7 7-4.300.600-6.400 2.700-7 7-.600-4.300-2.700-6.400-7-7 4.300-.600 6.400-2.700 7-7Z" />,
  ring: (
    <>
      <circle cx="12" cy="12" r="7.500" />
      <path d="M12 4.500a7.500 7.500 0 0 1 7.500 7.500" />
    </>
  ),
  bars: <path d="M6 19v-6M10 19V9M14 19v-9M18 19V5" />,
  home: (
    <>
      <path d="M4 10.5 12 4l8 6.5" />
      <path d="M6 9.5V19h4.5v-5h3v5H18V9.5" />
    </>
  ),
  documents: (
    <>
      <path d="M7 3.5h7l4 4V20a.5.5 0 0 1-.5.5h-10A.5.5 0 0 1 7 20z" />
      <path d="M14 3.5v4h4" />
      <path d="M10 12h5M10 15.5h5" />
    </>
  ),
  statement: (
    <>
      <path d="M5 5h14M5 9.5h14M5 14h9M5 18.5h6" />
      <path d="m16.5 16.5 2 2 3-3.5" />
    </>
  ),
  analytics: (
    <>
      <path d="M5 20V11M10 20V5M15 20v-7M20 20V8" />
    </>
  ),
  card: (
    <>
      <rect x="3" y="6" width="18" height="12.5" rx="2.5" />
      <path d="M3 10.5h18M7 15h3" />
    </>
  ),
  credit: (
    <>
      <path d="M4 9.5 12 5l8 4.5" />
      <path d="M6 10v7M10 10v7M14 10v7M18 10v7M4 19.5h16" />
    </>
  ),
  assistant: (
    <>
      <path d="M5 6.500A2.500 2.500 0 0 1 7.500 4h9A2.500 2.500 0 0 1 19 6.500v7a2.500 2.500 0 0 1-2.500 2.500H11l-4 3.500V16a2.500 2.500 0 0 1-2-2.500z" />
      <path d="M9 9h6M9 12h3.500" />
    </>
  ),
  send: (
    <>
      <path d="M12 19V5M6 11l6-6 6 6" />
    </>
  ),
  "chevron-right": <path d="m9.5 6 6 6-6 6" />,
  "chevron-down": <path d="m6 9.5 6 6 6-6" />,
  check: <path d="m5 12.5 4.5 4.5L19 7.5" />,
  alert: (
    <>
      <path d="M12 4 21 19.5H3Z" />
      <path d="M12 10v4.5M12 17v.3" />
    </>
  ),
  stop: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M8.5 12h7" />
    </>
  ),
  lock: (
    <>
      <rect x="5.5" y="10.5" width="13" height="9.5" rx="2" />
      <path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5" />
    </>
  ),
  phone: (
    <>
      <rect x="7" y="3" width="10" height="18" rx="2.5" />
      <path d="M11 17.5h2" />
    </>
  ),
  download: (
    <>
      <path d="M12 4v11M7 10.5l5 5 5-5M5 19.5h14" />
    </>
  ),
  search: (
    <>
      <circle cx="11" cy="11" r="6" />
      <path d="m15.5 15.5 4.5 4.5" />
    </>
  ),
  logout: (
    <>
      <path d="M10 4.5H6.5a1 1 0 0 0-1 1v13a1 1 0 0 0 1 1H10" />
      <path d="M14 8l4 4-4 4M18 12H9.5" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 7.5V12l3 2" />
    </>
  ),
  calendar: (
    <>
      <rect x="4" y="5.5" width="16" height="14.5" rx="2.5" />
      <path d="M4 10h16M8.5 3.5v4M15.5 3.5v4" />
    </>
  ),
  pen: (
    <>
      <path d="M5 19l1-4L16.5 4.5l3 3L9 18z" />
      <path d="M14 7l3 3" />
    </>
  ),
  sliders: (
    <>
      <path d="M5 7h9M18 7h1M5 17h1M10 17h9" />
      <circle cx="16" cy="7" r="2" />
      <circle cx="8" cy="17" r="2" />
    </>
  ),
  "arrow-in": <path d="M18 6 7 17M7 9v8h8" />,
  "arrow-out": <path d="M6 18 17 7M9 7h8v8" />,
  info: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 11v5.5M12 7.7v.3" />
    </>
  ),
  close: <path d="m6.5 6.5 11 11M17.5 6.5l-11 11" />,
  table: (
    <>
      <rect x="4" y="5" width="16" height="14" rx="2" />
      <path d="M4 10h16M4 14.5h16M10 10v9" />
    </>
  ),
  wallet: (
    <>
      <path d="M4.5 7.5A2 2 0 0 1 6.5 5.5H17v3" />
      <rect x="4.5" y="8.5" width="15.5" height="11" rx="2" />
      <path d="M16 14h.5" />
    </>
  ),
  "thumb-up": (
    <path d="M8 10.5 11.4 4a1.9 1.9 0 0 1 2.9 2L13.6 9.5h4.7a1.9 1.9 0 0 1 1.9 2.3l-1.2 6a1.9 1.9 0 0 1-1.9 1.5H8m0-8.8v8.8m0-8.8H4.6v8.8H8" />
  ),
  "thumb-down": (
    <path d="M16 13.5 12.6 20a1.9 1.9 0 0 1-2.9-2l.7-3.5H5.7a1.9 1.9 0 0 1-1.9-2.3l1.2-6a1.9 1.9 0 0 1 1.9-1.5H16m0 8.8V4.7m0 8.8h3.4V4.7H16" />
  ),
  shield: (
    <>
      <path d="M12 3.5 19 6v5.5c0 4.3-2.9 7.4-7 9-4.1-1.6-7-4.7-7-9V6z" />
      <path d="m9 12 2.2 2.2L15 10.5" />
    </>
  ),
  "cat-groceries": (
    <>
      <path d="M4 5h2l2 10h9.5l1.5-7H7" />
      <circle cx="9.5" cy="18.5" r="1.3" />
      <circle cx="16.5" cy="18.5" r="1.3" />
    </>
  ),
  "cat-cafe": (
    <>
      <path d="M5 9h11v5a4.5 4.5 0 0 1-4.5 4.5h-2A4.5 4.5 0 0 1 5 14z" />
      <path d="M16 10.5h1.5a2 2 0 0 1 0 4H16M8 4.5v2M11.5 4.5v2" />
    </>
  ),
  "cat-fuel": (
    <>
      <path d="M5 20V6a1.5 1.5 0 0 1 1.5-1.5h6A1.5 1.5 0 0 1 14 6v14M4 20h11" />
      <path d="M7.5 8h4v3.5h-4zM14 11h1.5a1.5 1.5 0 0 1 1.5 1.5V16a1.5 1.5 0 0 0 3 0V9l-2.5-2.5" />
    </>
  ),
  "cat-transport": (
    <>
      <path d="M5 16V11l1.8-4.5a1.5 1.5 0 0 1 1.4-1h7.6a1.5 1.5 0 0 1 1.4 1L19 11v5" />
      <path d="M4 16.5h16M6.5 16.5V19M17.5 16.5V19M5 11h14M8 13.8h.5M15.5 13.8h.5" />
    </>
  ),
  "cat-travel": (
    <>
      <path d="M10.5 13.5 4 11l1.5-1.5 6.5 1 4.5-4.5a2 2 0 0 1 2.9 2.9L15 13.5l1 6.5-1.5 1.5-2.5-6.5-3 3v2.5L7.5 22 7 18l-4-.5L4.5 16H7z" />
    </>
  ),
  "cat-telecom": (
    <>
      <path d="M5 19.5v-3M9.5 19.5v-6M14 19.5v-9.5M18.5 19.5V5.5" />
    </>
  ),
  "cat-rent": (
    <>
      <circle cx="8.5" cy="14.5" r="3.5" />
      <path d="m11 12 8-8M16 7l2.5 2.5M14 9l1.5 1.5" />
    </>
  ),
  "cat-suppliers": (
    <>
      <path d="M12 3.5 20 8v8l-8 4.5L4 16V8z" />
      <path d="M4 8l8 4.5L20 8M12 12.5v8" />
    </>
  ),
  "cat-ads": (
    <>
      <path d="M4.5 10v4h3l7 4.5v-13l-7 4.5z" />
      <path d="M17.5 9.5a4 4 0 0 1 0 5" />
    </>
  ),
  "cat-taxes": (
    <>
      <path d="M4 9.5 12 5l8 4.5" />
      <path d="M6 10v7M10 10v7M14 10v7M18 10v7M4 19.5h16" />
    </>
  ),
  "cat-salary": (
    <>
      <circle cx="9" cy="8.5" r="3" />
      <path d="M3.5 19c.5-3.2 2.7-5 5.5-5s5 1.800 5.500 5" />
      <circle cx="17" cy="9.500" r="2.300" />
      <path d="M16 14.200c2.400.200 4 1.800 4.500 4.300" />
    </>
  ),
  "cat-fees": (
    <>
      <path d="M6 18 18 6" />
      <circle cx="7.5" cy="7.5" r="2.300" />
      <circle cx="16.500" cy="16.500" r="2.300" />
    </>
  ),
  "cat-cash": (
    <>
      <rect x="3.500" y="7" width="17" height="10" rx="2" />
      <circle cx="12" cy="12" r="2.300" />
      <path d="M6.500 10v4M17.500 10v4" />
    </>
  ),
  "cat-other": (
    <>
      <circle cx="6.500" cy="12" r="1.200" />
      <circle cx="12" cy="12" r="1.200" />
      <circle cx="17.500" cy="12" r="1.200" />
    </>
  ),
  "cat-income": (
    <>
      <path d="M12 4.500v11M7 11l5 5 5-5M5 19.500h14" />
    </>
  ),
  "cat-transfer": (
    <>
      <path d="M5 8.500h13M15 5.500l3 3-3 3M19 15.500H6M9 12.500l-3 3 3 3" />
    </>
  ),
  "cat-credit": (
    <>
      <path d="M12 4.500a7.500 7.500 0 1 0 7.500 7.500" />
      <path d="M12 8v4l3 2M16 4.500h3.500V8" />
    </>
  ),
  "cat-none": (
    <>
      <circle cx="12" cy="12" r="8.500" />
      <path d="M9.800 9.800a2.300 2.300 0 1 1 3.300 2.100c-.700.400-1.100.900-1.100 1.600M12 16.500v.300" />
    </>
  ),
};

export function Icon({ name, size = 20, title, className }: { name: IconName; size?: number; title?: string; className?: string }) {
  return (
    <svg
      className={className ? `icon ${className}` : "icon"}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden={title ? undefined : true}
      role={title ? "img" : undefined}
      aria-label={title}
      focusable="false"
    >
      {P[name]}
    </svg>
  );
}

/** Знак банка: башня-«вежа» в скруглённом квадрате. Свой, простой, читается на 24 px. */
export function BankMark({ size = 28, bank = "a" }: { size?: number; bank?: "a" | "b" }) {
  if (bank === "b") {
    // у второго банка свой знак: простая буква, чтобы его нельзя было спутать с первым
    return (
      <svg className="bank-mark bank-mark--b" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
        <rect className="bank-mark__bg" width="32" height="32" rx="9" />
        <path className="bank-mark__fg" d="M10.500 8.500h11v3h-7.600v3.300h3.700c3 0 5 1.800 5 4.600s-2 4.600-5 4.600h-7.100V8.500Zm3.400 9.200v3.400h3.400c1.100 0 1.800-.700 1.800-1.700s-.700-1.700-1.800-1.700h-3.400Z" />
      </svg>
    );
  }
  return (
    <svg className="bank-mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect className="bank-mark__bg" width="32" height="32" rx="9" />
      <path className="bank-mark__fg" d="M9 8.500h3.200v2.600h2.200V8.500h3.200v2.600h2.200V8.500H23v6.200l-1.800 1.800V24h-3.400v-4.200a1.800 1.800 0 0 0-3.600 0V24h-3.400v-7.500L9 14.700z" />
    </svg>
  );
}
