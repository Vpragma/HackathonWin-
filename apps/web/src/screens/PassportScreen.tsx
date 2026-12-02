import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError } from "../api/errors";
import type { AgentResponse, DocumentChecks, PaymentPassport } from "../contracts/agent_response";
import type { DocStatus, Document } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { docTitle } from "../components/docTitle";
import { BigMoney } from "../components/Money";
import { StatusBadge } from "../components/StatusBadge";
import { formatDate, formatTime } from "../format/date";
import { formatIban } from "../format/iban";
import { onlyLabel, plainLabels } from "../format/labels";
import { useSession } from "../session/SessionProvider";
import { hasAgentText, hasText, t, tAgent } from "../texts";
import { ChecksList } from "../chat/Answer";
import { usePanel } from "../service/ServicePanel";
import { Autograph, Stamp } from "../sign/Seal";
import { BackToBank } from "../v4/BackToBank";
import "./passport-print.css";
import "../sign/leaf.css";
import { useOneSheet } from "./oneSheet";
import { CertificateDownload, detailRows, OWN_MOVES } from "../sign/DocDetails";
import { docValues } from "../sign/words";

const when = (iso?: string | null) => (iso ? t("sign.path_time", { date: formatDate(iso), time: formatTime(iso) }) : "—");

const lower = (text: string) => text.charAt(0).toLowerCase() + text.slice(1);

const LABEL_RE = /\[(КОНТРАГЕНТ|УНП)_\d+\]/g;

/**
 * Имена вместо меток — там, где это однозначно: в паспорте встретилась одна метка контрагента (или УНП), и у документа
 * банка один получатель. Помощник паспорт отдаёт обезличенным (в журнале и у модели — метки), настоящие имена экран берёт
 * у банка и из своего же ответа помощника. Что не узнать — обычным словом: метка модели на экран человека не попадает.
 */
export function labelResolver(passport: PaymentPassport, doc: Document | null): (text: string | null | undefined) => string {
  const found = new Map<string, Set<string>>();
  for (const m of JSON.stringify(passport).matchAll(LABEL_RE)) {
    if (!found.has(m[1])) found.set(m[1], new Set());
    found.get(m[1])?.add(m[0]);
  }
  const map = new Map<string, string>();
  const one = (kind: string) => (found.get(kind)?.size === 1 ? [...(found.get(kind) ?? [])][0] : null);
  const cp = one("КОНТРАГЕНТ");
  if (cp && doc?.payee?.name) map.set(cp, doc.payee.name);
  const unp = one("УНП");
  if (unp && doc?.payee?.unp) map.set(unp, doc.payee.unp);
  return (text) => plainLabels((text ?? "").replace(LABEL_RE, (label) => map.get(label) ?? label));
}

/**
 * Паспорт платежа (work/DESIGN.md, 6.15): одна страница для разбора — кто попросил, как понял, что сделал, какие
 * данные и проверки, кто и когда подписал, путь документа. Собирается кодом из журнала и ответа банка.
 */
