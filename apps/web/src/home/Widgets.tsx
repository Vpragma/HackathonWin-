import { useMemo } from "react";
import { Link } from "react-router";
import type { Document, Transaction } from "../contracts/bank";
import type { Loan, SpendingReport } from "../contracts/bank_money";
import type { AccountWithBalance } from "../components/AccountsPanel";
import { signable } from "../components/BankRail";
import { BankText } from "../components/BankText";
import { OWN_MOVES } from "../sign/DocDetails";
import { docTitle } from "../components/docTitle";
import { ATTACH_ACCEPT } from "../chat/Attachment";
import { Icon, type IconName } from "../components/Icon";
import { BigMoney, Money } from "../components/Money";
import { TxList } from "../components/TxList";
import { categoryKey, categoryLabel } from "../format/category";
import { formatDate } from "../format/date";
import { shortIban } from "../format/iban";
import { formatMoney } from "../format/money";
import type { Obligation } from "../contracts/bank";
import { t, tList } from "../texts";
import { EmptyNote } from "../v4/Art";
import { Flag } from "../v7/marks";
import { Ribbon } from "../v7/MoneyPicture";
import { Duo, duoOf } from "../v4/Duo";
import { kindIcon, payeeShort } from "../v4/PaymentsScreen";
import { upcomingRows } from "./Dashboard";

/**
 * Плитки главного экрана второго вида (docs/12-design-v2.md): крупные плитки-виджеты, цифры огромные,
 * мало текста. Все суммы — из банка: интерфейс их только раскладывает по разрядам.
 */

/** Крупная сумма главного экрана и плиток: то же правило, что у карточки подписи (components/Money). */
export function HeroMoney({ amount, currency, className }: { amount: string; currency: string; className?: string }) {
  return <BigMoney amount={amount} currency={currency} className={["hero-money", className].filter(Boolean).join(" ")} />;
}

/** Остаток главного счёта — самый крупный элемент экрана. */
export function HeroBalance({ accounts }: { accounts: AccountWithBalance[] }) {
  const main = accounts.find((a) => a.account.is_default) ?? accounts[0];
  if (!main?.balance) return null;
  return (
    <section className="hero" aria-labelledby="hero-title">
      <h2 id="hero-title" className="hero__label">
        <BankText value={main.account.title} /> <span className="iban">{shortIban(main.account.iban)}</span>
      </h2>
      <p className="hero__amount" aria-label={`${t("v2.available")}: ${formatMoney(main.balance.available, main.balance.currency)}`}>
        <HeroMoney amount={main.balance.available} currency={main.balance.currency} />
      </p>
      <p className="hero__sub">{t("v2.available")}</p>
    </section>
  );
}

type DraftAction = "pay" | "self" | "invoice";

const ACTIONS: { key: DraftAction; icon: IconName }[] = [
  { key: "pay", icon: "arrow-right" },
  { key: "self", icon: "transfer" },
  { key: "invoice", icon: "camera" },
];

/** Ряд круглых быстрых действий под остатком. Ничего не отправляют сами: открывают разговор с начатой фразой. */
export function QuickActions({ onDraft, onFile }: { onDraft: (text: string) => void; onFile?: (file: File) => void }) {
  return (
    <nav className="actions" aria-label={t("v2.actions_label")}>
      {ACTIONS.map((a) =>
        a.key === "invoice" && onFile ? (
          // «Счёт по фото»: одно касание — выбор файла или снимок; файл сразу уходит помощнику (docs/14)
          <label key={a.key} className="action">
            <input
              type="file"
              accept={ATTACH_ACCEPT}
              className="visually-hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) onFile(file);
              }}
            />
            <span className="action__circle">
              <Icon name={a.icon} size={22} />
            </span>
            <span className="action__label">{t(`v2.action.${a.key}`)}</span>
          </label>
        ) : (
          <button key={a.key} type="button" className="action" onClick={() => onDraft(t(`v2.action_ask.${a.key}`))}>
            <span className="action__circle">
              <Icon name={a.icon} size={22} />
            </span>
            <span className="action__label">{t(`v2.action.${a.key}`)}</span>
          </button>
        ),
      )}
      <Link className="action" to="/statement">
        <span className="action__circle">
          <Icon name="statement" size={22} />
        </span>
        <span className="action__label">{t("v2.action.statement")}</span>
      </Link>
    </nav>
  );
}

