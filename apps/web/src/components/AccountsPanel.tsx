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

export function AccountsPanel({ items }: { items: AccountWithBalance[] }) {
  return (
    <section className="panel accounts" aria-labelledby="accounts-title">
      <h2 id="accounts-title" className="panel__title">
        {t("home.accounts_title")}
      </h2>
      <ul className="accounts__list">
        {items.map(({ account, balance }) => (
          <li key={account.id} className="account" data-default={account.is_default ? "true" : undefined}>
            <div className="account__name">
              {account.title ? <BankText value={account.title} /> : t(KIND_KEY[account.kind])}
            </div>
            <div className="account__iban iban">{formatIban(account.iban)}</div>
            {balance ? (
              <dl className="account__figures">
                <div className="account__figure account__figure--main">
                  <dt>{t("home.balance")}</dt>
                  <dd>
                    <Money amount={balance.balance} currency={balance.currency} className="account__balance" />
                  </dd>
                </div>
                <div className="account__figure">
                  <dt>{t("home.available")}</dt>
                  <dd>
                    <Money amount={balance.available} currency={balance.currency} />
                  </dd>
                </div>
              </dl>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
