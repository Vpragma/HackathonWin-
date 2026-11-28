import { Link } from "react-router";
import type { Document } from "../contracts/bank";
import { formatDate } from "../format/date";
import { MiniPath } from "../sign/DocumentPath";
import { t } from "../texts";
import { BankText } from "./BankText";
import { docTitle } from "./docTitle";
import { Icon } from "./Icon";
import { Money } from "./Money";
import { StatusBadge } from "./StatusBadge";

/** Кто подготовил документ: помощник (в любом канале) или человек в интерфейсе банка. */
export function preparedBy(doc: Pick<Document, "created_via">): "agent" | "human" {
  return doc.created_via === "web" ? "human" : "agent";
}

const WAITING = new Set(["DRAFT", "AWAITING_SIGNATURE"]);

/**
 * Документы строками (docs/11, раздел 4, п. 7): получатель, вид и номер, кто подготовил, путь из пяти точек
 * и слово статуса, сумма. Ждущие подписи — первыми; у подготовленных помощником — пунктирная кромка.
 */
export function DocumentsList({ items }: { items: Document[] }) {
  const sorted = [...items].sort((a, b) => Number(WAITING.has(b.status)) - Number(WAITING.has(a.status)));
  return (
    <section className="card documents" aria-labelledby="documents-title">
      <h2 id="documents-title" className="card__title">
        {t("home.documents_title")}
      </h2>
      {sorted.length === 0 ? (
        <p className="empty">{t("lists.documents_empty")}</p>
      ) : (
        <ul className="doc-rows">
          {sorted.map((doc) => (
            <li key={doc.id} data-by={preparedBy(doc)}>
              {/* Вся строка — ссылка на документ. */}
              <Link className="doc-row" data-status={doc.status} to={`/documents/${encodeURIComponent(doc.id)}`}>
                <span className="icon-tile" data-doc={WAITING.has(doc.status) ? "waiting" : "done"}>
                  <Icon name={WAITING.has(doc.status) ? "pen" : "documents"} size={18} />
                </span>
                <span className="doc-row__who">
                  <BankText className="doc-row__payee" value={doc.payee?.name ?? doc.title} />
                  <span className="doc-row__meta">
                    <span className="doc-row__title">{docTitle(doc)}</span>
                    {" · "}
                    <time className="num" dateTime={doc.created_at}>
                      {formatDate(doc.created_at)}
                    </time>
                    {" · "}
                    {preparedBy(doc) === "agent" ? t("lists.by_agent") : t("lists.by_human")}
                  </span>
                </span>
                <span className="doc-row__status">
                  <MiniPath status={doc.status} />
                  <StatusBadge status={doc.status} />
                </span>
                <span className="doc-row__amount">{doc.amount ? <Money amount={doc.amount} currency={doc.currency ?? undefined} /> : null}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
