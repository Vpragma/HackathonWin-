import { formatMoney, NBSP } from "../format/money";
import { t } from "../texts";

interface MoneyProps {
  amount: string;
  currency?: string;
  /** Направление движения денег: поступление пишется с «+», списание — с «−». */
  direction?: "in" | "out";
  className?: string;
}

/** Сумма из строки API: только форматирование, без арифметики. */
export function Money({ amount, currency, direction, className }: MoneyProps) {
  const signed = direction === "out" && !amount.startsWith("-") ? `-${amount}` : amount;
  const text = formatMoney(signed, currency, { showPlus: direction === "in" });
  const label =
    direction === "in"
      ? t("a11y.amount_income", { amount: formatMoney(amount, currency) })
      : direction === "out"
        ? t("a11y.amount_expense", { amount: formatMoney(amount.replace(/^-/, ""), currency) })
        : undefined;
  return (
    <span className={["amount", className].filter(Boolean).join(" ")} data-dir={direction} aria-label={label}>
      {text}
    </span>
  );
}

/**
 * Крупная сумма — везде одинаково (12.15: «суммы набраны по-разному»): цифры с копейками одним размером, код валюты
 * мельче и тише. Текст тот же, что у обычной суммы: «800,00 BYN».
 */
export function BigMoney({ amount, currency, className }: { amount: string; currency?: string; className?: string }) {
  return (
    <span className={["amount", "big-money", className].filter(Boolean).join(" ")}>
      {formatMoney(amount)}
      {currency ? <span className="big-money__cur">{`${NBSP}${currency}`}</span> : null}
    </span>
  );
}
