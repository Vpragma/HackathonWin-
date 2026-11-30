import type { ReactNode } from "react";
import calendar from "../assets/art/calendar.svg";
import card from "../assets/art/card.svg";
import chart from "../assets/art/chart.svg";
import coins from "../assets/art/coins.svg";
import paper from "../assets/art/document.svg";
import lock from "../assets/art/lock.svg";
import phoneCode from "../assets/art/phone-code.svg";
import scan from "../assets/art/scan.svg";
import shield from "../assets/art/shield.svg";
import shieldStop from "../assets/art/shield-stop.svg";
import tower from "../assets/art/tower.svg";
import treasury from "../assets/art/treasury.svg";

const FILES = {
  calendar,
  card,
  chart,
  coins,
  document: paper,
  lock,
  "phone-code": phoneCode,
  scan,
  shield,
  "shield-stop": shieldStop,
  tower,
  treasury,
} as const;

export type ArtName = keyof typeof FILES;

/**
 * Предмет из рисунков штаба (design/art/README.md): от 40 px, один на карточку, без круга и рамки вокруг. Файл
 * подключается картинкой (фоном), а не кодом в страницу: у файлов одинаковые имена градиентов.
 */
export function Art({ name, size, className }: { name: ArtName; size: number; className?: string }) {
  return (
    <span
      className={className ? `art ${className}` : "art"}
      data-art={name}
      aria-hidden="true"
      style={{ width: size, height: size, backgroundImage: `url("${FILES[name]}")` }}
    />
  );
}

/** Пустое состояние: предмет и одна строка — что здесь появится или почему пусто. */
export function EmptyNote({ art, children }: { art: ArtName; children: ReactNode }) {
  return (
    <div className="empty-note">
      <Art name={art} size={72} />
      <p>{children}</p>
    </div>
  );
}
