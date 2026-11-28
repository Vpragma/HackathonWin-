import type { IconName } from "../components/Icon";
import { hasText, t } from "../texts";

/**
 * Категория операции для показа: значок, цвет (data-cat → токены --cat-*) и слово.
 * Категорию ставит банк (Transaction.spending — по коду MCC и правилам; раньше — Transaction.category);
 * интерфейс только переводит код в вид.
 * Незнакомый код — «Прочее», пустой — «Без категории»: честно, без угадывания по названию.
 */
export type CategoryKey =
  | "groceries"
  | "cafe"
  | "fuel"
  | "transport"
  | "travel"
  | "telecom"
  | "rent"
  | "suppliers"
  | "ads"
  | "taxes"
  | "salary"
  | "fees"
  | "cash"
  | "other"
  | "none"
  | "income"
  | "transfer"
  | "credit";

const ALIASES: Record<string, CategoryKey> = {
  // коды банка первой версии данных
  supplier: "suppliers",
  tax: "taxes",
  fszn: "taxes",
  bank_fee: "fees",
  fee: "fees",
  acquiring: "income",
  customer: "income",
  personal_income: "transfer",
  own_transfer: "transfer",
  fx: "transfer",
  deposit: "transfer",
  loan: "credit",
};

const KEYS: readonly CategoryKey[] = ["groceries", "cafe", "fuel", "transport", "travel", "telecom", "rent", "suppliers", "ads", "taxes", "salary", "fees", "cash", "other", "none", "income", "transfer", "credit"];

export function categoryKey(code: string | null | undefined, direction?: string): CategoryKey {
  if (!code) return direction === "credit" ? "income" : "none";
  if ((KEYS as readonly string[]).includes(code)) return code as CategoryKey;
  return ALIASES[code] ?? "other";
}

export function categoryIcon(key: CategoryKey): IconName {
  return `cat-${key}` as IconName;
}

/** Почему операция в этой категории: «MCC 5411» или правило банка словами (docs/10, раздел 2.5). */
export function categoryReason(reason: string | null | undefined): string | null {
  if (!reason || reason === "none" || reason === "rule:incoming") return null;
  if (reason.startsWith("mcc:")) return t("money.reason.mcc", { code: reason.slice(4) });
  const path = `money.reason.rule.${reason.replace(/^rule:/, "")}`;
  return hasText(path) ? t(path) : t("money.reason.rule.bank");
}

export function categoryLabel(key: CategoryKey): string {
  const path = `lists.categories.${key}`;
  return hasText(path) ? t(path) : t("lists.categories.other");
}
