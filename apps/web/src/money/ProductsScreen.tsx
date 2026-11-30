import { useSearchParams } from "react-router";
import { BankText } from "../components/BankText";
import { Money } from "../components/Money";
import { shortIban } from "../format/iban";
import { HeroMoney } from "../home/Widgets";
import { useShell } from "../shell/ShellContext";
import { BackToBank } from "../v4/BackToBank";
import { t, type TextKey } from "../texts";
import { EmptyNote } from "../v4/Art";
import { AssistantSays } from "../v4/AssistantSays";
import { Duo } from "../v4/Duo";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { kop } from "./num";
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
          <BackToBank />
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
        <ProductVoice tab={tab} />
        <section role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="products__panel">
          {tab === "cards" ? <CardsTab /> : tab === "accounts" ? <AccountsTab /> : tab === "deposit" ? <DepositTab /> : <LoansScreen embedded />}
        </section>
      </main>
    </div>
  );
}

/** Одна фраза помощника о том, что на вкладке, и действие: числа и названия — из данных банка на этом же экране. */
function ProductVoice({ tab }: { tab: Tab }) {
  const { draft, ask, overview, refreshKey } = useShell();
  const cashback = useLoad((api, token) => api.money.cashback(token, 6), [refreshKey]);
  const loans = useLoad((api, token) => api.money.loans(token), [refreshKey]);
  const say = (line: string, action: string, act: () => void) => (
    <AssistantSays status={false}>
      <p>
        {line}{" "}
        <button type="button" className="says__link" onClick={act}>
          {action}
        </button>
      </p>
    </AssistantSays>
  );
  if (tab === "cards") {
    if (cashback.state.status !== "ready") return null;
    const best = cashback.state.data.reliable ? (cashback.state.data.offers ?? [])[0] : undefined;
    const name = best?.product.title.replace(/^.*«(.+)».*$/, "$1") ?? "";
    return best && Number(best.net_year) > 0
      ? say(t("v6.voice.cards", { card: `«${name}»` }), t("v6.voice.cards_action"), () => ask(t("money.cards.order_phrase", { card: name })))
      : say(t("v6.voice.cards_none"), t("v2.products.new_card"), () => draft(t("v2.products.new_card_ask")));
  }
  if (tab === "accounts") return say(t("v6.voice.accounts"), t("v2.products.certificate"), () => draft(t("v2.products.statement_ask")));
  if (tab === "deposit") {
    const has = overview.status === "ready" && overview.data.accounts.some((a) => a.account.kind === "deposit");
    return has ? null : say(t("v6.voice.deposit"), t("v2.products.new_deposit"), () => draft(t("v2.products.deposit_ask")));
  }
  if (loans.state.status !== "ready") return null;
  const loan = loans.state.data.find((x) => x.status === "active");
  return loan?.next_payment
    ? say(t("v6.voice.credit", { date: formatDate(loan.next_payment.due), amount: formatMoney(loan.next_payment.payment, "BYN") }), t("v6.voice.credit_action"), () => draft(t("money.loans.phrase_full")))
    : null;
}

/** «**** 4821» → «•• 4821»: номер карты и счёта скрыт одинаково на всех экранах. */
function maskedCard(value: string): string {
  return value.replace(/^\*+/, "••");
}

function CardsTab() {
  const { refreshKey } = useShell();
  const cards = useLoad((api, token) => api.bank.listCards(token), [refreshKey]);
  return (
    <>
      <Loaded state={cards.state} reload={cards.reload}>
        {(items) =>
          items.length === 0 ? (
            <div className="tile">
              <EmptyNote art="card">{t("v2.products.no_cards")}</EmptyNote>
            </div>
          ) : (
            <ul className="product-list p7-scope">
              {items.map((c) => {
                const limit = kop(c.daily_limit);
                const used = kop(c.daily_used ?? "0.00");
                return (
                  <li key={c.id} className="product product--card" data-status={c.status ?? "active"}>
                    <span className="row__badge">
                      <Duo name="card" size={22} />
                    </span>
                    <span className="product__body">
                      <span className="product__name">
                        <BankText value={c.title} /> <span className="num">{maskedCard(c.masked_number)}</span>
                        {c.status === "blocked" ? <span className="status-pill" data-tone="warn">{t("v2.products.blocked")}</span> : null}
                      </span>
                      {/* лимит — это предел трат на день, а не остаток: сначала слово, потом число, и полоска — сколько потрачено */}
                      {c.daily_limit ? (
                        <>
                          <span className="product__meta num">
                            {t("v6.card_limit", { used: formatMoney(c.daily_used ?? "0.00"), limit: formatMoney(c.daily_limit, c.currency ?? "BYN") })}
                          </span>
                          <svg className="offer__bar" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true" focusable="false">
                            <rect className="bars__rail" x="0" y="0" width="100" height="6" />
                            <rect className="offer__bar-fill" x="0" y="0" width={limit > 0 ? Math.min(100, (used / limit) * 100) : 0} height="6" />
                          </svg>
                        </>
                      ) : null}
                    </span>
                  </li>
                );
              })}
            </ul>
          )
        }
      </Loaded>
      <CardsScreen embedded />
    </>
  );
}

function AccountsTab() {
  const { overview, draft } = useShell();
  if (overview.status !== "ready") return <span className="skeleton skeleton--hero" />;
  const accounts = overview.data.accounts.filter((a) => a.account.kind !== "deposit");
  return (
    <>
      <ul className="product-list p7-scope">
        {accounts.map(({ account, balance }) => (
          <li key={account.id} className="product">
            <span className="row__badge">
              <Duo name="wallet" size={22} />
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
      <button type="button" className="button button--secondary products__new" onClick={() => draft(t("v2.products.statement_ask"))}>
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
        <div className="tile">
          <EmptyNote art="lock">{t("v2.products.no_deposit")}</EmptyNote>
        </div>
      ) : (
        <ul className="product-list p7-scope">
          {deposits.map(({ account, balance }) => (
            <li key={account.id} className="product">
              <span className="row__badge">
                <Duo name="lock" size={22} />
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
      <button type="button" className="button button--secondary products__new" onClick={() => draft(t("v2.products.deposit_ask"))}>
        {t("v2.products.new_deposit")}
      </button>
    </>
  );
}
