import type { AccountWithBalance } from "../components/AccountsPanel";
import type { Transaction } from "../contracts/bank";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { t } from "../texts";
import type { Preset } from "./preset";

/** Счёт из ссылки, а если его нет — основной. */
export function chooseAccount(accounts: readonly AccountWithBalance[], id: string | undefined): AccountWithBalance | undefined {
  return accounts.find((a) => a.account.id === id) ?? accounts.find((a) => a.account.is_default) ?? accounts[0];
}

/** «Отбор из ответа помощника: с … по …, сумма 800,00» и кнопка «Вся выписка». */
export function FixedNote({ preset, names, onAll }: { preset: Preset; names: readonly Transaction[]; onAll: () => void }) {
  const payee = preset.payee ? names.find((x) => x.counterparty_id === preset.payee)?.counterparty_name : "";
  const parts = [
    t("money.statement.preset_period", { from: formatDate(preset.from), to: formatDate(preset.to) }),
    preset.amount ? t("money.statement.preset_amount", { amount: formatMoney(preset.amount, names[0]?.currency) }) : "",
    payee ?? "",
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