export function PassportScreen() {
  const { api, session, expire } = useSession();
  const { id = "" } = useParams();
  const [state, setState] = useState<{ status: "loading" } | { status: "error" } | { status: "ready"; value: PaymentPassport }>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [doc, setDoc] = useState<Document | null>(null);
  // слова человека дословно, проверки и данные с настоящими именами — только ему: у маршрута паспорта вместо них метки
  const [own, setOwn] = useState<{ words?: string; answers?: string[]; iso?: Record<string, string>; checks?: DocumentChecks; answer?: AgentResponse | null }>({});

  useEffect(() => {
    if (!session) return;
    let alive = true;
    setOwn({});
    api.agent.getDocumentChecks(session.access_token, id).then(
      (checks) => alive && setOwn((old) => ({ ...old, checks })),
      () => undefined,
    );
    // Настоящие имена и счета — из документа банка; не ответил банк — паспорт остаётся с метками.
    api.bank.getDocument(session.access_token, id).then(
      (value) => alive && setDoc(value),
      () => alive && setDoc(null),
    );
    api.agent.getPassport(session.access_token, id).then(
      (value) => {
        if (!alive) return;
        setState({ status: "ready", value });
        if (value.iso)
          api.agent.isoValues(session.access_token, id).then(
            ({ values }) => alive && setOwn((old) => ({ ...old, iso: values })),
            () => undefined, // значений нет: останутся поле и элемент
          );
        if (!value.trace_id || value.created_via === "web") return;
        api.agent.turnWords(session.access_token, value.trace_id).then(
          // просьба — первая реплика дела; надпись нажатой кнопки — отдельной строкой «Уточнили» (круг 3, А29)
          ({ text, asked, answers }) => alive && setOwn((old) => ({ ...old, words: asked || text, answers: asked ? answers : [] })),
          () => undefined, // ход забыт: останутся слова из журнала
        );
        api.agent.getTurn(session.access_token, value.trace_id).then(
          (answer) => alive && setOwn((old) => ({ ...old, answer })),
          () => undefined,
        );
      },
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

  const sheet = useRef<HTMLElement>(null);
  useOneSheet(sheet);
  const panel = usePanel();

  if (!session) return null;
  const p = state.status === "ready" ? state.value : null;
  const manual = p?.created_via === "web";
  const status = (p?.status ?? "DRAFT") as DocStatus;
  const words = docValues(doc ?? {});
  const details = doc ? detailRows(doc) : [];
  const named = p ? labelResolver(p, doc) : (text: string | null | undefined) => text ?? "";
  // данные и проверки — из того же черновика: отпечаток совпал, значит это те же числа, но с именами
  const same = own.checks && !own.checks.stale && own.checks.fingerprint === p?.fingerprint ? own.checks : null;
  const facts = ((same?.facts?.length ? same.facts : p?.facts) ?? []).filter((f) => !onlyLabel(named(f.value)) && !onlyLabel(f.value));
  const checks = (same?.checks?.length ? same.checks : p?.checks) ?? [];
  const steps = (own.answer?.steps?.length ? own.answer.steps : p?.steps) ?? [];
  const assumptions = (own.answer?.assumptions?.length ? own.answer.assumptions : p?.assumptions) ?? [];
  const words_said = own.words || (p?.user_message ? named(p.user_message) : "");
  // конец пути — штампом на документе; пока документ в пути, статус остаётся пилюлей в заголовке
  const final = ["EXECUTED", "REJECTED", "CANCELLED", "EXPIRED"].includes(status);
  const finalAt = final ? [...(p?.status_history ?? [])].reverse().find((h) => h.status === status)?.at : undefined;
  const paper = Boolean(doc && (doc.payee?.name || doc.amount || doc.fields?.purpose || details.length));
  const kind = doc ? docTitle(doc).replace(/\s*№\s*\S+$/, "") : "";

  return (
    <div className="page">
      <section ref={sheet} className="page__main passport">
        <p className="passport__nav">
          <Link className="passport__back" to={`/documents/${encodeURIComponent(id)}`}>
            {t("actions.back")}
          </Link>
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
              <BackToBank to={`/documents/${encodeURIComponent(id)}`} />
              <h1 className="passport__title">{t("passport.title", { ...words, doc_number: p.document_number })}</h1>
              {final && paper ? null : <StatusBadge status={status} />}
            </header>
            <p className="passport__meta">
              {t("passport.generated_at", { date: formatDate(p.generated_at), time: formatTime(p.generated_at) })} {t("passport.model_note")}
            </p>
            {doc && paper ? (
              <section className="card p7-scope passport__payment" aria-label={words.doc_cap}>
                <div className="passport__top">
                  <h2 className="card__title">{kind}</h2>
                  {final ? <Stamp status={status} at={finalAt ? String(finalAt) : null} /> : null}
                </div>
                {doc.amount ? (
                  <p className="passport__sum">
                    <span className="visually-hidden">{t("passport.amount")}: </span>
                    <BigMoney amount={doc.amount} currency={doc.currency ?? undefined} />
                  </p>
                ) : null}
                <dl className="passport__grid">
                  {doc.payee?.name && !OWN_MOVES.has(doc.type ?? "") ? (
                    <div>
                      <dt>{t("passport.payee")}</dt>
                      <dd>
                        <BankText value={doc.payee.name} />
                        {doc.payee.unp ? <span className="passport__sub num">{t("home.client_unp", { unp: doc.payee.unp })}</span> : null}
                      </dd>
                    </div>
                  ) : null}
                  {details.map(([label, value]) => (
                    <div key={label}>
                      <dt>{label}</dt>
                      <dd>
                        <BankText value={value} />
                      </dd>
                    </div>
                  ))}
                  {doc.fields?.purpose ? (
                    <div className="passport__wide">
                      <dt>{t("passport.purpose")}</dt>
                      <dd>
                        <BankText value={doc.fields.purpose} />
                      </dd>
                    </div>
                  ) : null}
                </dl>
                {doc.payee?.iban || doc.payer?.iban ? (
                  <dl className="passport__grid passport__accounts">
                    {doc.payee?.iban ? (
                      <div>
                        <dt>{t("passport.payee_account")}</dt>
                        <dd className="iban">{formatIban(doc.payee.iban)}</dd>
                      </div>
                    ) : null}
                    {doc.payer?.iban ? (
                      <div>
                        <dt>{t("passport.payer_account")}</dt>
                        <dd className="iban">{formatIban(doc.payer.iban)}</dd>
                      </div>
                    ) : null}
                  </dl>
                ) : null}
                {doc.payee?.name ? <p className="passport__sub">{t("passport.names_note", words)}</p> : null}
                <CertificateDownload doc={doc} />
                {p.confirmation ? (
                  <>
                    <hr className="tear" />
                    <div className="passport__signed">
                      <Autograph name={session.client.short_name} at={p.confirmation.at} flourish={p.confirmation.method !== "button"} />
                      <p className="passport__print num" title={t("passport.fingerprint_hint")}>
                        {t("sign.card.fingerprint_line", { fingerprint: doc.fingerprint_short ?? p.fingerprint.slice(0, 12) })}
                      </p>
                    </div>
                  </>
                ) : null}
              </section>
            ) : null}
            <dl className="passport__rows card p7-scope">
              {manual ? (
                <div className="passport__row">
                  <dt>{t("passport.created_via")}</dt>
                  <dd>{t("passport.manual")}</dd>
                </div>
              ) : (
                <>
                  {p.requested_by || words_said ? (
                    <div className="passport__row">
                      <dt>{t("passport.requested_by")}</dt>
                      <dd>
                        {p.requested_by ? (
                          <>
                            <BankText value={session.client.short_name} />, {hasText(`passport.channels.${p.requested_by.channel}`) ? t(`passport.channels.${p.requested_by.channel}` as Parameters<typeof t>[0]) : p.requested_by.channel}, {when(p.requested_by.at)}
                          </>
                        ) : (
                          null
                        )}
                        {words_said ? (
                          <blockquote className="passport__quote">
                            <BankText value={words_said} />
                          </blockquote>
                        ) : null}
                        {own.answers?.length ? (
                          <p className="passport__sub">
                            <BankText value={t("passport.clarified", { words: own.answers.map((x) => `«${x}»`).join(", ") })} />
                          </p>
                        ) : null}
                      </dd>
                    </div>
                  ) : null}
                  {p.understood_as || assumptions.length ? (
                    <div className="passport__row">
                      <dt>{t("passport.understanding")}</dt>
                      <dd>
                        <BankText value={p.understood_as || ""} />
                        {assumptions.map((a, i) => (
                          <p key={i} className="passport__sub">
                            <BankText value={named(a.text)} />
                          </p>
                        ))}
                      </dd>
                    </div>
                  ) : null}
                  {steps.length ? (
                    <div className="passport__row" data-print="no">
                      <dt>{t("passport.steps")}</dt>
                      <dd>
                        <ol className="passport__steps">
                          {steps.map((s) => (
                            <li key={s.id}>
                              <span className="passport__step-title">{s.title || s.operation}</span> <BankText value={named(s.brief)} /> <span className="num passport__sub">{formatTime(s.started_at)}</span>
                            </li>
                          ))}
                        </ol>
                      </dd>
                    </div>
                  ) : null}
                </>
              )}
              {facts.length ? (
                <div className="passport__row" data-print="no">
                  <dt>{t("passport.data_used")}</dt>
                  <dd>
                    <table className="why-details__facts">
                      <tbody>
                        {facts.map((f) => (
                          <tr key={f.id}>
                            <th scope="row">
                              <BankText value={named(f.label)} />
                            </th>
                            <td className="amount-col num">
                              {named(f.value)}
                              {f.unit ? ` ${f.unit}` : ""}
                            </td>
                            <td className="why-details__source">{t(`route.sources.${f.source ?? "bank"}`)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </dd>
                </div>
              ) : null}
              {checks.length ? (
                <div className="passport__row">
                  <dt>{t("passport.checks")}</dt>
                  <dd>
                    <ChecksList checks={checks.map((c) => ({ ...c, text: named(c.text) }))} title={t("passport.checks")} bare />
                  </dd>
                </div>
              ) : null}
              {p.iso ? (
                <div className="passport__row" data-print="no" data-iso={p.iso.version}>
                  <dt>{t("passport.iso_title")}</dt>
                  <dd>
                    <table className="why-details__facts passport__iso">
                      <tbody>
                        {(p.iso.rows ?? []).map((r) => (
                          <tr key={r.element}>
                            <th scope="row">{r.field}</th>
                            <td>
                              {own.iso?.[r.element] ? (
                                <>
                                  <BankText className="num" value={own.iso[r.element]} />
                                  <br />
                                </>
                              ) : null}
                              <code>{r.element}</code>
                            </td>
                            <td className="why-details__source">{r.rule}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <p className="passport__sub">{p.iso.label}</p>
                  </dd>
                </div>
              ) : null}
              {p.fraud && (p.fraud.level ?? 0) > 0 ? (
                <div className="passport__row" data-fraud-level={p.fraud.level}>
                  <dt>{t("passport.fraud")}</dt>
                  <dd>
                    <p>{t(p.fraud.level === 2 ? "passport.fraud_stop" : "passport.fraud_attention", { pause: String(p.fraud.pause_s ?? 0) })}</p>
                    <ul className="passport__fraud">
                      {(p.fraud.signals ?? []).map((s) => (
                        <li key={s.code}>
                          <b>{s.title}</b> — {named(s.text)}
                        </li>
                      ))}
                    </ul>
                    {p.fraud_answer ? <p className="passport__sub">{p.fraud_answer}</p> : null}
                  </dd>
                </div>
              ) : null}
              <div className="passport__row">
                <dt>{t("passport.signed_by")}</dt>
                <dd>
                  {p.confirmation ? (
                    <>
                      <BankText value={session.client.short_name} />, {lower(t(`passport.confirmation_methods.${p.confirmation.method}`))}, {when(p.confirmation.at)}
                      {p.confirmation.method === "button" ? <p className="passport__sub">{t("passport.button_note")}</p> : null}
                    </>
                  ) : (
                    t("passport.not_signed")
                  )}
                  <p className="passport__sub">
                    {t("passport.fingerprint")}: <code title={p.fingerprint}>{p.fingerprint.slice(0, 12)}</code>
                  </p>
                </dd>
              </div>
              <div className="passport__row" hidden={!p.status_history?.length}>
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
              {p.trace_id ? (
                <div className="passport__row passport__row--trace">
                  <dt>{t("passport.trace")}</dt>
                  <dd>
                    <button type="button" className="passport__trace" title={p.trace_id} onClick={() => panel.open({ kind: "journal", traceId: p.trace_id! })}>
                      {t("passport.trace_open")}
                    </button>
                  </dd>
                </div>
              ) : null}
            </dl>
          </>
        ) : null}
      </section>
    </div>
  );
}
