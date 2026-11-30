import type { DocStatus } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { formatDate, formatTime } from "../format/date";
import { t, tAgent } from "../texts";
import "./seal.css";

/** Росчерк одной линией: рисуется пером слева направо, последним ходом — подчёркивание. */
const STROKE =
  "M10 44C22 38 40 10 33 6C25 2 14 30 20 42C25 52 38 34 45 26C40 36 41 43 46 41C52 38 55 28 60 26C56 34 55 43 61 41C67 39 70 29 76 26C72 35 72 43 79 41C92 36 108 6 99 5C90 4 84 46 96 43C106 40 112 30 119 29C115 36 115 43 123 41C140 36 152 28 174 22C140 34 90 46 30 54";

/**
 * Подпись человека на документе: росчерк, под чертой — кто и когда. Верный код — росчерк рисуется на глазах (меньше движения —
 * стоит сразу) и остаётся: на карточке «Подписано» и в паспорте. Сам рисунок ничего не подтверждает: подтверждает код банка.
 */
export function Autograph({ name, at, draw = false, flourish = true }: { name: string; at?: string | null; draw?: boolean; flourish?: boolean }) {
  return (
    <div className="autograph">
      {flourish ? (
        <svg className="autograph__stroke" data-draw={draw ? "true" : undefined} viewBox="0 0 184 60" aria-hidden="true">
          <path d={STROKE} pathLength={1} />
        </svg>
      ) : null}
      <p className="autograph__line">
        <span className="autograph__who">
          <span className="autograph__label">{t("v6.autograph")}</span> <BankText value={name} />
        </span>
        {at ? <time className="num" dateTime={at}>{`${formatDate(at)}, ${formatTime(at)}`}</time> : null}
      </p>
    </div>
  );
}

/** Штамп банка: чем документ кончился и когда. */
export function Stamp({ status, at }: { status: DocStatus; at?: string | null }) {
  return (
    <span className="stamp" data-status={status}>
      <b className="stamp__word">{tAgent(`doc_status.${status}.label`)}</b>
      {at ? (
        <time className="stamp__date num" dateTime={at}>
          {formatDate(at)}
        </time>
      ) : null}
    </span>
  );
}
