// Общие детали оболочки банка из ТЗ: значки, шапка страницы, нижний лист, окно, пустое состояние, поля.
import { useBackChat } from "./backchat";
import { type ReactNode, type RefObject, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

const PATHS: Record<string, string> = {
  bars: "M3 19h18v2H3zm2-6h3v5H5zm5-5h3v10h-3zm5-5h3v15h-3z",
  chart: "M11 2.5a9.5 9.5 0 1 0 10.5 10.5H11zM13 1.8v9.2h9.2A10 10 0 0 0 13 1.8z",
  home: "M4 11.5 12 4l8 7.5V20a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z",
  docs: "M6 3h9l4 4v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zm2 6h8v1.6H8zm0 3.4h8V14H8zm0 3.4h5v1.6H8z",
  plus: "M6 3h12a3 3 0 0 1 3 3v12a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3zm5 4v4H7v2h4v4h2v-4h4v-2h-4V7z",
  grid: "M4 4h7v9H4zm9 0h7v5h-7zm0 7h7v9h-7zM4 15h7v5H4z",
  info: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm-1 8h2v7h-2zm1-3.4a1.3 1.3 0 1 1 0 2.6 1.3 1.3 0 0 1 0-2.6z",
  back: "M11 5 4 12l7 7 1.4-1.4L7.8 13H20v-2H7.8l4.6-4.6z",
  close: "m6.4 5 5.6 5.6L17.6 5 19 6.4 13.4 12l5.6 5.6-1.4 1.4-5.6-5.6L6.4 19 5 17.6l5.6-5.6L5 6.4z",
  gear: "M19.4 13a7.6 7.6 0 0 0 0-2l2-1.6-2-3.4-2.4 1a7.4 7.4 0 0 0-1.7-1L15 3.5h-4l-.4 2.5a7.4 7.4 0 0 0-1.700 1l-2.400-1-2 3.400L6.500 11a7.600 7.600 0 0 0 0 2l-2 1.600 2 3.400 2.400-1a7.400 7.400 0 0 0 1.700 1l.400 2.500h4l.400-2.500a7.400 7.400 0 0 0 1.700-1l2.400 1 2-3.400zM13 15.200a3.200 3.200 0 1 1 0-6.400 3.200 3.200 0 0 1 0 6.400z",
  bell: "M12 22a2.2 2.2 0 0 0 2.200-2.200H9.800A2.200 2.200 0 0 0 12 22zm7-5.500V11a7 7 0 0 0-5.300-6.800V3.500a1.700 1.700 0 0 0-3.400 0v.700A7 7 0 0 0 5 11v5.500L3.500 18v1h17v-1z",
  copy: "M8 3h11a1 1 0 0 1 1 1v13h-2V5H8zM5 7h10a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1z",
  share: "M12 3 7.500 7.500l1.400 1.400L11 6.800V15h2V6.800l2.100 2.100 1.400-1.400zM5 12v7a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-7h-2v6H7v-6z",
  statement: "M6 3h12a1 1 0 0 1 1 1v17l-3-1.800L13 21l-3-1.800L7 21l-2-1.200V4a1 1 0 0 1 1-1zm2 5v1.800h8V8zm0 3.600v1.800h8v-1.800z",
  sign: "M4 5h10v2H6v11h11v-6h2v7a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1zm15.300-2 2.200 2.200-8.300 8.300-3 .800.800-3z",
  mail: "M3 7.500 12 3l9 4.500V19a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1zm3 2.500v2l6 3.500 6-3.500v-2l-6 3.500z",
  filter: "M4 6h16v2H4zm3 5h10v2H7zm3 5h4v2h-4z",
  chat: "M4 4h13a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H9l-4 3.500V15H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm17 5h1a1 1 0 0 1 1 1v10l-3-2.500h-8a1 1 0 0 1-1-1V17h9a1.500 1.500 0 0 0 1.500-1.500z",
  star: "m12 2.500 2.900 6 6.600.900-4.800 4.600 1.200 6.500L12 17.400l-5.900 3.100 1.200-6.500L2.500 9.400l6.600-.900z",
  select: "M3 4h6v6H3zm1.500 1.500v3h3v-3zM11 6h10v2H11zM3 14h6v6H3zm8 2h10v2H11z",
  chevron: "m9 5 7 7-7 7-1.400-1.400L13.200 12 7.600 6.400z",
  down: "m6 9 6 6 6-6z",
  list: "M4 6h2v2H4zm4 0h12v2H8zM4 11h2v2H4zm4 0h12v2H8zm-4 5h2v2H4zm4 0h12v2H8z",
  eye: "M12 5c5 0 9 4.500 10 7-1 2.500-5 7-10 7S3 14.500 2 12c1-2.500 5-7 10-7zm0 3.500a3.500 3.500 0 1 0 0 7 3.500 3.500 0 0 0 0-7z",
  eyeOff: "M3.300 2 2 3.300l3.300 3.300A12 12 0 0 0 2 12c1 2.500 5 7 10 7 1.600 0 3-.400 4.300-1l3.400 3.400L21 20zM12 15.500A3.500 3.500 0 0 1 8.600 11l4.400 4.400a3.500 3.500 0 0 1-1 .100zM12 5c5 0 9 4.500 10 7a12 12 0 0 1-2.700 3.700l-3.900-3.900A3.500 3.500 0 0 0 12 8.500l-2.700-2.700A9 9 0 0 1 12 5z",
  up: "m12 7 6 7H6z",
  dots: "M12 5a1.800 1.800 0 1 1 0 3.600A1.800 1.800 0 0 1 12 5zm0 5.200a1.800 1.800 0 1 1 0 3.600 1.800 1.800 0 0 1 0-3.600zm0 5.200a1.800 1.800 0 1 1 0 3.600 1.800 1.800 0 0 1 0-3.600z",
  exit: "M5 3h8a1 1 0 0 1 1 1v3h-2V5H6v14h6v-2h2v3a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zm11.600 5.600L20 12l-3.400 3.400-1.400-1.400 1-1H10v-2h6.200l-1-1z",
  person: "M12 3a4.500 4.500 0 1 1 0 9 4.500 4.500 0 0 1 0-9zm0 11c4.400 0 8 2.200 8 5v2H4v-2c0-2.800 3.600-5 8-5z",
  book: "M5 3h6v18l-3-2-3 2zm8 0h6v18l-3-2-3 2z",
  check: "m9.500 16.200-4.200-4.200L3.900 13.400l5.600 5.600 11-11L19.100 6.600z",
  clock: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm1 5v4.600l3.500 2.100-1 1.700L11 12.700V7z",
  briefcase: "M9 3h6a1 1 0 0 1 1 1v2h4a1 1 0 0 1 1 1v4H3V7a1 1 0 0 1 1-1h4V4a1 1 0 0 1 1-1zm1 3h4V5h-4zM3 13h7v2h4v-2h7v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z",
  swap: "M7 4 3 8l4 4V9h11V7H7zm10 8v3H6v2h11v3l4-4z",
  bolt: "M13 2 5 13.500h5.500L9.500 22 18 10.500h-5.500z",
  fast: "m4 5 7 7-7 7-1.400-1.400L8.200 12 2.600 6.400zm8 0 7 7-7 7-1.400-1.400L16.200 12l-5.600-5.600z",
  card: "M3 6a1 1 0 0 1 1-1h16a1 1 0 0 1 1 1v3H3zm0 5h18v7a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1zm3 3.500V16h5v-1.500z",
  coins: "M12 4c4.400 0 8 1.300 8 3s-3.600 3-8 3-8-1.300-8-3 3.600-3 8-3zm-8 5.500c1.300 1.200 4.400 2 8 2s6.700-.800 8-2V12c0 1.700-3.600 3-8 3s-8-1.300-8-3zm0 5c1.300 1.200 4.400 2 8 2s6.700-.800 8-2V17c0 1.700-3.600 3-8 3s-8-1.300-8-3z",
  pin: "M12 2a7 7 0 0 1 7 7c0 5-7 13-7 13S5 14 5 9a7 7 0 0 1 7-7zm0 4.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5z",
  shield: "M12 2 4 5v6c0 5 3.400 9.300 8 11 4.600-1.700 8-6 8-11V5zm-1 13.500-3.500-3.500 1.400-1.400 2.100 2.100 4.600-4.600 1.400 1.400z",
  phone: "M7 2h10a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1zm1 3v12h8V5zm4 13.500a1 1 0 1 0 0 2 1 1 0 0 0 0-2z",
  calendar: "M7 2h2v2h6V2h2v2h3a1 1 0 0 1 1 1v15a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h3zM5 9v10h14V9zm2 2h3v3H7z",
  print: "M7 3h10v4H7zm-2 6h14a2 2 0 0 1 2 2v6h-4v4H7v-4H3v-6a2 2 0 0 1 2-2zm4 7v3h6v-3z",
  trash: "M9 3h6l1 2h4v2H4V5h4zM6 9h12l-1 11a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1z",
  repeat: "M7 7h10V4l4 4-4 4V9H9v3H7zm10 10H7v3l-4-4 4-4v3h8v-3h2z",
  edit: "m4 16.500 10-10 3.500 3.500-10 10H4zm11.400-11.400 1.500-1.500a1 1 0 0 1 1.400 0l2.100 2.100a1 1 0 0 1 0 1.400L18.900 8.600z",
  mic: "M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zm-7 8h2a5 5 0 0 0 10 0h2a7 7 0 0 1-6 6.900V21h-2v-3.100A7 7 0 0 1 5 11z",
  stop: "M7 7h10v10H7z",
  clip: "M17 7v9.500a5 5 0 0 1-10 0V6a3.500 3.500 0 0 1 7 0v9.500a2 2 0 0 1-4 0V7h1.600v8.500a.400.400 0 0 0 .800 0V6a1.900 1.900 0 0 0-3.800 0v10.500a3.400 3.400 0 0 0 6.800 0V7z",
  send: "m12 4 7 7-1.400 1.400L13 7.800V20h-2V7.800l-4.600 4.600L5 11z",
  spark: "M12 2.500c.400 3.600 2.300 5.700 6 6.300-3.700.700-5.600 2.700-6 6.300-.400-3.600-2.300-5.600-6-6.300 3.700-.600 5.600-2.700 6-6.300zm6.500 11.500c.200 1.900 1.200 3 3.100 3.300-1.900.300-2.900 1.400-3.100 3.300-.200-1.900-1.200-3-3.100-3.300 1.900-.300 2.900-1.400 3.100-3.300z",
  search: "M10.500 3a7.500 7.500 0 0 1 6 12l4.300 4.300-1.500 1.500-4.300-4.300a7.500 7.500 0 1 1-4.500-13.500zm0 2a5.500 5.500 0 1 0 0 11 5.500 5.500 0 0 0 0-11z",
};

export function Icon({ name, size = 22 }: { name: string; size?: number }) {
  return (
    <svg className="tz-icon" width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={PATHS[name] ?? PATHS.info} fill="currentColor" />
    </svg>
  );
}

/** Сумма для человека: «24 950,00». Деньги не считаем — только показываем строку банка. */
export function money(value: string | number | null | undefined): string {
  const text = String(value ?? "").trim();
  if (!/^-?\d+(\.\d+)?$/.test(text)) return text;
  const negative = text.startsWith("-");
  const [whole, frac = ""] = text.replace("-", "").split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  return `${negative ? "−" : ""}${grouped},${(frac + "00").slice(0, 2)}`;
}

export function iban(value: string): string {
  return value.replace(/(.{4})/g, "$1 ").trim();
}

/** Счёт в узком поле: начало и конец целиком, середина — многоточием. На 320 px полный номер обрезал бы конец. */
export function shortIban(value: string): string {
  return value.length > 16 ? `${value.slice(0, 4)} ${value.slice(4, 8)} … ${iban(value.slice(-8))}` : iban(value);
}

/** «11.11.2026 10:17:45» или «11.11.2026» → «2026-11-11» для сравнения и сортировки. */
export function isoDay(value: string): string {
  const m = /^(\d{2})\.(\d{2})\.(\d{4})/.exec(value);
  return m ? `${m[3]}-${m[2]}-${m[1]}` : "";
}

export function today(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getDate())}.${p(d.getMonth() + 1)}.${d.getFullYear()}`;
}

type PageProps = {
  title: string;
  subtitle?: string;
  back?: string | (() => void);
  close?: boolean;
  right?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  plain?: boolean;
};

/** Экран второго уровня: шапка со стрелкой назад (или крестиком), содержимое и нижняя кнопка. */
export function Page({ title, subtitle, back, close, right, children, footer, plain }: PageProps) {
  const navigate = useNavigate();
  const toChat = useBackChat();
  const goBack = () => (typeof back === "function" ? back() : back ? navigate(back) : navigate(-1));
  return (
    <div className={`tz-page${footer ? " tz-page--footer" : ""}`}>
      <header className={`tz-top${toChat ? " tz-top--chat" : ""}`}>
        {toChat ? (
          // экран открыт из окна помощника: в шапке — возврат в разговор (запись 02.12 11:15)
          <button type="button" className="tz-tochat" onClick={toChat}>
            <Icon name="back" size={18} />К разговору
          </button>
        ) : (
          <button type="button" className="tz-top__btn" onClick={goBack} aria-label={close ? "Закрыть" : "Назад"}>
            <Icon name={close ? "close" : "back"} />
          </button>
        )}
        <div className="tz-top__title">
          <h1>{title}</h1>
          {subtitle ? <p>{subtitle}</p> : null}
        </div>
        <div className="tz-top__right">{right}</div>
      </header>
      <main className={plain ? "tz-body tz-body--plain" : "tz-body"}>{children}</main>
      {footer ? <footer className="tz-footer">{footer}</footer> : null}
    </div>
  );
}

export function Sheet({ title, onClose, children, action }: { title: string; onClose: () => void; children: ReactNode; action?: ReactNode }) {
  const box = useRef<HTMLElement>(null);
  useModal(box, onClose);
  return (
    <div className="tz-veil" role="presentation" onClick={onClose}>
      <section ref={box} tabIndex={-1} className="tz-sheet" role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <header className="tz-sheet__head">
          <h2>{title}</h2>
          {action ?? (
            <button type="button" className="tz-link" onClick={onClose}>
              Закрыть
            </button>
          )}
        </header>
        <div className="tz-sheet__body">{children}</div>
      </section>
    </div>
  );
}

export function Dialog({ title, text, onClose, actions }: { title?: string; text: ReactNode; onClose: () => void; actions?: ReactNode }) {
  const box = useRef<HTMLElement>(null);
  useModal(box, onClose);
  return (
    <div className="tz-veil tz-veil--center" role="presentation" onClick={onClose}>
      <section ref={box} tabIndex={-1} className="tz-dialog" role="alertdialog" aria-modal="true" aria-label={title ?? "Сообщение"} onClick={(e) => e.stopPropagation()}>
        {title ? <h2>{title}</h2> : null}
        <div className="tz-dialog__text">{text}</div>
        <div className="tz-dialog__actions">
          {actions ?? (
            <button type="button" className="tz-link" onClick={onClose}>
              ОК
            </button>
          )}
        </div>
      </section>
    </div>
  );
}

const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]):not([type="file"]),textarea:not([disabled]),select:not([disabled])';
const opened: object[] = []; // открытые листы и окна: клавиши достаются верхнему

/** Лист или окно: фокус внутри, Tab ходит только по нему, Escape закрывает, при закрытии фокус — туда, где был. */
export function useModal(box: RefObject<HTMLElement | null>, onClose: () => void, active = true) {
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    if (!active) return;
    const me = {};
    const before = document.activeElement as HTMLElement | null;
    opened.push(me);
    box.current?.focus({ preventScroll: true });
    const onKey = (e: KeyboardEvent) => {
      if (opened.at(-1) !== me) return;
      if (e.key === "Escape") close.current();
      if (e.key !== "Tab" || !box.current) return;
      const items = [...box.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.getClientRects().length > 0);
      const at = items.indexOf(document.activeElement as HTMLElement);
      if (items.length === 0) e.preventDefault();
      else if (e.shiftKey ? at <= 0 : at === -1 || at === items.length - 1) {
        e.preventDefault();
        items[e.shiftKey ? items.length - 1 : 0].focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      opened.splice(opened.indexOf(me), 1);
      if (before?.isConnected) before.focus({ preventScroll: true });
    };
  }, [box, active]);
}

/** Пустое состояние с рисунком: папка или звезда (рисунки свои, не из приложения организатора). */
export function Empty({ title, text, action, art = "folder" }: { title: string; text?: string; action?: ReactNode; art?: "folder" | "star" | "error" }) {
  return (
    <div className="tz-empty">
      <svg className="tz-empty__art" viewBox="0 0 120 110" aria-hidden="true">
        {art === "star" ? (
          <path d="m60 8 15 31 34 5-25 24 6 34-30-16-30 16 6-34L11 44l34-5z" className="tz-art-f-mint" data-stroke="rose" strokeWidth="4" strokeLinejoin="round" />
        ) : art === "error" ? (
          <>
            <rect x="30" y="10" width="60" height="86" rx="8" className="tz-art-f-grey" data-stroke="line" strokeWidth="2" />
            <rect x="57" y="28" width="6" height="30" rx="3" className="tz-art-f-red" />
            <circle cx="60" cy="70" r="4" className="tz-art-f-red" />
          </>
        ) : (
          <>
            <rect x="26" y="14" width="66" height="78" rx="8" className="tz-art-f-pink" transform="rotate(-8 59 53)" />
            <rect x="30" y="20" width="66" height="78" rx="8" className="tz-art-f-pale" transform="rotate(-3 63 59)" />
            <rect x="34" y="26" width="66" height="78" rx="8" className="tz-art-f-mint" />
            <rect x="46" y="44" width="42" height="6" rx="3" className="tz-art-f-white" />
            <rect x="46" y="58" width="30" height="6" rx="3" className="tz-art-f-white" />
          </>
        )}
      </svg>
      <h2>{title}</h2>
      {text ? <p>{text}</p> : null}
      {action}
    </div>
  );
}

export function Skeleton({ rows = 3, immediate = false }: { rows?: number; immediate?: boolean }) {
  const [visible, setVisible] = useState(immediate);
  useEffect(() => {
    if (immediate) return;
    const timer = window.setTimeout(() => setVisible(true), 200);
    return () => window.clearTimeout(timer);
  }, [immediate]);
  if (!visible) return null;
  return (
    <div className="tz-skeleton" aria-busy="true" aria-label="Загрузка">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="tz-card tz-skeleton__card">
          <span />
          <span />
          <span />
        </div>
      ))}
    </div>
  );
}

/** На быстром ответе список появляется сразу. При долгой загрузке разметки перекрываются на время затухания. */
export function LoadingList({ loading, children }: { loading: boolean; children: ReactNode }) {
  const [shimmer, setShimmer] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setShimmer(loading), loading ? 200 : 180);
    return () => window.clearTimeout(timer);
  }, [loading]);
  return (
    <div className="tz-loading-list" aria-busy={loading} data-reveal={(!loading && shimmer) || undefined}>
      {shimmer && (
        <div className="tz-loading-list__placeholder" aria-hidden="true">
          <Skeleton rows={4} immediate />
        </div>
      )}
      {!loading && <div className="tz-loading-list__content">{children}</div>}
    </div>
  );
}

export function AskInput({
  placeholder,
  icon,
  onSend,
  className = "",
}: {
  placeholder: string;
  icon: string;
  onSend: (question: string) => void;
  className?: string;
}) {
  const [draft, setDraft] = useState("");
  return (
    <form
      className={`tz-ask__line ${className}`}
      onSubmit={(event) => {
        event.preventDefault();
        if (draft.trim()) onSend(draft.trim());
      }}
    >
      <Icon name={icon} size={20} />
      <textarea
        aria-label={placeholder}
        placeholder={placeholder}
        enterKeyHint="send"
        maxLength={1000}
        rows={icon === "search" ? 2 : 1}
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            event.currentTarget.form?.requestSubmit();
          }
        }}
      />
      <button type="submit" className="tz-ask__send" disabled={!draft.trim()} aria-label="Отправить">
        <Icon name="send" size={18} />
      </button>
    </form>
  );
}

export function Segmented<T extends string>({ value, options, onChange, label }: { value: T | null; options: [T, string][]; onChange: (v: T) => void; label: string }) {
  return (
    <div className="tz-seg" role="tablist" aria-label={label}>
      {options.map(([key, title]) => (
        <button key={key} type="button" role="tab" aria-selected={value === key} className={value === key ? "is-on" : ""} onClick={() => onChange(key)}>
          {title}
        </button>
      ))}
    </div>
  );
}

type FieldProps = {
  label: string;
  value: string;
  onChange?: (v: string) => void;
  onPick?: () => void;
  hint?: string;
  error?: string;
  suffix?: string;
  readOnly?: boolean;
  inputMode?: "text" | "decimal" | "numeric";
  maxLength?: number;
  multiline?: boolean;
  name: string;
};

/** Поле формы с плавающей подписью. С `onPick` — поле выбора: открывает список, руками не правится. */
export function Field({ label, value, onChange, onPick, hint, error, suffix, readOnly, inputMode, maxLength, multiline, name }: FieldProps) {
  const id = `tz-f-${name}`;
  const common = {
    id,
    name,
    value,
    placeholder: " ",
    readOnly: readOnly || Boolean(onPick),
    maxLength,
    "aria-invalid": error ? true : undefined,
    onChange: (e: { target: { value: string } }) => onChange?.(e.target.value),
    onClick: onPick,
  };
  return (
    <div className={`tz-field${error ? " is-bad" : ""}${readOnly ? " is-ro" : ""}`}>
      <div className="tz-field__box">
        {multiline ? <textarea rows={3} {...common} /> : <input type="text" inputMode={inputMode} autoComplete="off" {...common} />}
        <label htmlFor={id}>{label}</label>
        {suffix ? <span className="tz-field__suffix">{suffix}</span> : null}
        {onPick ? (
          <button type="button" className="tz-field__pick" onClick={onPick} aria-label={`Выбрать: ${label}`}>
            <Icon name="list" size={20} />
          </button>
        ) : null}
      </div>
      {error ? <p className="tz-field__error">{error}</p> : hint ? <p className="tz-field__hint">{hint}</p> : null}
    </div>
  );
}

export function Row({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="tz-row">
      <span>{label}</span>
      <strong>{value || "—"}</strong>
    </div>
  );
}
