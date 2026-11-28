import type { Document } from "../contracts/bank";
import { formatDate } from "../format/date";
import { t } from "../texts";
import { docTitle } from "./docTitle";
import { Money } from "./Money";
import { StatusBadge } from "./StatusBadge";

const BY: Record<string, "agent" | "human"> = { agent: "agent", mcp: "agent", telegram: "agent", web: "human" };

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
            <li key={doc.id} className="doc-list__item" data-status-row={doc.status} data-by={BY[doc.created_via ?? "web"]}>
              <div className="doc-list__head">
                <span className="doc-list__title">{docTitle(doc)}</span>
                <StatusBadge status={doc.status} />
              </div>
              <div className="doc-list__body">
                <span className="doc-list__payee">{doc.payee?.name ?? doc.title}</span>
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
