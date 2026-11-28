import type { Account, Balance } from "../contracts/bank";
import { formatIban } from "../format/iban";
import { t } from "../texts";
import { BankText } from "./BankText";
import { Money } from "./Money";

export interface AccountWithBalance {
  account: Account;
  balance: Balance | null;
}

const KIND_KEY = {
  current: "home.account_types.current",
  currency: "home.account_types.currency",
  card: "home.account_types.card",
  deposit: "home.account_types.deposit",
} as const;

/** Счета строками выписки: название и IBAN слева, остаток справа, главный счёт — крупно. */
export function AccountsPanel({ items }: { items: AccountWithBalance[] }) {
  return (
    <section className="panel accounts" aria-labelledby="accounts-title">
      <h2 id="accounts-title" className="panel__title">
        {t("home.accounts_title")}
      </h2>
      <ul className="rows">
        {items.map(({ account, balance }) => (
          <li key={account.id} className="account-row" data-default={account.is_default ? "true" : undefined}>
            <div className="account-row__who">
              <div className="account-row__name">{account.title ? <BankText value={account.title} /> : t(KIND_KEY[account.kind])}</div>
              <div className="account-row__iban iban">{formatIban(account.iban)}</div>
            </div>
            {balance ? (
              <dl className="account-row__figures">
                <div className="account-row__balance">
                  <dt className="visually-hidden">{t("home.balance")}</dt>
                  <dd>
                    <Money amount={balance.balance} currency={balance.currency} />
                  </dd>
                </div>
                {/* «Доступно» — только если отличается от остатка: повтор той же суммы ничего не говорит. */}
                {balance.available !== balance.balance ? (
                  <div className="account-row__available">
                    <dt>{t("home.available")}</dt>
                    <dd>
                      <Money amount={balance.available} currency={balance.currency} />
                    </dd>
                  </div>
                ) : null}
              </dl>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
