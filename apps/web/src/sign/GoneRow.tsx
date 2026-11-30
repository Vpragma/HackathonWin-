import { Link } from "react-router";
import type { ChatTurn } from "../chat/useChat";
import type { Document } from "../contracts/bank";
import { Icon } from "../components/Icon";
import { t } from "../texts";
import { replacedBy } from "./replacedBy";
import { docValues } from "./words";

/**
 * Отменённый документ в разговоре — одной строкой: чем заменён («Заменён платежом № 168») или что отменён. Кнопки
 * подписи на нём нет; документ целиком — по ссылке.
 */
export function GoneRow({ doc, title, titleId, turns, onAsk }: { doc: Document; title: string; titleId: string; turns: readonly ChatTurn[]; onAsk?: (text: string) => void }) {
  const words = docValues(doc);
  const next = replacedBy(turns, doc);
  return (
    <section className="sign-card sign-card--gone leaf" aria-labelledby={titleId} data-doc-status={doc.status} data-in-chat="true">
      <Icon name="close" size={18} className="sign-card__gone-icon" />
      <p className="sign-card__gone-what">{next ? t("sign.outcome.replaced_by", { ...words, doc_number: next }) : t("sign.outcome.CANCELLED")}</p>
      <p className="sign-card__gone-doc" id={titleId}>
        <Link to={`/documents/${encodeURIComponent(doc.id)}`}>{title}</Link>
      </p>
      {!next && onAsk ? (
        <button type="button" className="button button--text sign-card__gone-again" onClick={() => onAsk(t("sign.card.prepare_again_message", { ...words, doc_number: doc.number }))}>
          {t("sign.card.prepare_again")}
        </button>
      ) : null}
    </section>
  );
}
