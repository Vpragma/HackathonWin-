import { Link } from "react-router";
import type { Document } from "../contracts/bank";
import { formatDate } from "../format/date";
import { MiniPath } from "../sign/DocumentPath";
import { t } from "../texts";
import { BankText } from "./BankText";
import { docTitle } from "./docTitle";
import { Money } from "./Money";
import { StatusBadge } from "./StatusBadge";

/** Кто подготовил документ: помощник (в любом канале) или человек в интерфейсе банка. */
export function preparedBy(doc: Pick<Document, "created_via">): "agent" | "human" {
  return doc.created_via === "web" ? "human" : "agent";
}

/** Документы строками табло: номер, получатель, сумма, мини-путь из пяти точек и слово статуса. */
export function DocumentsList({ items }: { items: Document[] }) {
  return (
    <section className="panel documents" aria-labelledby="documents-title">
      <h2 id="documents-title" className="panel__title">
        {t("home.documents_title")}
      </h2>
      {items.length === 0 ? (
        <p className="empty">{t("home.documents_empty")}</p>
      ) : (
        <ul className="rows">
          {items.map((doc) => (
            <li key={doc.id} data-by={preparedBy(doc)}>
              {/* Вся строка — ссылка на документ; статус задаёт тон пунктира слева у ждущего подписи. */}
              <Link className="doc-row" data-status={doc.status} to={`/documents/${encodeURIComponent(doc.id)}`}>
                <span className="doc-row__title">{docTitle(doc)}</span>
                <BankText className="doc-row__payee" value={doc.payee?.name ?? doc.title} />
                <span className="doc-row__amount">{doc.amount ? <Money amount={doc.amount} currency={doc.currency ?? undefined} /> : null}</span>
                <span className="doc-row__status">
                  <MiniPath status={doc.status} />
                  <StatusBadge status={doc.status} />
                </span>
                <time className="doc-row__date num" dateTime={doc.created_at}>
                  {formatDate(doc.created_at)}
                </time>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
