import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError } from "../api/errors";
import type { PaymentPassport } from "../contracts/agent_response";
import type { DocStatus } from "../contracts/bank";
import { AppHeader } from "../components/AppHeader";
import { BankText } from "../components/BankText";
import { StatusBadge } from "../components/StatusBadge";
import { formatDate, formatTime } from "../format/date";
import { useSession } from "../session/SessionProvider";
import { hasAgentText, hasText, t, tAgent } from "../texts";
import { ChecksList } from "../chat/Answer";

const when = (iso?: string | null) => (iso ? t("sign.path_time", { date: formatDate(iso), time: formatTime(iso) }) : "—");

/**
 * Паспорт платежа (work/DESIGN.md, 6.15): одна страница для разбора — кто попросил, как понял, что сделал, какие
 * данные и проверки, кто и когда подписал, путь документа. Собирается кодом из журнала и ответа банка.
 */
export function PassportScreen() {
  const { api, session, logout, expire } = useSession();
  const { id = "" } = useParams();
  const [state, setState] = useState<{ status: "loading" } | { status: "error" } | { status: "ready"; value: PaymentPassport }>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!session) return;
    let alive = true;
    api.agent.getPassport(session.access_token, id).then(
      (value) => alive && setState({ status: "ready", value }),
      (err: unknown) => {
        if (!alive) return;
        if (err instanceof ApiError && err.isUnauthorized) expire();
        else setState({ status: "error" });
      },
    );
    return () => {
      alive = false;
    };
  }, [api, session, id, attempt, expire]);

  if (!session) return null;
  const p = state.status === "ready" ? state.value : null;
  const manual = p?.created_via === "web";
  const status = (p?.status ?? "DRAFT") as DocStatus;

  return (
    <div className="page">
      <AppHeader client={session.client} onLogout={() => void logout()} />
      <main className="page__main passport">
        <p className="passport__nav">
          <Link to={`/documents/${encodeURIComponent(id)}`}>{t("actions.back")}</Link>
          <button type="button" className="button button--secondary" onClick={() => window.print()}>
            {t("passport.print")}
          </button>
        </p>
        {state.status === "loading" ? <p role="status">{t("a11y.loading")}</p> : null}
        {state.status === "error" ? (
          <div className="notice notice--danger" role="alert">
            <p>{t("passport.load_failed")}</p>
            <button type="button" className="button button--secondary" onClick={() => setAttempt((n) => n + 1)}>
              {t("actions.retry")}
            </button>
          </div>
        ) : null}
        {p ? (
          <>
            <header className="passport__head">
              <h1 className="passport__title">{t("passport.title", { doc_number: p.document_number })}</h1>
              <StatusBadge status={status} />
            </header>
            <p className="passport__meta">{t("passport.generated_at", { date: formatDate(p.generated_at), time: formatTime(p.generated_at) })}</p>
            <p className="passport__meta">{t("passport.model_note")}</p>
            <dl className="passport__rows">
              {manual ? (
                <div className="passport__row">
                  <dt>{t("passport.created_via")}</dt>
                  <dd>{t("passport.manual")}</dd>
                </div>
              ) : (
                <>
                  <div className="passport__row">
                    <dt>{t("passport.requested_by")}</dt>
                    <dd>
                      {p.requested_by ? (
                        <>
                          <BankText value={p.requested_by.client_name} />, {hasText(`passport.channels.${p.requested_by.channel}`) ? t(`passport.channels.${p.requested_by.channel}` as Parameters<typeof t>[0]) : p.requested_by.channel}, {when(p.requested_by.at)}
                        </>
                      ) : (
                        "—"
                      )}
                      {p.user_message ? (
                        <blockquote className="passport__quote">
                          <BankText value={p.user_message} />
                        </blockquote>
                      ) : null}
                    </dd>
                  </div>
                  <div className="passport__row">
                    <dt>{t("passport.understanding")}</dt>
                    <dd>
                      <BankText value={p.understood_as || "—"} />
                      {(p.assumptions ?? []).map((a, i) => (
                        <p key={i} className="passport__sub">
                          <BankText value={a.text} />
                        </p>
                      ))}
                    </dd>
                  </div>
                  <div className="passport__row">
                    <dt>{t("passport.steps")}</dt>
                    <dd>
                      <ol className="passport__steps">
                        {(p.steps ?? []).map((s) => (
                          <li key={s.id}>
                            <span className="passport__step-title">{s.title || s.operation}</span> <BankText value={s.brief} /> <span className="num passport__sub">{formatTime(s.started_at)}</span>
                          </li>
                        ))}
                      </ol>
                    </dd>
                  </div>
                </>
              )}
              <div className="passport__row">
                <dt>{t("passport.data_used")}</dt>
                <dd>
                  <table className="why-details__facts">
                    <tbody>
                      {(p.facts ?? []).map((f) => (
                        <tr key={f.id}>
                          <th scope="row">
                            <BankText value={f.label} />
                          </th>
                          <td className="amount-col num">
                            {f.value}
                            {f.unit ? ` ${f.unit}` : ""}
                          </td>
                          <td className="why-details__source">{t(`route.sources.${f.source ?? "bank"}`)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </dd>
              </div>
              <div className="passport__row">
                <dt>{t("passport.checks")}</dt>
                <dd>{(p.checks ?? []).length ? <ChecksList checks={p.checks ?? []} title={t("passport.checks")} /> : "—"}</dd>
              </div>
              <div className="passport__row">
                <dt>{t("passport.signed_by")}</dt>
                <dd>
                  {p.confirmation ? (
                    <>
                      <BankText value={p.confirmation.by} />, {t(`passport.confirmation_methods.${p.confirmation.method}`)}, {when(p.confirmation.at)}
                    </>
                  ) : (
                    t("passport.not_signed")
                  )}
                  <p className="passport__sub">
                    {t("passport.fingerprint")}: <code>{p.fingerprint}</code>
                  </p>
                </dd>
              </div>
              <div className="passport__row">
                <dt>{t("passport.status_path")}</dt>
                <dd>
                  {(p.status_history ?? []).map((h, i) => (
                    <span key={i} className="passport__path-item">
                      {hasAgentText(`doc_status.${String(h.status)}.path_label`) ? tAgent(`doc_status.${String(h.status)}.path_label` as never) : String(h.status)} {when(h.at as string)}
                      {i < (p.status_history ?? []).length - 1 ? " → " : ""}
                    </span>
                  ))}
                </dd>
              </div>
              <div className="passport__row">
                <dt>{t("passport.trace")}</dt>
                <dd>
                  <code>{p.trace_id}</code>
                </dd>
              </div>
            </dl>
          </>
        ) : null}
      </main>
    </div>
  );
}
