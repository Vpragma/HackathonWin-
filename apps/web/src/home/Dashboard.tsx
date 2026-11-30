import { useEffect, useState } from "react";
import { Link } from "react-router";
import type { Document, Invoice, Obligation, Transaction } from "../contracts/bank";
import type { Loan } from "../contracts/bank_money";
import type { AccountWithBalance } from "../components/AccountsPanel";
import { awaitingHuman } from "../components/BankRail";
import { BankText } from "../components/BankText";
import { docTitle } from "../components/docTitle";
import { Icon, type IconName } from "../components/Icon";
import { Money } from "../components/Money";
import { TxList } from "../components/TxList";
import { formatDate } from "../format/date";
import { shortIban } from "../format/iban";
import { formatMoney } from "../format/money";
import { useSession } from "../session/SessionProvider";
import { t, tList } from "../texts";
import { docValues } from "../sign/words";

const hourFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Minsk", hour: "2-digit", hour12: false });
const weekdayIdx = new Intl.DateTimeFormat("en-US", { timeZone: "Europe/Minsk", weekday: "short" });
const longDate = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Minsk", day: "numeric", month: "long" });
const isoDay = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Minsk", year: "numeric", month: "2-digit", day: "2-digit" });
const WEEK = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** «Индивидуальный предприниматель Кравченко Ольга Николаевна» → «Ольга Николаевна». */
export function greetName(fullName: string, fallback: string): string {
  const words = fullName
    .replace(/индивидуальный предприниматель/i, "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  return words.length === 3 ? `${words[1]} ${words[2]}` : fallback;
}

export function greetingKey(now: Date = new Date()): "morning" | "day" | "evening" | "night" {
  const hour = Number(hourFmt.format(now)) % 24;
  if (hour >= 5 && hour < 12) return "morning";
  if (hour >= 12 && hour < 17) return "day";
  if (hour >= 17 && hour < 23) return "evening";
  return "night";
}

/** Приветствие по имени и сегодняшняя дата: главный экран не начинается с пустого листа. */
export function Greeting({ now = new Date() }: { now?: Date }) {
  const { session } = useSession();
  if (!session) return null;
  const name = greetName(session.client.name, session.client.short_name);
  const weekday = tList("dash.weekdays")[WEEK.indexOf(weekdayIdx.format(now))] ?? "";
  return (
    <header className="greeting">
      <h1 className="greeting__title">{t(`dash.greeting.${greetingKey(now)}`, { name })}</h1>
      <p className="greeting__date">{t("dash.today_line", { weekday, date: longDate.format(now) })}</p>
    </header>
  );
}

/** Счета: главный — крупным числом, остальные — строками. Суммы — из банка, интерфейс их не складывает. */
export function AccountsCard({ accounts }: { accounts: AccountWithBalance[] }) {
  const main = accounts.find((a) => a.account.is_default) ?? accounts[0];
  const others = accounts.filter((a) => a !== main);
  return (
    <section className="card accounts-card" aria-labelledby="accounts-card-title">
      <h2 id="accounts-card-title" className="card__title">
        {t("home.accounts_title")}
      </h2>
      {main ? (
        <div className="accounts-card__main">
          <p className="accounts-card__label">
            <BankText value={main.account.title} /> <span className="iban">{shortIban(main.account.iban)}</span>
          </p>
          {main.balance ? (
            <>
              <p className="accounts-card__balance">
                <Money amount={main.balance.available} currency={main.balance.currency} />
              </p>
              <p className="accounts-card__hint">
                {t("dash.available_now")}
                {main.balance.available !== main.balance.balance ? (
                  <>
                    {" · "}
                    {t("home.balance")} <Money amount={main.balance.balance} currency={main.balance.currency} />
                  </>
                ) : null}
              </p>
            </>
          ) : null}
        </div>
      ) : null}
      {others.length ? (
        <ul className="accounts-card__rows">
          {others.map(({ account, balance }) => (
            <li key={account.id} className="accounts-card__row">
              <span className="icon-tile icon-tile--plain">
                <Icon name={account.kind === "deposit" ? "lock" : "wallet"} size={18} />
              </span>
              <span className="accounts-card__who">
                <BankText className="accounts-card__name" value={account.title} />
                <span className="accounts-card__iban iban">{shortIban(account.iban)}</span>
              </span>
              {balance ? <Money amount={balance.balance} currency={balance.currency} className="accounts-card__sum" /> : null}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

/** Ждут подписи: единственный оранжевый блок на экране — здесь нужен человек. */
export function AwaitingCard({ documents }: { documents: Document[] }) {
  const waiting = awaitingHuman(documents);
  return (
    <section className="card awaiting-card" data-has={waiting.length ? "true" : undefined} aria-labelledby="awaiting-card-title">
      <div className="card__head">
        <h2 id="awaiting-card-title" className="card__title">
          {t("dash.awaiting_title")}
          {waiting.length ? <span className="count-badge num">{waiting.length}</span> : null}
        </h2>
        <Link className="card__more" to="/documents">
          {t("dash.awaiting_more")}
        </Link>
      </div>
      {waiting.length === 0 ? (
        <p className="empty">{t("home.documents_empty")}</p>
      ) : (
        <ul className="awaiting-card__rows">
          {waiting.slice(0, 4).map((doc) => (
            <li key={doc.id}>
              <Link className="awaiting-row" data-by={doc.created_via === "web" ? "human" : "agent"} to={`/documents/${encodeURIComponent(doc.id)}`} aria-label={t("lists.doc_open", { doc_number: doc.number })}>
                <span className="awaiting-row__who">
                  <BankText className="awaiting-row__name" value={doc.payee?.name ?? doc.title} />
                  <span className="awaiting-row__meta" title={docTitle(doc)}>
                    <span className="visually-hidden">{docTitle(doc)}</span>
                    <span className="num" aria-hidden="true">
                      {t("lists.doc_short", { doc_number: doc.number, date: formatDate(doc.created_at) })}
                    </span>
                  </span>
                </span>
                <span className="awaiting-row__sum">{doc.amount ? <Money amount={doc.total_debit ?? doc.amount} currency={doc.currency ?? undefined} /> : null}</span>
                <Icon name="chevron-right" size={16} className="awaiting-row__go" />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Ближайшие обязательные платежи: суммы и сроки — из календаря банка, помощник их не вычисляет. */
interface UpcomingRow {
  id: string;
  title: string;
  due: string;
  amount: string;
  currency: string;
  overdue: boolean;
  loan: boolean;
}

/** Обязательные платежи из календаря банка и ближайший платёж по кредиту — одной лентой по датам. */
export function upcomingRows(obligations: Obligation[], loans: Loan[]): UpcomingRow[] {
  const rows: UpcomingRow[] = obligations
    .filter((o) => o.status !== "paid")
    .map((o) => ({ id: o.id, title: o.title, due: o.due_date, amount: o.amount, currency: o.currency ?? "BYN", overdue: o.status === "overdue", loan: false }));
  for (const loan of loans) {
    const next = loan.status === "active" ? loan.next_payment : null;
    if (next) rows.push({ id: loan.id, title: t("dash.upcoming_loan"), due: next.due, amount: next.payment, currency: "BYN", overdue: Boolean(loan.overdue), loan: true });
  }
  return rows.sort((a, b) => a.due.localeCompare(b.due));
}

export function UpcomingCard({ obligations, loans = [] }: { obligations: Obligation[]; loans?: Loan[] }) {
  const upcoming = upcomingRows(obligations, loans);
  return (
    <section className="card upcoming-card" aria-labelledby="upcoming-card-title">
      <h2 id="upcoming-card-title" className="card__title">
        {t("dash.upcoming_title")}
      </h2>
      {upcoming.length === 0 ? (
        <p className="empty">{t("dash.upcoming_empty")}</p>
      ) : (
        <ul className="upcoming-card__rows">
          {upcoming.slice(0, 4).map((o) => (
            <li key={o.id} className="upcoming-row" data-overdue={o.overdue ? "true" : undefined}>
              <span className="icon-tile" data-cat={o.loan ? "credit" : "taxes"}>
                <Icon name={o.loan ? "credit" : "calendar"} size={18} />
              </span>
              <span className="upcoming-row__who">
                {o.loan ? (
                  <Link className="upcoming-row__name" to="/loans">
                    {o.title}
                  </Link>
                ) : (
                  <BankText className="upcoming-row__name" value={o.title} />
                )}
                <span className="upcoming-row__meta num">{t("dash.upcoming_due", { date: formatDate(o.due) })}</span>
              </span>
              <Money amount={o.amount} currency={o.currency} className="upcoming-row__sum" />
            </li>
          ))}
        </ul>
      )}
      <p className="card__foot">{t("dash.upcoming_source")}</p>
    </section>
  );
}

interface Insight {
  id: string;
  icon: IconName;
  tone: "signal" | "warn" | "brand";
  title: string;
  text: string;
  ask: string;
}

/** Находки помощника: составлены кодом из данных банка, без модели. Нажатие отправляет вопрос помощнику. */
/** Что заметил помощник. `drafts: false` — черновики на подпись уже видны рядом (плитка «Ждут подписи»):
 * повторять их здесь — лишнее (круг сравнения 1, «убери лишнее»). */
export function buildInsights(
  documents: Document[],
  invoices: Invoice[],
  obligations: Obligation[],
  { drafts = true }: { drafts?: boolean } = {},
): Insight[] {
  const out: Insight[] = [];
  const rejected = documents.find((d) => d.status === "REJECTED");
  if (rejected) {
    out.push({
      id: `rej-${rejected.id}`,
      icon: "alert",
      tone: "warn",
      title: t("dash.insight.rejected_title", { ...docValues(rejected), doc_number: rejected.number }),
      text: t("dash.insight.rejected_text"),
      ask: t("dash.insight.rejected_ask", { ...docValues(rejected), doc_number: rejected.number }),
    });
  }
  if (invoices.length) {
    out.push({
      id: "invoices",
      icon: "documents",
      tone: "brand",
      title: t("dash.insight.invoices_title", { count: String(invoices.length) }),
      text: t("dash.insight.invoices_text"),
      ask: t("dash.insight.invoices_ask"),
    });
  }
  const next = obligations.filter((o) => o.status !== "paid").sort((a, b) => a.due_date.localeCompare(b.due_date))[0];
  if (next) {
    out.push({
      id: `obl-${next.id}`,
      icon: "calendar",
      tone: "brand",
      title: t("dash.insight.obligation_title", { title: next.title }),
      text: t("dash.insight.obligation_text", { amount: formatMoney(next.amount, next.currency ?? "BYN"), date: formatDate(next.due_date) }),
      ask: t("dash.insight.obligation_ask"),
    });
  }
  const waiting = awaitingHuman(documents).length;
  if (drafts && waiting && out.length < 3) {
    out.push({
      id: "drafts",
      icon: "pen",
      tone: "signal",
      title: t("dash.insight.drafts_title", { count: String(waiting) }),
      text: t("dash.insight.drafts_text"),
      ask: t("dash.insight.drafts_ask"),
    });
  }
  return out.slice(0, 3);
}

export function Insights({ items, onAsk, disabled }: { items: Insight[]; onAsk: (text: string) => void; disabled?: boolean }) {
  if (!items.length) return null;
  return (
    <section className="insights" aria-labelledby="insights-title">
      <h2 id="insights-title" className="section-title">
        {t("dash.insights_title")}
      </h2>
      <ul className="insights__list">
        {items.map((it) => (
          <li key={it.id}>
            <button type="button" className="insight" data-tone={it.tone} disabled={disabled} onClick={() => onAsk(it.ask)}>
              <span className="icon-tile" data-tone={it.tone}>
                <Icon name={it.icon} size={18} />
              </span>
              <span className="insight__body">
                <BankText className="insight__title" value={it.title} />
                <BankText className="insight__text" value={it.text} />
              </span>
              <span className="insight__ask">
                {t("dash.ask_action")}
                <Icon name="chevron-right" size={14} />
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function RecentCard({ transactions }: { transactions: Transaction[] }) {
  return (
    <section className="card recent-card" aria-labelledby="recent-card-title">
      <div className="card__head">
        <h2 id="recent-card-title" className="card__title">
          {t("dash.recent_title")}
        </h2>
        <Link className="card__more" to="/statement">
          {t("home.statement_link")}
        </Link>
      </div>
      <TxList items={transactions} limit={6} compact />
    </section>
  );
}

/**
 * Календарь платежей и неоплаченные счета на неделю: читаются у банка отдельно от обзора. Сбой не ломает главный
 * экран, но и не выдаёт себя за «платежей нет»: `failed` — банк не ответил (запись человека 16:20, п. 14).
 */
export function useHomeExtras(refreshKey: number): { obligations: Obligation[]; invoices: Invoice[]; loans: Loan[]; failed: boolean } {
  const { api, session } = useSession();
  const [data, setData] = useState<{ obligations: Obligation[]; invoices: Invoice[]; loans: Loan[]; failed: boolean }>({
    obligations: [],
    invoices: [],
    loans: [],
    failed: false,
  });
  const token = session?.access_token;
  useEffect(() => {
    if (!token) return;
    let alive = true;
    const weekAhead = isoDay.format(new Date(Date.now() + 7 * 86_400_000));
    let failed = false;
    const soft = <T,>(p: Promise<T[]>) =>
      p.catch(() => {
        failed = true;
        return [] as T[];
      });
    Promise.all([soft(api.bank.listObligations(token)), soft(api.bank.listUnpaidInvoices(token, weekAhead)), soft(api.money.loans(token))]).then(
      ([obligations, invoices, loans]) => {
        if (alive) setData({ obligations, invoices, loans, failed });
      },
    );
    return () => {
      alive = false;
    };
  }, [api, token, refreshKey]);
  return data;
}

