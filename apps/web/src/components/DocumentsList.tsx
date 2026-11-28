import { Link } from "react-router";
import type { Document } from "../contracts/bank";
import { formatDate } from "../format/date";
import { t } from "../texts";
import { BankText } from "./BankText";
import { docTitle } from "./docTitle";
import { Money } from "./Money";
import { StatusBadge } from "./StatusBadge";

/** Кто подготовил документ: помощник (в любом канале) или человек в интерфейсе банка. */
export function preparedBy(doc: Pick<Document, "created_via">): "agent" | "human" {
  return doc.created_via === "web" ? "human" : "agent";
}

export function DocumentsList({ items }: { items: Document[] }) {
  return (
    <section className="panel documents" aria-labelledby="documents-title">
      <h2 id="documents-title" className="panel__title">
        {t("home.documents_title")}
      </h2>
      {items.length === 0 ? (
        <p className="empty">{t("home.documents_empty")}</p>
      ) : (
        <ul className="doc-list">
          {items.map((doc) => (
            <li key={doc.id} className="doc-list__item" data-doc-status={doc.status} data-by={preparedBy(doc)}>
              <div className="doc-list__head">
                <Link className="doc-list__title" to={`/documents/${encodeURIComponent(doc.id)}`}>
                  {docTitle(doc)}
                </Link>
                <StatusBadge status={doc.status} />
              </div>
              <div className="doc-list__body">
                <BankText className="doc-list__payee" value={doc.payee?.name ?? doc.title} />
                {doc.amount ? <Money amount={doc.amount} currency={doc.currency ?? undefined} /> : null}
              </div>
              <time className="doc-list__date num" dateTime={doc.created_at}>
                {formatDate(doc.created_at)}
              </time>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
