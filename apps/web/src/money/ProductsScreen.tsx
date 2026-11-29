import { useSearchParams } from "react-router";
import type { Card } from "../contracts/bank_wave2";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { Money } from "../components/Money";
import { shortIban } from "../format/iban";
import { HeroMoney } from "../home/Widgets";
import { useShell } from "../shell/ShellContext";
import { t, type TextKey } from "../texts";
import { CardsScreen } from "./CardsScreen";
import { LoansScreen } from "./LoansScreen";
import { Loaded } from "./parts";
import { useLoad } from "./useLoad";

type Tab = "cards" | "accounts" | "deposit" | "credit";
const TABS: { key: Tab; label: TextKey }[] = [
  { key: "cards", label: "v2.products.cards" },
  { key: "accounts", label: "v2.products.accounts" },
  { key: "deposit", label: "v2.products.deposit" },
  { key: "credit", label: "v2.products.credit" },
];

/**
 * «Продукты» (docs/12, раздел 2, по образцу белорусского банка): вкладки «Карты / Счета / Депозит / Кредит»
 * с подчёркиванием, плитка продукта с крупной суммой и подписью, одна кнопка-контур во всю ширину внизу —
 * она открывает разговор с помощником с начатой фразой: заявку готовит он, отправляет человек.
 */
export function ProductsScreen() {
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab");
  const tab: Tab = TABS.some((x) => x.key === asked) ? (asked as Tab) : "cards";
  return (
    <div className="page products">
      <main className="page__main page__main--wide">
        <div className="page__head">
          <h1 className="page__title">{t("nav.products")}</h1>
        </div>
        <div className="tabs" role="tablist" aria-label={t("nav.products")}>
          {TABS.map((x) => (
            <button
              key={x.key}
              type="button"
              role="tab"
              id={`tab-${x.key}`}
              aria-selected={tab === x.key}
              aria-controls={`panel-${x.key}`}
              className="tabs__item"
              onClick={() => setParams({ tab: x.key }, { replace: true })}
            >
              {t(x.label)}
            </button>
          ))}
        </div>
        <section role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="products__panel">
          {tab === "cards" ? <CardsTab /> : tab === "accounts" ? <AccountsTab /> : tab === "deposit" ? <DepositTab /> : <LoansScreen embedded />}
        </section>
      </main>
    </div>
  );
}

function CardsTab() {
  const { draft, refreshKey } = useShell();
  const cards = useLoad((api, token) => api.bank.listCards(token).catch(() => [] as Card[]), [refreshKey]);
  return (
    <>
      <Loaded state={cards.state} reload={cards.reload}>
        {(items) =>
          items.length === 0 ? (
            <p className="tile tile__empty">{t("v2.products.no_cards")}</p>
          ) : (
            <ul className="product-list">
              {items.map((c) => (
                <li key={c.id} className="product" data-status={c.status ?? "active"}>
                  <span className="product__card" aria-hidden="true">
                    <span className="product__card-chip" />
                    <span className="product__card-num num">{c.masked_number.replace(/\*+\s*/, "")}</span>
                  </span>
                  <span className="product__body">
                    <span className="product__amount num">
                      {c.daily_limit ? <HeroMoney amount={c.daily_limit} currency={c.currency ?? "BYN"} /> : null}
                    </span>
                    <span className="product__sub">
                      <span className="num">{c.masked_number}</span>
                      <span className="product__dot" aria-hidden="true" />
                      <BankText value={c.title} />
                    </span>
                    <span className="product__meta">
                      {c.daily_limit ? t("v2.products.limit_line", { used: (c.daily_used ?? "0.00").replace(".", ",") }) : null}
                      {c.status === "blocked" ? <span className="status-pill" data-tone="warn">{t("v2.products.blocked")}</span> : null}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          )
        }
      </Loaded>
      <CardsScreen embedded />
      <button type="button" className="button button--outline button--wide products__new" onClick={() => draft(t("v2.products.new_card_ask"))}>
        {t("v2.products.new_card")}
      </button>
    </>
  );
}

function AccountsTab() {
  const { overview, draft } = useShell();
  if (overview.status !== "ready") return <span className="skeleton skeleton--hero" />;
  const accounts = overview.data.accounts.filter((a) => a.account.kind !== "deposit");
  return (
    <>
      <ul className="product-list">
        {accounts.map(({ account, balance }) => (
          <li key={account.id} className="product">
            <span className="product__badge" aria-hidden="true">
              <Icon name="wallet" size={20} />
              <span className="product__code">{account.currency}</span>
            </span>
            <span className="product__body">
              <span className="product__amount">{balance ? <HeroMoney amount={balance.available} currency={balance.currency} /> : null}</span>
              <span className="product__sub">
                <BankText value={account.title} />
                <span className="product__dot" aria-hidden="true" />
                <span className="iban">{shortIban(account.iban)}</span>
              </span>
              {balance && balance.available !== balance.balance ? (
                <span className="product__meta">
                  {t("home.balance")} <Money amount={balance.balance} currency={balance.currency} />
                </span>
              ) : null}
            </span>
          </li>
        ))}
      </ul>
      <button type="button" className="button button--outline button--wide products__new" onClick={() => draft(t("v2.products.statement_ask"))}>
        {t("v2.products.certificate")}
      </button>
    </>
  );
}

function DepositTab() {
  const { overview, draft } = useShell();
  if (overview.status !== "ready") return <span className="skeleton skeleton--hero" />;
  const deposits = overview.data.accounts.filter((a) => a.account.kind === "deposit");
  return (
    <>
      {deposits.length === 0 ? (
        <p className="tile tile__empty">{t("v2.products.no_deposit")}</p>
      ) : (
        <ul className="product-list">
          {deposits.map(({ account, balance }) => (
            <li key={account.id} className="product">
              <span className="product__badge" aria-hidden="true">
                <Icon name="lock" size={20} />
              </span>
              <span className="product__body">
                <span className="product__amount">{balance ? <HeroMoney amount={balance.balance} currency={balance.currency} /> : null}</span>
                <span className="product__sub">
                  <BankText value={account.title} />
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
      <button type="button" className="button button--outline button--wide products__new" onClick={() => draft(t("v2.products.deposit_ask"))}>
        {t("v2.products.new_deposit")}
      </button>
    </>
  );
}
