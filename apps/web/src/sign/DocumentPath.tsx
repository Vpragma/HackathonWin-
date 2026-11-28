import type { Document, DocStatus } from "../contracts/bank";
import { formatDate, formatTime } from "../format/date";
import { hasAgentText, t, tAgent } from "../texts";
import { BankText } from "../components/BankText";

type PathState = "done" | "current" | "pending" | "executed" | "rejected" | "stopped";

interface PathStop {
  status: DocStatus;
  state: PathState;
  at?: string;
  note?: string;
}

const FINAL: DocStatus[] = ["EXECUTED", "REJECTED", "CANCELLED", "EXPIRED"];

export function isFinal(status: DocStatus): boolean {
  return FINAL.includes(status);
}

function when(doc: Document, status: DocStatus): string | undefined {
  return [...(doc.status_history ?? [])].reverse().find((h) => h.status === status)?.at;
}

/** Остановки пути: создан → подписан → принят банком → исполнен (или отклонён, отменён, истёк). */
export function pathStops(doc: Document): PathStop[] {
  const s = doc.status;
  const created: PathStop = { status: "DRAFT", state: "done", at: when(doc, "DRAFT") ?? doc.created_at };
  if (s === "CANCELLED" || s === "EXPIRED") return [created, { status: s, state: "stopped", at: when(doc, s) }];
  const order: DocStatus[] = ["SIGNED", "ACCEPTED", "EXECUTED"];
  const reached = s === "REJECTED" ? (when(doc, "ACCEPTED") ? 2 : 1) : order.indexOf(s) + 1;
  const stops: PathStop[] = [created];
  order.forEach((st, i) => {
    if (s === "REJECTED" && i >= reached) return;
    const passed = i < reached;
    stops.push({ status: st, state: passed ? (st === "EXECUTED" ? "executed" : "done") : i === reached ? "current" : "pending", at: passed ? when(doc, st) : undefined });
  });
  if (s === "REJECTED") stops.push({ status: "REJECTED", state: "rejected", at: when(doc, "REJECTED") });
  return stops;
}

export function rejectText(doc: Document): string | null {
  const r = doc.reject_reason;
  if (!r) return null;
  const key = `reject_reasons.${r.code}`;
  const reason = hasAgentText(key) ? tAgent(key) : r.bank_message ?? "";
  return t("sign.result.rejected", { reason });
}

interface DocumentPathProps {
  doc: Document;
  /** Статус временно неизвестен (банк не ответил): говорим честно, не «не исполнен». */
  unknown?: boolean;
  onCheckNow?: () => void;
  onWhyRejected?: () => void;
}

/** Путь документа по статусам (work/DESIGN.md, 6.5): пунктир до подписи, сплошная после. */
export function DocumentPath({ doc, unknown, onCheckNow, onWhyRejected }: DocumentPathProps) {
  const stops = pathStops(doc);
  return (
    <section className="doc-path" aria-label={t("sign.path_title")} data-doc-status={doc.status}>
      <h4 className="answer__section-title">{t("sign.path_title")}</h4>
      <ol className="route route--path">
        {stops.map((stop) => (
          <li key={stop.status} className="stop" data-path={stop.state} data-status={stop.state === "pending" ? undefined : stop.status}>
            <span className="stop__dot" aria-hidden="true" />
            <div className="stop__body">
              <div className="stop__title">{tAgent(`doc_status.${stop.status}.path_label`)}</div>
              {stop.state === "current" && !unknown ? <div className="stop__state">{t("sign.path.bank_processing")}</div> : null}
              {stop.at ? (
                <time className="stop__time num" dateTime={stop.at}>
                  {t("sign.path_time", { date: formatDate(stop.at), time: formatTime(stop.at) })}
                </time>
              ) : null}
              {stop.status === "DRAFT" ? <div className="stop__brief">{doc.created_via === "web" ? t("sign.path.by_you") : t("sign.path.by_assistant")}</div> : null}
            </div>
          </li>
        ))}
      </ol>
      <p className="doc-path__result" role="status" aria-live="polite">
        {doc.status === "EXECUTED" && when(doc, "EXECUTED")
          ? t("sign.result.executed", { date: formatDate(when(doc, "EXECUTED")!), time: formatTime(when(doc, "EXECUTED")!) })
          : doc.status === "REJECTED"
            ? rejectText(doc)
            : doc.status === "CANCELLED"
              ? t("sign.result.cancelled")
              : doc.status === "EXPIRED"
                ? t("sign.card.expired")
                : doc.status === "SIGNED" || doc.status === "ACCEPTED"
                  ? t("sign.result.signed")
                  : null}
      </p>
      {doc.reject_reason?.bank_message ? <BankText className="doc-path__bank-note" value={doc.reject_reason.bank_message} /> : null}
      {unknown ? (
        <div className="notice notice--warn">
          <p>{t("sign.path.status_unknown")}</p>
          {onCheckNow ? (
            <button type="button" className="button button--secondary" onClick={onCheckNow}>
              {t("actions.check_status")}
            </button>
          ) : null}
        </div>
      ) : null}
      {doc.status === "REJECTED" && onWhyRejected ? (
        <button type="button" className="button button--secondary" onClick={onWhyRejected}>
          {t("sign.path.why_rejected")}
        </button>
      ) : null}
    </section>
  );
}

/** Мини-путь из пяти точек для списка документов. */
export function MiniPath({ status }: { status: DocStatus }) {
  const order: DocStatus[] = ["DRAFT", "AWAITING_SIGNATURE", "SIGNED", "ACCEPTED", "EXECUTED"];
  const idx = status === "REJECTED" ? 3 : status === "CANCELLED" || status === "EXPIRED" ? 0 : order.indexOf(status);
  return (
    <span className="mini-path" aria-hidden="true" data-status={status}>
      {order.map((st, i) => (
        <span key={st} className="mini-path__dot" data-on={i <= idx ? "true" : undefined} data-gate={st === "AWAITING_SIGNATURE" ? "true" : undefined} />
      ))}
    </span>
  );
}
