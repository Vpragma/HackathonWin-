// Деньги приходят из API десятичной строкой ("1250.00"). Интерфейс их не складывает и не переводит
// в число: только раскладывает по разрядам. Так не появляются ошибки округления float.

export const NBSP = " ";
export const MINUS = "−";

const DECIMAL_RE = /^([+-])?(\d+)(?:\.(\d{1,2}))?$/;

export class MoneyFormatError extends Error {
  constructor(value: string) {
    super(`Сумма не в формате десятичной строки: ${JSON.stringify(value)}`);
    this.name = "MoneyFormatError";
  }
}

export interface MoneyParts {
  sign: "" | "-" | "+";
  integer: string; // уже с разрядами
  fraction: string; // всегда два знака
}

export function splitAmount(amount: string): MoneyParts {
  const m = DECIMAL_RE.exec(amount.trim());
  if (!m) throw new MoneyFormatError(amount);
  const [, rawSign = "", rawInt = "0", rawFrac = ""] = m;
  const int = rawInt.replace(/^0+(?=\d)/, "");
  const fraction = rawFrac.padEnd(2, "0");
  const isZero = /^0+$/.test(int) && /^0+$/.test(fraction);
  const sign = isZero ? "" : (rawSign as MoneyParts["sign"]);
  return { sign, integer: groupThousands(int), fraction };
}

function groupThousands(digits: string): string {
  const out: string[] = [];
  for (let end = digits.length; end > 0; end -= 3) {
    out.unshift(digits.slice(Math.max(0, end - 3), end));
  }
  return out.join(NBSP);
}

export interface FormatMoneyOptions {
  /** Показать «+» у поступлений. */
  showPlus?: boolean;
}

/** "1250.00", "BYN" → "1 250,00 BYN" (разряды и валюта через неразрывный пробел, минус — «−»). */
export function formatMoney(amount: string, currency?: string, opts: FormatMoneyOptions = {}): string {
  const { sign, integer, fraction } = splitAmount(amount);
  const isZero = integer === "0" && fraction === "00";
  let signText = "";
  if (sign === "-") signText = MINUS;
  else if (opts.showPlus && !isZero) signText = "+";
  const body = `${signText}${integer},${fraction}`;
  return currency ? `${body}${NBSP}${currency}` : body;
}
