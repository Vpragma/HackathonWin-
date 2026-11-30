import { useState } from "react";
import { bankName } from "../bankChoice";
import { BankText } from "../components/BankText";
import { t } from "../texts";
import { BankSign } from "../v7/marks";

/** Назначение: две строки, остальное — по «ещё». Целиком оно есть всегда: и для чтения вслух, и в «Все реквизиты». */
export function LongText({ value, limit = 92 }: { value: string; limit?: number }) {
  const [open, setOpen] = useState(false);
  const long = value.length > limit;
  return (
    <span className="lf-long" data-cut={long && !open ? "true" : undefined}>
      <span className="lf-long__text">
        <BankText value={value} />
      </span>
      {long ? (
        <button type="button" className="lf-long__more" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
          {t(open ? "v7_sign.less" : "v7_sign.more")}
        </button>
      ) : null}
    </span>
  );
}

/** Третий участник цепочки «Писарь → вы → банк»: строкой под вашей кнопкой, потому что его очередь после вас. */
export function BankTurn({ done = false }: { done?: boolean }) {
  return (
    <span className="lf-bank">
      <BankSign size={17} />
      {t(done ? "v7_sign.bank_works" : "v7_sign.bank_will", { bank: bankName() })}
    </span>
  );
}

/** Перо помощника одной краской — у его слов на листе. */
export function PenMark({ size = 22 }: { size?: number }) {
  return (
    <svg className="lf-pen" width={size} height={size} viewBox="28 24 62 76" aria-hidden="true" focusable="false">
      <path
        fill="currentColor"
        fillRule="evenodd"
        d="M88 30c-22 4-40 20-48 44l-6 22 22-6c24-8 40-26 44-48zM76 60a6 6 0 1 1-12 0 6 6 0 0 1 12 0zM41.800 92 64 69.800 60.200 66 38 88.200z"
      />
    </svg>
  );
}
