import type { ReactNode } from "react";

/**
 * Стол: слова Писаря и лист рядом. Телефон — слова, под ними лист; компьютер — лист слева, слова на полях справа.
 *   words — реплика человека и голос Писаря; sheet — лист; dock — поле ввода (на компьютере — низ правых полей).
 * Тем же устройством идёт лента: `.p7-turn` с детьми `.p7-turn__words` и `.p7-turn__sheet`.
 */
export function Desk({ words, sheet, dock, className }: { words?: ReactNode; sheet: ReactNode; dock?: ReactNode; className?: string }) {
  return (
    <div className={["p7-desk", className].filter(Boolean).join(" ")}>
      <div className="p7-desk__words">{words}</div>
      <div className="p7-desk__sheet">{sheet}</div>
      {dock ? <div className="p7-desk__dock">{dock}</div> : null}
    </div>
  );
}

/** Голос Писаря — единственный курсив на экране: одна фраза до двух строк. Длиннее — обычным шрифтом (`.p7-plain`). */
export function Voice({ children, as: As = "p" }: { children: ReactNode; as?: "p" | "h1" | "h2" }) {
  return <As className="p7-voice">{children}</As>;
}

/** Реплика человека: с тире и временем. */
export function Said({ children, time }: { children: ReactNode; time?: string }) {
  return (
    <p className="p7-said">
      <span aria-hidden="true">— </span>
      {children}
      {time ? <time className="num">{time}</time> : null}
    </p>
  );
}
