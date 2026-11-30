import { Link, useSearchParams } from "react-router";
import { BankText } from "../components/BankText";
import { signable } from "../components/BankRail";
import { Money } from "../components/Money";
import { formatDate } from "../format/date";
import { useShell } from "../shell/ShellContext";
import { SignatureCard } from "../sign/SignatureCard";
import { t } from "../texts";
import { Art } from "./Art";
import { Duo, duoOf } from "./Duo";
import { kindIcon, payeeShort } from "./PaymentsScreen";

/**
 * «Подпись» — вкладка на телефоне и пункт колонки на компьютере (docs/17, «Продукт», п. 5): всё, что ждёт человека.
 * Список документов; выбранный — карточкой подписи с теми же полями, код вводится только в ней.
 */
export function SignQueue() {
  const { overview, bankChanged, ask } = useShell();
  const [params, setParams] = useSearchParams();
  const { all: docs, count } = overview.status === "ready" ? signable(overview.data.documents) : { all: [], count: 0 };
  const chosen = params.get("doc") ?? docs[0]?.id ?? null;
  const current = docs.find((d) => d.id === chosen) ?? null;

  return (
    <div className="page4">
      <header className="page4__head">
        <h1 className="page4__title">{t("v4.tabs.sign_long")}</h1>
        {count ? <span className="count-badge num">{count}</span> : null}
      </header>
      {overview.status === "ready" && docs.length === 0 ? (
        <section className="tile4 empty4">
          <Art name="shield" size={104} />
          <p className="empty4__title">{t("v4.sign_none")}</p>
          <p className="empty4__sub">{t("v4.sign_none_sub")}</p>
          <Link className="button button--secondary" to="/">
            {t("v4.ask_assistant")}
          </Link>
        </section>
      ) : null}
      {docs.length > 1 ? (
        <ul className="rows4 tile4" aria-label={t("v4.tabs.sign_long")}>
          {docs.map((d, i) => (
            <li key={d.id}>
              {d.fraud_hold && !docs[i - 1]?.fraud_hold ? <p className="rows__sub">{t("v6.held")}</p> : null}
              <button type="button" className="row4" aria-current={d.id === current?.id ? "true" : undefined} onClick={() => setParams({ doc: d.id })}>
                <span className="row4__icon" data-hold={d.fraud_hold ? "true" : undefined}>
                  <Duo name={duoOf(d.fraud_hold ? "alert" : kindIcon(d))} size={22} />
                </span>
                <span className="row4__text">
                  <span className="row4__title">{d.payee?.name ? <BankText value={payeeShort(d.payee.name)} /> : d.title || t("v4.document")}</span>
                  <span className="row4__sub num">
                    {`${formatDate(d.created_at)} · № ${d.number}`}
                  </span>
                </span>
                {d.amount ? (
                  <span className="row4__amount">
                    <Money amount={d.total_debit ?? d.amount} currency={d.currency ?? undefined} />
                  </span>
                ) : null}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {current ? (
        <div className="page4__card">
          <SignatureCard key={current.id} documentId={current.id} documentNumber={current.number} onBankChanged={bankChanged} onAsk={ask} dense />
        </div>
      ) : null}
    </div>
  );
}
