import type { ReactNode } from "react";
import type { Transaction } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { Icon, type IconName } from "../components/Icon";
import { Money } from "../components/Money";
import { categoryIcon, categoryKey, categoryLabel, categoryReason } from "../format/category";
import { formatDate } from "../format/date";
import { hasText, t, tList } from "../texts";
import type { Load } from "./useLoad";

/** «2026-10» → «Октябрь 2026»; коротко — «окт». */
export function monthLabel(month: string, short = false): string {
  const [year, m] = month.split("-");
  const index = Number(m) - 1;
  if (short) return tList("money.months_short")[index] ?? month;
  const name = tList("money.months")[index] ?? month;
  return `${name[0].toUpperCase()}${name.slice(1)} ${year}`;
}

/** «2026-autumn» → «Осень 2026». */
export function seasonLabel(key: string): string {
  const [year, season] = key.split("-");
  const path = `money.seasons.${season}`;
  return hasText(path) ? `${t(path)} ${year}` : key;
}

/** Состояния чтения: скелет, ошибка с «Повторить», готовые данные. */
export function Loaded<T>({ state, reload, children }: { state: Load<T>; reload: () => void; children: (data: T) => ReactNode }) {
  if (state.status === "loading") {
    return (
      <div className="skeleton-card" role="status" aria-label={t("home.loading")}>
        <span className="skeleton skeleton--line" />
        <span className="skeleton skeleton--line" />
        <span className="skeleton skeleton--line skeleton--short" />
      </div>
    );
  }
  if (state.status === "error") {
    return (
      <div className="notice notice--danger" role="alert">
        <p>{t("money.load_error")}</p>
        <button type="button" className="button button--secondary button--sm" onClick={reload}>
          {t("actions.retry")}
        </button>
      </div>
    );
  }
  return <>{children(state.data)}</>;
}

export interface Choice<T extends string | number> {
  value: T;
  label: string;
  /** Вместо слова — значок (образец «кольцо · столбцы»); слово остаётся для чтения с экрана и подсказкой. */
  icon?: IconName;
}

/** Переключатель из нескольких вариантов: период, вид «графиком / таблицей». */
export function Segmented<T extends string | number>({ value, options, onChange, label }: { value: T; options: Choice<T>[]; onChange: (v: T) => void; label: string }) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={String(o.value)} type="button" className="segmented__item" data-icon={o.icon ? "true" : undefined} title={o.icon ? o.label : undefined} aria-pressed={o.value === value} onClick={() => onChange(o.value)}>
          {o.icon ? (
            <>
              <Icon name={o.icon} size={20} />
              <span className="visually-hidden">{o.label}</span>
            </>
          ) : (
            o.label
          )}
        </button>
      ))}
    </div>
  );
}

/** Карточка раздела с заголовком, подзаголовком и местом для переключателя справа. */
export function Panel({ title, sub, aside, children, id, wide }: { title: string; sub?: string; aside?: ReactNode; children: ReactNode; id: string; wide?: boolean }) {
  return (
    <section className="card panel p7-scope" aria-labelledby={id} data-wide={wide ? "true" : undefined}>
      <header className="panel__head">
        <div>
          <h2 id={id} className="card__title">
            {title}
          </h2>
          {sub ? <p className="panel__sub">{sub}</p> : null}
        </div>
        {aside}
      </header>
      {children}
    </section>
  );
}

/** Операции, из которых сложен столбец: продавец, категория и почему она такая, сумма. */
export function Operations({ title, items, onClose }: { title: string; items: Transaction[]; onClose: () => void }) {
  return (
    <div className="ops p7-scope" role="region" aria-label={title}>
      <div className="ops__head">
        <h3 className="ops__title">{title}</h3>
        <span className="ops__count num">{t("money.operations_count", { count: String(items.length) })}</span>
        <button type="button" className="button button--quiet button--sm" onClick={onClose}>
          {t("money.close")}
        </button>
      </div>
      {items.length === 0 ? (
        <p className="empty">{t("money.operations_empty")}</p>
      ) : (
        <ul className="ops__rows">
          {items.map((tr) => {
            const key = categoryKey(tr.spending ?? tr.category, tr.direction);
            const reason = categoryReason(tr.spending_reason);
            return (
              <li key={tr.id} className="ops__row">
                <span className="icon-tile" data-cat={key}>
                  <Icon name={categoryIcon(key)} size={18} />
                </span>
                <span className="ops__who">
                  <BankText className="ops__name" value={tr.counterparty_name || tr.purpose} />
                  <span className="ops__meta">
                    <time dateTime={tr.booked_at.slice(0, 10)}>{formatDate(tr.booked_at)}</time>
                    {" · "}
                    {categoryLabel(key)}
                    {reason ? <span className="ops__reason"> · {reason}</span> : null}
                  </span>
                </span>
                <Money amount={tr.amount} currency={tr.currency} direction={tr.direction === "credit" ? "in" : "out"} className="ops__amount" />
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