/** «Ждут подписи»: здесь нужен человек — единственная плитка с главным цветом. */
export function AwaitingTile({ documents }: { documents: Document[] }) {
  const { all: waiting, count } = signable(documents);
  return (
    <section className="tile tile--awaiting p7-scope" data-has={waiting.length ? "true" : undefined} aria-labelledby="awaiting-tile-title">
      <header className="tile__head">
        <h2 id="awaiting-tile-title" className="tile__title">
          {t("v2.tile.awaiting")}
          {count ? <span className="count-badge num">{count}</span> : null}
        </h2>
        <Link className="tile__more" to="/sign">
          {t("v2.tile.all")}
          <Icon name="chevron-right" size={16} />
        </Link>
      </header>
      {waiting.length === 0 ? (
        <EmptyNote art="shield">{t("v2.tile.awaiting_none")}</EmptyNote>
      ) : (
        <ul className="rows">
          {waiting.slice(0, 3).map((doc, i) => (
            <li key={doc.id}>
              {doc.fraud_hold && !waiting[i - 1]?.fraud_hold ? <p className="rows__sub">{t("v6.held")}</p> : null}
              <Link className="row" data-by={doc.created_via === "web" ? "human" : "agent"} to={`/documents/${encodeURIComponent(doc.id)}`} aria-label={t("lists.doc_open", { doc_number: doc.number })}>
                <span className="row__badge" data-hold={doc.fraud_hold ? "true" : undefined} data-by={doc.created_via === "web" ? "human" : "agent"}>
                  <Duo name={duoOf(doc.fraud_hold ? "alert" : kindIcon(doc))} size={22} />
                </span>
                <span className="row__who">
                  <BankText className="row__name" value={doc.payee?.name && !OWN_MOVES.has(doc.type ?? "") ? payeeShort(doc.payee.name) : doc.title} />
                  <span className="row__meta" title={docTitle(doc)}>
                    <span className="visually-hidden">{docTitle(doc)}</span>
                    <span className="num" aria-hidden="true">
                      {t("lists.doc_short", { doc_number: doc.number, date: formatDate(doc.created_at) })}
                    </span>
                  </span>
                </span>
                {doc.amount ? <Money amount={doc.total_debit ?? doc.amount} currency={doc.currency ?? undefined} className="row__sum" /> : null}
                {doc.fraud_hold ? null : <Flag />}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {count ? (
        <Link className="tile__ask tile__sign" to="/sign">
          {t("v6.home.open_sign")}
        </Link>
      ) : null}
    </section>
  );
}

/**
 * Траты за месяц: итог и мини-график по категориям; «Разобрать траты» — вопрос помощнику в одно касание.
 * Банк не ответил — так и сказано, с «Повторить»: «трат нет» — только когда банк ответил, что их нет.
 */
export function SpendingTile({
  report,
  monthIndex,
  failed = false,
  onRetry,
  onAsk,
}: {
  report: SpendingReport | null;
  monthIndex: number;
  failed?: boolean;
  onRetry?: () => void;
  onAsk?: (text: string) => void;
}) {
  const month = tList("v2.months_in")[monthIndex] ?? "";
  const groups = useMemo(() => (report?.groups ?? []).filter((g) => Number(g.amount) > 0).slice(0, 5), [report]);
  return (
    <section className="tile tile--spending p7-scope" aria-labelledby="spending-tile-title">
      <header className="tile__head">
        <h2 id="spending-tile-title" className="tile__title">
          {t("v2.tile.spending", { month })}
        </h2>
        <Link className="tile__more" to="/analytics">
          {t("v2.tile.all")}
          <Icon name="chevron-right" size={16} />
        </Link>
      </header>
      {failed ? (
        <div className="notice notice--danger" role="alert">
          <p>{t("v2.tile.spending_failed")}</p>
          {onRetry ? (
            <button type="button" className="button button--secondary" onClick={onRetry}>
              {t("actions.retry")}
            </button>
          ) : null}
        </div>
      ) : report ? (
        <>
          <p className="tile__amount">
            <HeroMoney amount={report.total} currency={report.currency ?? "BYN"} />
          </p>
          {groups.length ? (
            <>
              {/* лента показывает доли: одна статья — сплошная полоса без смысла, её не рисуем */}
              {groups.length > 1 ? (
                <Ribbon
                  label={groups.map((g) => `${categoryLabel(categoryKey(g.key))}: ${g.share_percent} %`).join(", ")}
                  parts={groups.map((g) => ({ key: g.key, name: categoryLabel(categoryKey(g.key)), share: g.share_percent }))}
                />
              ) : null}
              <ul className="k7" data-single={groups.length > 1 ? undefined : "true"}>
                {groups.slice(0, 3).map((g, i) => (
                  <li key={g.key} className="k7__row">
                    {groups.length > 1 ? <span className="h7 k7__swatch" data-hatch={i} aria-hidden="true" /> : null}
                    <span className="k7__name">{categoryLabel(categoryKey(g.key))}</span>
                    <span className="k7__sum amount">{formatMoney(g.amount)}</span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <EmptyNote art="chart">{t("v2.tile.spending_none")}</EmptyNote>
          )}
          {onAsk && groups.length > 1 ? (
            <button type="button" className="button button--secondary button--small tile__ask" onClick={() => onAsk(t("v2.tile.spending_ask", { month }))}>
              {t("v2.tile.spending_ask_label")}
            </button>
          ) : null}
        </>
      ) : (
        <span className="skeleton skeleton--amount" role="status" aria-label={t("home.loading")} />
      )}
    </section>
  );
}

/** Ближайшие обязательные платежи и платёж по кредиту — из календаря банка. */
export function UpcomingTile({ obligations, loans, failed = false }: { obligations: Obligation[]; loans: Loan[]; failed?: boolean }) {
  const rows = upcomingRows(obligations, loans).slice(0, 3);
  return (
    <section className="tile tile--upcoming p7-scope" aria-labelledby="upcoming-tile-title">
      <header className="tile__head">
        <h2 id="upcoming-tile-title" className="tile__title">
          {t("v2.tile.upcoming")}
        </h2>
      </header>
      {rows.length === 0 && failed ? (
        <p className="tile__empty">{t("v2.tile.upcoming_failed")}</p>
      ) : rows.length === 0 ? (
        <EmptyNote art="calendar">{t("dash.upcoming_empty")}</EmptyNote>
      ) : (
        <ul className="rows">
          {rows.map((o) => (
            <li key={o.id} className="row" data-overdue={o.overdue ? "true" : undefined}>
              <span className="row__badge" data-cat={o.loan ? "credit" : "taxes"}>
                <Duo name={o.loan ? "percent" : "bank"} size={20} />
              </span>
              <span className="row__who">
                {o.loan ? (
                  <Link className="row__name" to="/products?tab=credit">
                    {o.title}
                  </Link>
                ) : (
                  <BankText className="row__name" value={o.title} />
                )}
                <span className="row__meta num">{t("dash.upcoming_due", { date: formatDate(o.due) })}</span>
              </span>
              <Money amount={o.amount} currency={o.currency} className="row__sum" />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Другие счета маленькими плитками: валютный, депозит. */
export function AccountsTiles({ accounts }: { accounts: AccountWithBalance[] }) {
  const main = accounts.find((a) => a.account.is_default) ?? accounts[0];
  const others = accounts.filter((a) => a !== main && a.balance);
  if (!others.length) return null;
  return (
    <section className="minitiles" aria-label={t("v2.tile.accounts")}>
      {others.map(({ account, balance }) => (
        <Link key={account.id} to="/products?tab=accounts" className="minitile">
          <span className="row__badge"><Duo name={account.kind === "deposit" ? "lock" : "wallet"} size={22} /></span>
          <span className="minitile__amount num">{balance ? <Money amount={balance.balance} currency={balance.currency} /> : null}</span>
          <BankText className="minitile__name" value={account.title} />
        </Link>
      ))}
    </section>
  );
}

/** Последние операции плиткой: три–пять строк и «Все». */
export function RecentTile({ transactions }: { transactions: Transaction[] }) {
  return (
    <section className="tile tile--recent p7-scope" aria-labelledby="recent-tile-title">
      <header className="tile__head">
        <h2 id="recent-tile-title" className="tile__title">
          {t("v2.tile.recent")}
        </h2>
        <Link className="tile__more" to="/statement">
          {t("v2.tile.all")}
          <Icon name="chevron-right" size={16} />
        </Link>
      </header>
      <TxList items={transactions} limit={5} compact />
    </section>
  );
}
