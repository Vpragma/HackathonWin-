import { useId, type ReactNode } from "react";
import { Link } from "react-router";
import { overdraftLimit, type Overdraft } from "../bankCaps";
import type { AccountWithBalance } from "../components/AccountsPanel";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { dayLabel } from "../components/TxList";
import type { Transaction } from "../contracts/bank";
import { formatIban } from "../format/iban";
import { formatMoney } from "../format/money";
import { HeroMoney } from "../home/Widgets";
import { t } from "../texts";
import { BackToBank } from "../v4/BackToBank";
import { BramaMark } from "./BramaMark";
import { byDays, percent } from "./days";

/** Страница раздела: имя раздела и место справа от него — одна ширина на все страницы банка. */
export function Page({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <div className="page4 bb">
      <header className="page4__head bb-head">
        <BackToBank />
        <h1 className="page4__title">{title}</h1>
        {aside}
      </header>
      {children}
    </div>
  );
}

/** Плитка с заголовком; `to` — «всё» по ссылке. */
export function Block({ title, to, more, children, aside, className = "" }: { title: string; to?: string; more?: string; children: ReactNode; aside?: ReactNode; className?: string }) {
  const id = useId();
  return (
    <section className={`bb-block ${className}`.trim()} aria-labelledby={id}>
      <header className="bb-block__head">
        <h2 className="bb-block__title" id={id}>
          {title}
        </h2>
        {to && more ? (
          <Link className="bb-block__more" to={to}>
            {more}
            <Icon name="chevron-right" size={16} />
          </Link>
        ) : null}
        {aside}
      </header>
      {children}
    </section>
  );
}

/** Полоса овердрафта: сколько занято из лимита. Суммы — из банка, полоса только рисует долю; не сказал — не рисует. */
export function OverdraftBar({ used, limit, currency }: { used: string | null; limit: string; currency: string }) {
  const text = used === null ? t("bankb.overdraft.limit_only", { limit: formatMoney(limit, currency) }) : t("bankb.overdraft.used_of", { used: formatMoney(used), limit: formatMoney(limit, currency) });
  return (
    <div className="bb-bar">
      <svg className="bb-bar__track" viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true" focusable="false">
        <rect className="bb-bar__rail" x="0" y="0" width="100" height="8" />
        <rect className="bb-bar__fill" x="0" y="0" width={used === null ? 0 : percent(used, limit)} height="8" />
      </svg>
      <p className="bb-bar__text num">{text}</p>
    </div>
  );
}

/**
 * Карточка счёта второго банка (договор, раздел 3): «Остаток», полоса овердрафта и крупно «Доступно». Медная — это
 * единственное место, кроме знака, где у банка свой цвет.
 */
export function AccountCard({ item, overdraft }: { item: AccountWithBalance; overdraft: Overdraft | null }) {
  const { account, balance } = item;
  const limit = overdraft?.limit ?? overdraftLimit(balance);
  return (
    <section className="bb-account" aria-label={account.title}>
      <span className="bb-account__gate" aria-hidden="true" />
      <header className="bb-account__head">
        <BramaMark size={40} />
        <div className="bb-account__who">
          <p className="bb-account__title">
            <BankText value={account.title} />
          </p>
          <p className="bb-account__iban iban">{formatIban(account.iban)}</p>
        </div>
      </header>
      {balance ? (
        <div className="bb-account__sums">
          <dl className="bb-account__main">
            <dt>{t("bankb.account.available")}</dt>
            <dd aria-label={formatMoney(balance.available, balance.currency)}>
              <HeroMoney amount={balance.available} currency={balance.currency} />
            </dd>
          </dl>
          <dl className="bb-account__rest">
            <dt>{t("bankb.account.rest")}</dt>
            <dd className="num">{formatMoney(balance.balance, balance.currency)}</dd>
          </dl>
        </div>
      ) : null}
      {limit ? <OverdraftBar used={overdraft?.used ?? null} limit={limit} currency={balance?.currency ?? "BYN"} /> : null}
    </section>
  );
}

const weekday = new Intl.DateTimeFormat("ru-RU", { timeZone: "UTC", weekday: "long" });

/** «2026-11-24» → «вторник»; дата без времени не сдвигается часовым поясом. */
export function weekdayOf(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  return y && m && d ? weekday.format(new Date(Date.UTC(y, m - 1, d, 12))) : "";
}

/**
 * Движение по счёту: день слева с итогом, справа его операции строками. Раскладка этого банка: без значков и
 * категорий, назначение — полностью, итог дня посчитан из показанных строк.
 */
export function DayList({ items, limit }: { items: Transaction[]; limit?: number }) {
  const days = byDays(items);
  const shown = limit ? days.slice(0, limit) : days;
  if (shown.length === 0) return <p className="bb-empty">{t("bankb.movements.empty")}</p>;
  return (
    <ol className="bb-days">
      {shown.map((d) => (
        <li key={d.day} className="bb-day">
          <div className="bb-day__when">
            <time className="bb-day__date" dateTime={d.day}>
              {dayLabel(d.day)}
            </time>
            <span className="bb-day__week">{weekdayOf(d.day)}</span>
            {d.total !== null ? (
              <span className="bb-day__total num" data-dir={d.total.startsWith("-") ? "out" : "in"}>
                <span className="visually-hidden">{t("bankb.movements.day_total")} </span>
                {formatMoney(d.total, d.currency, { showPlus: true })}
              </span>
            ) : null}
          </div>
          <ul className="bb-day__rows">
            {d.items.map((tr) => (
              <li key={tr.id} className="bb-move">
                <span className="bb-move__who">
                  <BankText className="bb-move__name" value={tr.counterparty_name || tr.purpose || ""} />
                  {tr.purpose && tr.purpose !== tr.counterparty_name ? <BankText className="bb-move__purpose" value={tr.purpose} /> : null}
                </span>
                <span className="bb-move__sum num" data-dir={tr.direction === "credit" ? "in" : "out"}>
                  {formatMoney(tr.direction === "debit" ? `-${tr.amount}` : tr.amount, undefined, { showPlus: tr.direction === "credit" })}
                </span>
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ol>
  );
}

/** Строки «что — сколько» одной колонкой. */
export function Facts({ rows }: { rows: [label: string, value: string][] }) {
  return (
    <dl className="bb-facts">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd className="num">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Заглушка на время чтения. */
export function Waiting() {
  return (
    <div className="skeleton-card" role="status" aria-label={t("home.loading")}>
      <span className="skeleton skeleton--line" />
      <span className="skeleton skeleton--line" />
      <span className="skeleton skeleton--line skeleton--short" />
    </div>
  );
}

export function LoadError({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="notice notice--danger" role="alert">
      <p>{t("home.load_error")}</p>
      <button type="button" className="button button--secondary" onClick={onRetry}>
        {t("actions.retry")}
      </button>
    </div>
  );
}
