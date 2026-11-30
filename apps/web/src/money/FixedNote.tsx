import type { AccountWithBalance } from "../components/AccountsPanel";
import type { Transaction } from "../contracts/bank";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { hasAgentText, t, tAgent, type AgentTextKey } from "../texts";
import type { Preset } from "./preset";
import "./fixed-note.css";

/** Счёт из ссылки, а если его нет — основной. */
export function chooseAccount(accounts: readonly AccountWithBalance[], id: string | undefined): AccountWithBalance | undefined {
  return accounts.find((a) => a.account.id === id) ?? accounts.find((a) => a.account.is_default) ?? accounts[0];
}

/** Что не показано при отборе: у поступлений — списания, и наоборот. Ноль на их месте — неправда (круг 2, находка 44). */
export function hidden(side: "credit" | "debit", direction: Preset["direction"]): boolean {
  return direction !== "all" && direction !== side;
}

/** Категория словом — тем же, каким её назвал помощник: «Налоги», «Аренда». */
function categoryName(key: string): string {
  const name = `categories.${key}`;
  return hasAgentText(name) ? tAgent(name as AgentTextKey) : key;
}

/**
 * «Отбор из ответа помощника: с … по …, только поступления, сумма 800,00» и кнопка «Вся выписка». Направление и слово — какие
 * сейчас на экране: человек мог их сменить.
 */
export function FixedNote({ preset, names, direction, word, onAll }: { preset: Preset; names: readonly Transaction[]; direction: Preset["direction"]; word: string; onAll: () => void }) {
  const payee = preset.payee ? names.find((x) => x.counterparty_id === preset.payee)?.counterparty_name : "";
  const parts = [
    t("money.statement.preset_period", { from: formatDate(preset.from), to: formatDate(preset.to) }),
    direction === "all" ? "" : t(`money.statement.preset_${direction}`),
    word ? t("money.statement.filter_note", { word }) : "",
    preset.amount ? t("money.statement.preset_amount", { amount: formatMoney(preset.amount, names[0]?.currency) }) : "",
    payee ?? "",
    preset.category ? t("money.statement.preset_category", { category: categoryName(preset.category) }) : "",
  ].filter(Boolean);
  return (
    <p className="statement__preset" role="status">
      <span>{t("money.statement.preset", { filter: parts.join(", ") })}</span>
      <button type="button" className="chip" onClick={onAll}>
        {t("money.statement.preset_all")}
      </button>
    </p>
  );
}
