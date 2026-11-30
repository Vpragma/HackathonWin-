import type { ReactNode } from "react";
import { Link } from "react-router";
import type { Document, Transaction } from "../contracts/bank";
import { formatDate } from "../format/date";
import { shortIban } from "../format/iban";
import { t } from "../texts";
import type { AccountWithBalance } from "./AccountsPanel";
import { BankText } from "./BankText";
import { Money } from "./Money";
import { StatusBadge } from "./StatusBadge";

/** Ждут человека: черновик и «ждёт подписи». Исполненные и отклонённые — в «Документах». */
export function awaitingHuman(docs: Document[]): Document[] {
  return docs.filter((d) => d.status === "DRAFT" || d.status === "AWAITING_SIGNATURE");
}

/** Сначала то, что можно подписать; платежи на паузе антимошенника — последними. В счётчик они не входят. */
export function signable(docs: Document[]): { all: Document[]; count: number } {
  const waiting = awaitingHuman(docs);
  const ready = waiting.filter((d) => !d.fraud_hold);
  return { all: [...ready, ...waiting.filter((d) => d.fraud_hold)], count: ready.length };
}

/** «27.11» — дата строки без года: в колонке банка места мало, год виден в выписке. */
function dayMonth(iso: string): string {
  return formatDate(iso).slice(0, 5);
}

interface BankRailProps {
  accounts: AccountWithBalance[];
  documents: Document[];
  transactions: Transaction[];
  /** Окно «телефон» — последняя строка колонки, прижата к низу (6.28). */
  footer?: ReactNode;
}

/**
 * Колонка банка слева (work/DESIGN.md, 6.28): справка, не главное. Счета, документы на подписи,
 * последние операции; «Телефон, демо» — внизу колонки, ничего не перекрывает.
 */
export function BankRail({ accounts, documents, transactions, footer }: BankRailProps) {
  const waiting = awaitingHuman(documents);
  return (
    <div className="rail">
      <div className="rail__scroll">
        <section className="rail__section" aria-labelledby="rail-accounts">
          <h2 id="rail-accounts" className="rail__title">
            {t("home.accounts_title")}
          </h2>
          <ul className="rail__rows">
            {accounts.map(({ account, balance }) => (
              <li key={account.id} className="rail-account" data-default={account.is_default ? "true" : undefined}>
                <div className="rail-account__who">
                  <BankText className="rail-account__name" value={account.title} />
                  <span className="rail-account__iban iban">{shortIban(account.iban)}</span>
                </div>
                {balance ? (
                  <div className="rail-account__sum">
                    <Money amount={balance.balance} currency={balance.currency} className="rail-account__balance" />
                    {balance.available !== balance.balance ? (
                      <span className="rail-account__available">
                        {t("home.available")} <Money amount={balance.available} currency={balance.currency} />
                      </span>
                    ) : null}
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        </section>

        <section className="rail__section" aria-labelledby="rail-waiting">
          <div className="rail__head">
            <h2 id="rail-waiting" className="rail__title">
              {t("home.documents_awaiting")}
            </h2>
            <Link className="rail__more" to="/documents">
              {t("home.all_documents", { count: String(documents.length) })}
            </Link>
          </div>
          {waiting.length === 0 ? (
            <p className="empty">{t("home.documents_empty")}</p>
          ) : (
            <ul className="rail__rows">
              {waiting.slice(0, 5).map((doc) => (
                <li key={doc.id}>
                  <Link className="rail-doc" data-status={doc.status} to={`/documents/${encodeURIComponent(doc.id)}`}>
                    <span className="rail-doc__title">
                      № {doc.number} <BankText value={doc.payee?.name ?? doc.title} />
                    </span>
                    <span className="rail-doc__amount">{doc.amount ? <Money amount={doc.total_debit ?? doc.amount} currency={doc.currency ?? undefined} /> : null}</span>
                    <StatusBadge status={doc.status} />
                    <time className="rail-doc__date num" dateTime={doc.created_at}>
                      {formatDate(doc.created_at)}
                    </time>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="rail__section" aria-labelledby="rail-recent">
          <div className="rail__head">
            <h2 id="rail-recent" className="rail__title">
              {t("home.recent_title")}
            </h2>
            <Link className="rail__more" to="/statement">
              {t("home.statement_link")}
            </Link>
          </div>
          {transactions.length === 0 ? (
            <p className="empty">{t("home.transactions_empty")}</p>
          ) : (
            <ul className="rail__rows">
              {transactions.slice(0, 5).map((tr) => (
                <li key={tr.id} className="rail-tx">
                  <time className="rail-tx__date num" dateTime={tr.booked_at}>
                    {dayMonth(tr.booked_at)}
                  </time>
                  <BankText className="rail-tx__name" value={tr.counterparty_name || tr.purpose} />
                  <Money amount={tr.amount} direction={tr.direction === "credit" ? "in" : "out"} className="rail-tx__amount" />
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
      {footer}
    </div>
  );
}
