import type { Transaction } from "../contracts/bank";
import { formatDate } from "../format/date";
import { t } from "../texts";
import { Money } from "./Money";

export function TransactionsList({ items }: { items: Transaction[] }) {
  return (
    <section className="panel transactions" aria-labelledby="transactions-title">
      <h2 id="transactions-title" className="panel__title">
        {t("home.transactions_title")}
      </h2>
      {items.length === 0 ? (
        <p className="empty">{t("home.transactions_empty")}</p>
      ) : (
        <ul className="ledger">
          {items.map((tr) => (
            <li key={tr.id} className="ledger__row">
              <time className="ledger__date num" dateTime={tr.booked_at}>
                {formatDate(tr.booked_at)}
              </time>
              <div className="ledger__who">
                <div className="ledger__name">{tr.counterparty_name}</div>
                {tr.purpose ? <div className="ledger__purpose">{tr.purpose}</div> : null}
              </div>
              <Money
                amount={tr.amount}
                currency={tr.currency}
                direction={tr.direction === "credit" ? "in" : "out"}
                className="ledger__amount"
              />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
