import { useCallback, useContext, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { flushSync } from "react-dom";
import { Link } from "react-router";
import { ApiError } from "../api/errors";
import { newIdempotencyKey } from "../api/http";
import type { Check, DocumentChecks } from "../contracts/agent_response";
import type { CodeChallenge, Document } from "../contracts/bank";
import { ownDocumentName } from "../bankb/look";
import { BankText } from "../components/BankText";
import { docTitle } from "../components/docTitle";
import { FraudStop } from "./FraudStop";
import { Icon } from "../components/Icon";
import { BigMoney, Money } from "../components/Money";
import { StatusBadge } from "../components/StatusBadge";
import { formatDate, formatTime } from "../format/date";
import { formatIban, shortIban } from "../format/iban";
import { formatMoney } from "../format/money";
import { useSession } from "../session/SessionProvider";
import { ShellContext } from "../shell/ShellContext";
import { hasText, t, type TextKey } from "../texts";
import { Duo } from "../v4/Duo";
import { Sheet } from "../v4/Sheet";
import { ChecksList } from "../chat/Answer";
import { useNarrow } from "../components/useNarrow";
import { BatchRows } from "./BatchRows";
import { CodeCells } from "./CodeCells";
import { CertificateDownload, DocDetailRows, IsoDownload, OrderPrint, OWN_MOVES } from "./DocDetails";
import { DocumentPath, isFinal, signedAt } from "./DocumentPath";
import { GoneRow } from "./GoneRow";
import { Autograph } from "./Seal";
import { mainMoney } from "./money";
import { docValues, docWord } from "./words";
import "./result.css";

type Load<T> = { status: "loading" } | { status: "error"; error: unknown } | { status: "ready"; value: T };
/** none — у помощника проверок этого документа нет: он создан не в чате (банк, внешний клиент). */
type ChecksLoad = Load<DocumentChecks> | { status: "none" };

interface SignatureCardProps {
  documentId: string;
  /** Номер из pending_action — только чтобы сказать, какой документ не удалось получить. */
  documentNumber?: string;
  /** Отпечаток из pending_action — только для сверки с тем, что вернёт банк. */
  expectedFingerprint?: string;
  onBankChanged?: () => void;
  /** Реплика помощнику («Почему отклонили?», «Подготовить заново»). */
  onAsk?: (text: string) => void;
  /** Текст в поле ввода чата («Изменить»). */
  onPrefill?: (text: string) => void;
  /** Пауза опроса статуса после подписи, мс. */
  pollMs?: number;
  /** Карточка стоит в ответе помощника (а не на странице документа): только для вида. */
  inChat?: boolean;
  /** Короткая карточка: главное и «Все реквизиты» — чтобы кнопка подписи была на экране без прокрутки. */
  dense?: boolean;
}

/**
 * Имя действия по виду документа (sign.confirm_labels.<type>, Р-25): «Подписать платёж», «Подписать перевод»,
 * «Отправить заявку». Одно имя на карточке и под полем кода (docs/07, раздел 5).
 */
export function signLabel(doc: Pick<Document, "type"> & { title?: string | null; details?: unknown }): string {
  // банк называет платежи по-своему («Платёжная инструкция») — и кнопка говорит его словом
  if (isPayment(doc) && ownDocumentName(doc)) return t("sign.card.sign_doc", { doc_acc: docWord(doc).acc });
  if (doc.type === "request" && ownDocumentName(doc)) return t("sign.card.send_doc", { doc_acc: docWord(doc).acc });
  const key = `sign.confirm_labels.${doc.type ?? "payment_order"}`;
  if (hasText(key)) return t(key);
  return doc.type && doc.type !== "payment_order" ? t("sign.confirm_labels.other") : t("actions.sign_payment");
}

/** Почему код больше не подойдёт — и что об этом сказать. Дальше один путь: новый код. */
const SPENT_CODE: Record<string, TextKey> = {
  code_expired: "sign.errors.code_expired",
  attempts_exceeded: "sign.card.attempts_exceeded",
  code_used: "sign.card.code_used",
  other_document: "sign.card.other_document",
};

type SignPhase = "idle" | "requesting" | "code" | "signing";
interface Notice {
  text: string;
  tone: "warn" | "danger";
  checkStatus?: boolean;
}

/** Банк не принял действие: документ уже в другом состоянии — говорим, в каком на самом деле. */
const ALREADY: Partial<Record<Document["status"], TextKey>> = {
  SIGNED: "sign.errors.already_signed",
  ACCEPTED: "sign.errors.already_signed",
  EXECUTED: "sign.errors.already_signed",
  REJECTED: "sign.errors.already_rejected",
  CANCELLED: "sign.errors.already_cancelled",
  EXPIRED: "sign.errors.already_expired",
};

/** Какая проверка помощника говорит о том же, что и пометка банка на документе. */
const CHECK_OF_FLAG: Record<string, string> = {
  new_payee: "new_payee",
  duplicate_suspected: "duplicate_30d",
  unusual_amount: "amount_unusual",
  suspicious_content: "suspicious_content",
};

const BY_KEY = { agent: "sign.card.prepared_by.agent", mcp: "sign.card.prepared_by.mcp", telegram: "sign.card.prepared_by.telegram", web: "sign.card.prepared_by.web" } as const;

/**
 * Карточка подписи (work/DESIGN.md, 6.3–6.4). Все поля — из банка по номеру документа (GET /documents/{id}),
 * проверки — у помощника по номеру (GET /documents/{id}/checks). Из текста модели сюда не попадает ничего.
 * «Подписать» идёт в модуль подтверждения с sign_token, код человек переносит из окна «телефон» сам.
 */
const PAYMENT_TYPES = new Set(["payment_order", "budget_payment", "payment_batch", "salary", "own_transfer"]);

/** Платёж получателю — слово «платёж»; заявка, справка, досрочное погашение — «документ». */
export function isPayment(doc: Pick<Document, "type">): boolean {
  return PAYMENT_TYPES.has(doc.type ?? "payment_order");
}

/** Цвет строки итога: удача, отказ, остальное — спокойно. */
const OUTCOME_TONE: Partial<Record<Document["status"], "ok" | "bad">> = { SIGNED: "ok", ACCEPTED: "ok", EXECUTED: "ok", REJECTED: "bad" };

const isZero = (amount: string | null | undefined) => !amount || /^-?0+(\.0+)?$/.test(amount);

/** Строка после подписи: сумма списания; у заявки с платой — плата; у заявки без денег — только название. */
function signedLine(doc: Document, title: string): string {
  const currency = doc.currency ?? "BYN";
  if (!isZero(doc.amount)) return t("sign.card.signed_line", { title, amount: formatMoney(doc.total_debit ?? doc.amount ?? "0.00", currency) });
  if (!isZero(doc.fee)) return t("sign.card.signed_line_fee", { title, amount: formatMoney(doc.fee ?? "0.00", currency) });
  return t("sign.card.signed_line_plain", { title });
}

/** Последнее состояние документа, полученное от банка в этой вкладке: показать его, если банк сейчас молчит. */
const KNOWN_KEY = "hw.signcard.known.v1";
type Known = { doc: Document; at: number };

function knownDocs(): Record<string, Known> {
  try {
    return JSON.parse(sessionStorage.getItem(KNOWN_KEY) ?? "{}") as Record<string, Known>;
  } catch {
    return {};
  }
}

export function rememberDocument(doc: Document, at: number = Date.now()): void {
  try {
    const all = knownDocs();
    all[doc.id] = { doc, at };
    const keep = Object.entries(all)
      .sort((a, b) => b[1].at - a[1].at)
      .slice(0, 20);
    sessionStorage.setItem(KNOWN_KEY, JSON.stringify(Object.fromEntries(keep)));
  } catch {
    /* хранилище вкладки недоступно — просто не запоминаем */
  }
}

export function knownDocument(id: string): Known | null {
  return knownDocs()[id] ?? null;
}

export function SignatureCard({ documentId, documentNumber, expectedFingerprint, onBankChanged, onAsk, onPrefill, pollMs = 1000, inChat = false, dense = false }: SignatureCardProps) {
  const { api, session, expire, expectPhone } = useSession();
  const [doc, setDoc] = useState<Load<Document>>({ status: "loading" });
  const [checks, setChecks] = useState<ChecksLoad>({ status: "loading" });
  const [fpAck, setFpAck] = useState(false);
  const [phase, setPhase] = useState<SignPhase>("idle");
  const [challenge, setChallenge] = useState<CodeChallenge | null>(null);
  const [code, setCode] = useState("");
  const [notice, setNotice] = useState<Notice | null>(null);
  // код больше не годится (попытки закончились, устарел, уже использован): одна главная кнопка — новый код
  const [spent, setSpent] = useState(false);
  // подписали сейчас, на этом экране: росчерк рисуется на глазах; документ открыт позже — он уже стоит
  const [justSigned, setJustSigned] = useState(false);
  const [confirmCancel, setConfirmCancel] = useState(false);
  // отменили сейчас, кнопкой этой карточки: итог виден целиком, а не строкой
  const [justCancelled, setJustCancelled] = useState(false);
  const [statusUnknown, setStatusUnknown] = useState(false);
  // банк сейчас не отвечает: показываем последнее известное состояние (время — когда его получили)
  const [staleAt, setStaleAt] = useState<number | null>(null);
  const busy = useRef(false);
  const prevDoc = useRef<Document | null>(null);
  const [showPassed, setShowPassed] = useState(false);
  // на телефоне — главное (получатель, назначение), остальные реквизиты — по кнопке (круг 2: карточка длиннее экрана)
  const [allFields, setAllFields] = useState(false);
  const narrow = useNarrow();
  // короткая карточка — на телефоне и в разговоре (круг 3: «60 слов в одной карточке, в 2,5 раза больше образца»)
  // на телефоне карточка всегда короткая: реквизиты целиком — листом снизу
  const compact = (narrow || inChat || dense) && (narrow || !allFields);
  const codeInput = useRef<HTMLInputElement>(null);
  const codeForm = useRef<HTMLFormElement>(null);
  const titleId = useId();
  const codeId = useId();

  const access = session?.access_token ?? "";
  const signToken = session?.sign_token ?? "";

  const fail = useCallback(
    (err: unknown): boolean => {
      if (err instanceof ApiError && err.isUnauthorized) {
        expire();
        return true;
      }
      return false;
    },
    [expire],
  );

  const loadDoc = useCallback(async () => {
    try {
      const d = await api.bank.getDocument(access, documentId);
      rememberDocument(d);
      setStaleAt(null);
      setDoc({ status: "ready", value: d });
      return d;
    } catch (err) {
      if (fail(err)) return null;
      const known = knownDocument(documentId);
      if (known) {
        setStaleAt(known.at);
        setDoc({ status: "ready", value: known.doc });
      } else setDoc({ status: "error", error: err });
      return null;
    }
  }, [api, access, documentId, fail]);

  const loadChecks = useCallback(async () => {
    setChecks({ status: "loading" });
    try {
      setChecks({ status: "ready", value: await api.agent.getDocumentChecks(access, documentId) });
    } catch (err) {
      if (fail(err)) return;
      // 404 — помощник этот документ не готовил и не проверял: говорим это честно, подпись не блокируем
      // (банк проверяет реквизиты и остаток сам, решение — за человеком, поля перед ним).
      if (err instanceof ApiError && err.status === 404) setChecks({ status: "none" });
      else setChecks({ status: "error", error: err });
    }
  }, [api, access, documentId, fail]);

  useEffect(() => {
    void loadDoc();
    void loadChecks();
  }, [loadDoc, loadChecks]);

  const current = doc.status === "ready" ? doc.value : null;
  const status = current?.status;

  // После подписи — опрос пути документа до конечного статуса (по sign_token, через модуль подтверждения).
  useEffect(() => {
    if (!status || (status !== "SIGNED" && status !== "ACCEPTED")) return;
    let stopped = false;
    const timer = setTimeout(async () => {
      try {
        const d = await api.agent.confirmStatus(signToken, documentId);
        if (stopped) return;
        setStatusUnknown(false);
        setDoc({ status: "ready", value: d });
        if (isFinal(d.status) || d.status !== status) onBankChanged?.();
      } catch (err) {
        if (stopped || fail(err)) return;
        // Банк не ответил: статус неизвестен, но мы не пишем «не исполнен» и продолжаем спрашивать.
        setStatusUnknown(true);
        setDoc((prev) => (prev.status === "ready" ? { ...prev, value: { ...prev.value } } : prev));
      }
    }, pollMs);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [api, signToken, documentId, status, doc, pollMs, onBankChanged, fail]);

  const mismatch = Boolean(current && expectedFingerprint && current.fingerprint !== expectedFingerprint);
  const checksValue = checks.status === "ready" ? checks.value : null;
  const checksStale = Boolean(checksValue && (checksValue.stale || (current && checksValue.fingerprint !== current.fingerprint)));

  // Проверки устарели (документ менялся) — помощник пересчитывает их, мы спрашиваем снова.
  useEffect(() => {
    if (!checksStale) return;
    const timer = setTimeout(() => void loadChecks(), 1500);
    return () => clearTimeout(timer);
  }, [checksStale, loadChecks]);

  // шаг с кодом виден целиком: поле, кнопка и «Назад» — над полем разговора
  const coding = phase === "code" || (narrow && phase === "requesting");
  useEffect(() => {
    if (!coding) return;
    codeInput.current?.focus({ preventScroll: true });
    const show = () => codeForm.current?.scrollIntoView?.({ block: narrow ? "center" : "nearest" });
    const timer = setTimeout(show, 60);
    // пришло окно SMS или открылась клавиатура — место под карточкой изменилось: код остаётся на виду
    const frame = codeForm.current?.closest(".app4__main");
    const watch = narrow && frame && typeof ResizeObserver !== "undefined" ? new ResizeObserver(show) : null;
    if (frame) watch?.observe(frame);
    return () => {
      clearTimeout(timer);
      watch?.disconnect();
    };
  }, [coding, narrow]);

  // ошибка кода и вопрос об отмене появляются под тем, что уже на экране: показываем их целиком
  const asked = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!notice && !confirmCancel) return;
    const timer = setTimeout(() => (confirmCancel ? asked : codeForm).current?.scrollIntoView?.({ block: "nearest" }), 60);
    return () => clearTimeout(timer);
  }, [notice, confirmCancel]);

  // подписали — экран возвращается к карточке с итогом: пока вводили код, остальной разговор был убран
  const card = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!justSigned || !narrow) return;
    const timer = setTimeout(() => card.current?.scrollIntoView?.({ block: "start" }), 60);
    return () => clearTimeout(timer);
  }, [justSigned, narrow]);

  const reloadAfterChange = useCallback(async () => {
    // Запоминаем, что человек видел: после перечитывания карточка покажет, что изменилось.
    prevDoc.current = doc.status === "ready" ? doc.value : prevDoc.current;
    setChallenge(null);
    setSpent(false);
    setCode("");
    setPhase("idle");
    setFpAck(false);
    const [fresh] = await Promise.all([loadDoc(), loadChecks()]);
    return fresh;
  }, [loadDoc, loadChecks, doc]);

  // Помощник ответил или в банке что-то изменилось: неподписанный документ мог отмениться поправкой («нет, 120»), и
  // кнопки подписи на нём быть не должно (круг 2, п. 15). Спрашиваем банк только о нём и молча: банк промолчал —
  // карточка остаётся как была, подпись он всё равно сверит сам.
  const shell = useContext(ShellContext);
  const refreshKey = shell?.refreshKey ?? 0;
  const seenKey = useRef(refreshKey);
  const refresh = useRef<() => Promise<void>>(async () => undefined);
  refresh.current = async () => {
    const before = current;
    if (!before || (before.status !== "DRAFT" && before.status !== "AWAITING_SIGNATURE") || busy.current) return;
    let fresh: Document;
    try {
      fresh = await api.bank.getDocument(access, documentId);
    } catch (err) {
      fail(err);
      return;
    }
    if (busy.current || (fresh.status === before.status && fresh.fingerprint === before.fingerprint)) return;
    rememberDocument(fresh);
    if (fresh.fingerprint !== before.fingerprint) {
      void reloadAfterChange();
      return;
    }
    if (fresh.status !== "DRAFT" && fresh.status !== "AWAITING_SIGNATURE") {
      // ввод кода в этой карточке больше ни к чему: и поле, и окно «телефон» закрываются
      if (phase === "code") expectPhone(0);
      setChallenge(null);
      setSpent(false);
      setCode("");
      setPhase("idle");
      setNotice(null);
      setConfirmCancel(false);
    }
    setDoc({ status: "ready", value: fresh });
  };
  useEffect(() => {
    if (seenKey.current === refreshKey) return;
    seenKey.current = refreshKey;
    void refresh.current();
  }, [refreshKey]);

  const signError = useCallback(
    (err: unknown) => {
      if (fail(err)) return;
      const words = current ? docValues(current) : {};
      if (err instanceof ApiError) {
        const reason = String(err.details.reason ?? "");
        if (err.code === "SIGNATURE_INVALID") {
          const left = Number(err.details.attempts_left ?? 1);
          if (reason === "code_wrong" && left > 0) {
            setNotice({ tone: "danger", text: t("sign.errors.wrong_code", { ...words, attempts: String(err.details.attempts_left ?? 0) }) });
            setCode("");
            codeInput.current?.focus();
            return;
          }
          // последняя попытка не подошла: поле больше ничего не примет — сразу один путь, новый код
          const dead = SPENT_CODE[reason === "code_wrong" ? "attempts_exceeded" : reason];
          if (dead) {
            setSpent(true);
            expectPhone(0);
            setCode("");
            setNotice({ tone: reason === "attempts_exceeded" || reason === "code_wrong" ? "danger" : "warn", text: t(dead, words) });
            return;
          }
          if (reason === "fingerprint_changed") {
            setNotice({ tone: "warn", text: t("sign.errors.draft_changed") });
            void reloadAfterChange();
            return;
          }
        }
        if (err.code === "ALREADY_PROCESSED") {
          if (reason === "fingerprint_changed") {
            setNotice({ tone: "warn", text: t("sign.errors.draft_changed") });
            void reloadAfterChange();
            return;
          }
          expectPhone(0);
          void reloadAfterChange().then((now) => {
            const key = now ? ALREADY[now.status] : undefined;
            setNotice({ tone: "warn", text: key && now ? t(key, docValues(now)) : t("sign.errors.already_processed") });
          });
          return;
        }
      }
      // Банк или помощник не ответил: подпись повторно вслепую не шлём — предлагаем проверить статус.
      setNotice({ tone: "warn", text: t("sign.errors.bank_unavailable"), checkStatus: true });
    },
    [current, expectPhone, fail, reloadAfterChange],
  );

  async function requestCode() {
    if (busy.current || !current) return;
    busy.current = true;
    setNotice(null);
    if (narrow) {
      // на телефоне клавиатура открывается только по самому нажатию: поле появляется и получает курсор, не дожидаясь банка
      flushSync(() => {
        setSpent(false);
        setCode("");
        setPhase("requesting");
      });
      codeInput.current?.focus({ preventScroll: true });
    } else setPhase("requesting");
    try {
      const ch = await api.agent.confirmCode(signToken, documentId, current.fingerprint, newIdempotencyKey("code"));
      setChallenge(ch);
      setSpent(false);
      if (!narrow) setCode("");
      setPhase("code");
      expectPhone();
      onBankChanged?.();
      setDoc((prev) => (prev.status === "ready" ? { status: "ready", value: { ...prev.value, status: "AWAITING_SIGNATURE" } } : prev));
    } catch (err) {
      setPhase(challenge ? "code" : "idle");
      signError(err);
    } finally {
      busy.current = false;
    }
  }

  async function submitCode(e: FormEvent) {
    e.preventDefault();
    if (busy.current || !current || !challenge || !/^\d{4,8}$/.test(code)) return;
    busy.current = true;
    setNotice(null);
    setPhase("signing");
    try {
      const signed = await api.agent.confirmSign(
        signToken,
        documentId,
        { fingerprint: current.fingerprint, challenge_id: challenge.challenge_id, code },
        newIdempotencyKey("sign"),
      );
      setDoc({ status: "ready", value: signed });
      setJustSigned(true);
      expectPhone(0);
      setChallenge(null);
      setCode("");
      setPhase("idle");
      onBankChanged?.();
    } catch (err) {
      setPhase("code");
      signError(err);
    } finally {
      busy.current = false;
    }
  }

  async function cancelDocument() {
    if (busy.current || !current) return;
    busy.current = true;
    setNotice(null);
    try {
      const d = await api.bank.cancelDocument(access, documentId, newIdempotencyKey("cancel"));
      setJustCancelled(true);
      rememberDocument(d);
      setDoc({ status: "ready", value: d });
      setConfirmCancel(false);
      setChallenge(null);
      setPhase("idle");
      onBankChanged?.();
    } catch (err) {
      signError(err);
    } finally {
      busy.current = false;
    }
  }

  // ---------- Загрузка и ошибка: поля из ответа помощника не подставляем никогда ----------

  if (doc.status !== "ready") {
    return (
      <section className="sign-card" aria-busy={doc.status === "loading"}>
        <div className="sign-card__human" data-by="human">
          {doc.status === "loading" ? (
            <p role="status">{t("sign.card.loading")}</p>
          ) : (
            <div className="notice notice--danger" role="alert">
              <p>{t("sign.card.load_failed", { doc_number: documentNumber ?? documentId })}</p>
              <button type="button" className="button button--secondary" onClick={() => void loadDoc()}>
                {t("actions.retry")}
              </button>
            </div>
          )}
        </div>
      </section>
    );
  }

  const d = doc.value;
  const title = docTitle(d);
  const staleNote =
    staleAt !== null ? (
      <div className="notice notice--warn" role="status">
        <p>{t("sign.card.stale", { time: new Date(staleAt).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }) })}</p>
        <button type="button" className="button button--secondary" onClick={() => void loadDoc()}>
          {t("actions.retry")}
        </button>
      </div>
    ) : null;

  // Банк молчит, а документ ещё ждёт подписи: показываем, что знаем, но подписать по старому состоянию нельзя
  if (staleAt !== null && (d.status === "DRAFT" || d.status === "AWAITING_SIGNATURE")) {
    return (
      <section className="sign-card" aria-labelledby={titleId}>
        <div className="sign-card__human" data-by="human">
          <h3 id={titleId} className="sign-card__title">
            {title}
          </h3>
          {staleNote}
        </div>
      </section>
    );
  }

  // ---------- Отменён не здесь (поправкой, словами, в банке): в разговоре — одной строкой, чем заменён ----------

  if (inChat && d.status === "CANCELLED" && !justCancelled) {
    return <GoneRow doc={d} title={signedLine(d, title)} titleId={titleId} turns={shell?.turns ?? []} onAsk={onAsk} />;
  }

  // ---------- После подписи: строка платежа и путь документа ----------

  if (d.status !== "DRAFT" && d.status !== "AWAITING_SIGNATURE") {
    const duo = d.status === "EXECUTED" ? "check" : d.status === "REJECTED" ? "alert" : "document";
    const signedOn = signedAt(d);
    return (
      <section ref={card} className="sign-card sign-card--done" aria-labelledby={titleId} data-doc-status={d.status} data-in-chat={inChat ? "true" : undefined}>
        <div className="sign-card__receipt">
          <Duo name={duo} size={32} className="sign-card__art" />
          <div className="sign-card__receipt-text">
            <p className="sign-card__outcome" data-tone={OUTCOME_TONE[d.status]}>
              {t(`sign.outcome.${d.status}` as TextKey)}
            </p>
            <p className="sign-card__line" id={titleId}>
              {signedLine(d, title)}
            </p>
            {d.payee?.name ? (
              <p className="sign-card__receipt-payee">
                <BankText value={d.payee.name} />
              </p>
            ) : null}
          </div>
          <Link className="button button--secondary sign-card__passport" to={`/documents/${encodeURIComponent(d.id)}/passport`}>
            {t("actions.passport", docValues(d))}
          </Link>
        </div>
        {signedOn && session ? <Autograph name={session.client.short_name} at={signedOn} draw={justSigned} /> : null}
        {staleNote}
        {notice ? <NoticeLine notice={notice} onCheck={() => void loadDoc()} /> : null}
        <CertificateDownload doc={d} />
        <div className="sign-card__papers">
          <OrderPrint doc={d} />
          <IsoDownload doc={d} />
        </div>
        <DocumentPath
          doc={d}
          unknown={statusUnknown}
          onCheckNow={() => void loadDoc()}
          onWhyRejected={onAsk ? () => onAsk(t("sign.path.why_rejected_message", { ...docValues(d), doc_number: d.number })) : undefined}
        />
        {(d.status === "CANCELLED" || d.status === "EXPIRED") && onAsk ? (
          <button type="button" className="button button--secondary" onClick={() => onAsk(t("sign.card.prepare_again_message", { ...docValues(d), doc_number: d.number }))}>
            {t("sign.card.prepare_again")}
          </button>
        ) : null}
      </section>
    );
  }

  // ---------- Черновик: две половины ----------

  const allChecks: Check[] = checksValue?.checks ?? [];
  // «стоп» антимошенника показан отдельным блоком — в списке предупреждений его не повторяем
  const stopShown = Boolean(d.fraud_hold || checksValue?.fraud?.level === 2);
  const warnings = allChecks.filter(
    (c) => !(stopShown && c.code === "fraud_risk") && (c.result === "warning" || c.result === "failed" || (c.registry && c.registry.level !== "green")),
  );
  const quiet = allChecks.filter((c) => !warnings.includes(c) && !(stopShown && c.code === "fraud_risk"));
  // Пометка банка и проверка помощника об одном и том же («новый получатель») — один раз, словами проверки.
  const flags = (d.flags ?? []).filter((f) => hasText(`sign.flags.${f}`) && !warnings.some((c) => c.code === CHECK_OF_FLAG[f]));
  const warnCount = warnings.length + flags.length;
  const balanceAfter = checksValue?.facts?.find((f) => f.kind === "money" && /остан/i.test(f.label));
  // поля из файла счёта (docs/14): пометка «из счёта», неуверенные — выделены, человек смотрит сам
  const fromFile = new Set(checksValue?.file_fields ?? []);
  const unsure = new Set(checksValue?.uncertain_fields ?? []);
  const mark = (field: string) =>
    fromFile.has(field) ? (
      <span className="from-file" data-unsure={unsure.has(field) ? "true" : undefined}>
        {t(unsure.has(field) ? "sign.file.unsure" : "sign.file.from_file")}
      </span>
    ) : null;
  const by = BY_KEY[d.created_via ?? "agent"];
  const signBlocked = mismatch && !fpAck;
  const checksReady = (checks.status === "ready" && !checksStale) || checks.status === "none";
  // пауза антимошенника: пока банк держит документ, кнопка подписи недоступна (банк и сам не выдаст код)
  const fraud = checksValue?.fraud;
  const hold = d.fraud_hold;
  const held = Boolean(hold && !hold.can_sign);
  const canSign = !signBlocked && checksReady && phase === "idle" && !held;
  const payerIban = d.payer?.iban;
  const changed = changedFields(prevDoc.current, d);
  const passed = quiet.filter((c) => c.result === "passed");
  const unchecked = quiet.filter((c) => c.result !== "passed");

  // «Похоже на обман» до ответа человека — первым и без документа: сначала тревога, потом реквизиты (круг 1, п. 5–6)
  const stopFirst = stopShown && !hold?.acknowledged_at;
  const stopBlock = stopShown ? (
    <FraudStop
      fraud={fraud ?? { level: 2, signals: [], pause_s: hold?.pause_s ?? 60 }}
      hold={hold}
      payment={isPayment(d)}
      words={docValues(d)}
      payee={d.payee?.name ?? null}
      amount={d.amount ? formatMoney(d.total_debit ?? d.amount, d.currency ?? undefined) : null}
      onCancel={() => setConfirmCancel(true)}
      onAnswer={async (answer) => {
        try {
          const next = await api.agent.confirmFraudAck(signToken, documentId, answer, newIdempotencyKey("fraud"));
          setDoc({ status: "ready", value: next });
        } catch (err) {
          signError(err);
        }
      }}
      onReleased={() => void loadDoc()}
    />
  ) : null;
  const cancelDialog = confirmCancel ? (
    <div ref={asked} className="confirm" role="alertdialog" aria-labelledby={`${titleId}-cancel`}>
      <p className="confirm__title" id={`${titleId}-cancel`}>
        {t("sign.result.cancel_confirm_title", docValues(d))}
      </p>
      <p>{t("sign.result.cancel_confirm_text", { ...docValues(d), doc_number: d.number })}</p>
      <div className="sign-card__secondary">
        <button type="button" className="button button--primary button--danger" onClick={() => void cancelDocument()}>
          {t("sign.result.cancel_confirm_yes", docValues(d))}
        </button>
        <button type="button" className="button button--text" onClick={() => setConfirmCancel(false)}>
          {t("sign.result.cancel_confirm_no")}
        </button>
      </div>
    </div>
  ) : null;

  const actions = (
    <div className={narrow ? "sign-card__actions sign-card__sticky" : "sign-card__actions"}>
      {d.total_debit ? (
        <p className="sign-card__sticky-sum">
          <span>{t("sign.card.debit")}</span>
          <Money amount={d.total_debit} currency={d.currency ?? undefined} />
        </p>
      ) : null}
      <button
        type="button"
        className="button button--sign button--wide"
        disabled={!canSign}
        aria-busy={phase === "requesting"}
        onClick={() => void requestCode()}
      >
        {phase === "requesting" ? t("sign.card.requesting_code") : signLabel(d)}
      </button>
      <div className="sign-card__secondary">
        {onPrefill ? (
          <button type="button" className="button button--secondary" onClick={() => onPrefill(t("sign.card.edit_prefill", { ...docValues(d), doc_number: d.number }))}>
            {t("actions.edit")}
          </button>
        ) : null}
        <button type="button" className="button button--text button--danger" onClick={() => setConfirmCancel(true)}>
          {t("actions.cancel_doc", docValues(d))}
        </button>
      </div>
      <p className="sign-card__muted">{t("sign.card.code_will_come")}</p>
    </div>
  );

  // документ без суммы (справка, напоминание) называет себя заголовком: номер вниз уходит только у платежа
  const refBelow = narrow && Boolean(inChat) && Boolean(d.total_debit || isPayment(d));

  /** Что подписывает человек: поля, проверки, отпечаток. Одно и то же в карточке и в листе «Все реквизиты». */
  const prepared = (full: boolean) => (
    <>
          {flags.length || warnings.length ? (
            <div className="sign-card__warnings" role="group" aria-label={t("sign.warnings_title")}>
              <h4 className="answer__section-title">{t("sign.warnings_title")}</h4>
              <ul>
                {flags.map((f) => (
                  <li key={f} className="check check--wide" data-check="warning">
                    {t(`sign.flags.${f}` as Parameters<typeof t>[0])}
                  </li>
                ))}
              </ul>
              <ChecksList checks={warnings} title={t("sign.card.checks_title")} />
            </div>
          ) : null}

          {checksValue?.attachment_id ? <InvoiceFile attachmentId={checksValue.attachment_id} /> : null}
          <BatchRows doc={d} rows={checksStale ? [] : checksValue?.rows} />
          <dl className="fields">
            {d.payee?.name && !OWN_MOVES.has(d.type ?? "") ? (
              <div className="fields__row fields__row--main" data-unsure={unsure.has("payee_name") ? "true" : undefined}>
                <dt>
                  {t("sign.fields.recipient")} {mark("payee_name")}
                </dt>
                <dd>
                  <BankText value={d.payee.name} />
                  {/* контрольные цифры счёта — рядом с последними: у своего счёта последние такие же, и «•• 0001» было бы у обеих сторон */}
                  {!full && d.payee.iban ? <span className="sign-card__acc num"> {`${d.payee.iban.slice(0, 4)} ${shortIban(d.payee.iban)}`}</span> : null}
                </dd>
              </div>
            ) : null}
            <DocDetailRows doc={d} />
            {full && d.payee?.name && OWN_MOVES.has(d.type ?? "") ? (
              <div className="fields__row">
                <dt>{t("sign.details.own_holder")}</dt>
                <dd>
                  <BankText value={d.payee.name} />
                </dd>
              </div>
            ) : null}
            {d.payee?.unp ? (
              <div className="fields__row">
                <dt>{t("sign.fields.recipient_unp")}</dt>
                <dd className="num">{d.payee.unp}</dd>
              </div>
            ) : null}
            {d.payee?.iban ? (
              <div
                className="fields__row"
                data-key="payee_iban"
                data-changed={changed.includes("sign.fields.recipient_account") ? "true" : undefined}
                data-unsure={unsure.has("iban") ? "true" : undefined}
              >
                <dt>
                  {t("sign.fields.recipient_account")} {mark("iban")}
                </dt>
                <dd className="iban">{formatIban(d.payee.iban)}</dd>
              </div>
            ) : null}
            {d.payee?.bank_name ? (
              <div className="fields__row">
                <dt>{t("sign.fields.recipient_bank")}</dt>
                <dd>
                  <BankText value={d.payee.bank_name} />
                </dd>
              </div>
            ) : null}
            {d.payee?.bic ? (
              <div className="fields__row">
                <dt>{t("sign.fields.recipient_bic")}</dt>
                <dd className="num">{d.payee.bic}</dd>
              </div>
            ) : null}
            {d.amount ? (
              <div
                className="fields__row"
                data-key="amount"
                data-changed={changed.includes("sign.fields.amount") ? "true" : undefined}
                data-unsure={unsure.has("amount") ? "true" : undefined}
              >
                <dt>
                  {t("sign.fields.amount")} {mark("amount")}
                </dt>
                <dd>
                  <Money amount={d.amount} currency={d.currency ?? undefined} />
                </dd>
              </div>
            ) : null}
            {/* у заявки без суммы «комиссия 0,00» читалась как «бесплатно» (круг 2, п. 84): её цена — строкой выше */}
            {d.fee && (d.amount || !isZero(d.fee)) ? (
              <div className="fields__row">
                <dt>{t("sign.fields.fee")}</dt>
                <dd>
                  <Money amount={d.fee} currency={d.currency ?? undefined} />
                </dd>
              </div>
            ) : null}
            {payerIban ? (
              <div className="fields__row">
                <dt>{t("sign.fields.payer_account")}</dt>
                <dd className="iban">{formatIban(payerIban)}</dd>
              </div>
            ) : null}
            {full && balanceAfter ? (
              <div className="fields__row">
                <dt>{t("sign.fields.balance_after")}</dt>
                <dd className="num">
                  {balanceAfter.value}
                  {balanceAfter.unit ? ` ${balanceAfter.unit}` : ""}
                </dd>
              </div>
            ) : null}
            {d.fields?.purpose ? (
              <div className="fields__row fields__row--wide" data-unsure={unsure.has("purpose") ? "true" : undefined}>
                <dt>
                  {t("sign.fields.purpose")} {mark("purpose")}
                </dt>
                <dd>
                  <BankText value={d.fields.purpose} />
                </dd>
              </div>
            ) : null}
            {d.fields?.purpose_code ? (
              <div className="fields__row" data-key="purpose_code">
                <dt>{t("sign.fields.purpose_code")}</dt>
                <dd className="num">
                  {d.fields.purpose_code} <BankText value={String(d.details?.purpose_code_title ?? "")} />
                </dd>
              </div>
            ) : null}
          </dl>
          {compact && !full ? (
            <div className="sign-card__more">
              <button type="button" className="button button--text sign-card__all-fields" onClick={() => setAllFields(true)}>
                {t("sign.card.all_fields")}
                <Icon name="chevron-down" size={16} />
              </button>
              {refBelow ? (
                <span className="sign-card__ref">
                  <span className="num">№ {d.number}</span>
                  <StatusBadge status={d.status} />
                </span>
              ) : null}
            </div>
          ) : null}

          {checks.status === "loading" ? <p className="sign-card__muted">{t("sign.card.checks_loading")}</p> : null}
          {checksStale ? <p className="sign-card__muted" role="status">{t("sign.card.checks_stale")}</p> : null}
          {checks.status === "none" && d.created_via !== "agent" ? (
            <p className="check check--wide" data-check="not_checked">
              {t("sign.card.checks_none")}
            </p>
          ) : null}
          {checks.status === "error" ? (
            <div className="notice notice--warn">
              <p>{t("sign.card.checks_loading")}</p>
              <button type="button" className="button button--secondary" onClick={() => void loadChecks()}>
                {t("actions.retry")}
              </button>
            </div>
          ) : null}
          {checksReady && unchecked.length ? <ChecksList checks={unchecked} title={t("sign.card.checks_title")} /> : null}
          {checksReady && passed.length ? (
            showPassed ? (
              <ChecksList checks={passed} title={t("sign.card.checks_title")} />
            ) : (
              <button type="button" className="sign-card__passed" aria-expanded={false} onClick={() => setShowPassed(true)}>
                <span className="check__mark" data-check="passed" aria-hidden="true">
                  <Icon name="check" size={14} />
                </span>
                {t("sign.card.passed_more", { count: String(passed.length) })}
                <Icon name="chevron-down" size={14} />
              </button>
            )
          ) : null}

          <p className="sign-card__fingerprint" title={t("sign.fingerprint_hint")}>
            {t("sign.card.fingerprint_line", { fingerprint: d.fingerprint_short ?? d.fingerprint.slice(0, 12) })}
          </p>
          <div className="sign-card__papers">
            <OrderPrint doc={d} />
            <IsoDownload doc={d} />
          </div>
    </>
  );

  return (
    <section className="sign-card" aria-labelledby={titleId} data-doc-status={d.status} data-in-chat={inChat ? "true" : undefined} data-compact={compact ? "true" : undefined} data-stop-first={stopFirst ? "true" : undefined} data-confirm={confirmCancel ? "true" : undefined} data-ref={refBelow ? "below" : undefined}>
      {mismatch && !fpAck ? (
        <div className="sign-card__alert notice notice--warn" role="alert">
          <p>{t("sign.card.fingerprint_mismatch")}</p>
          <button type="button" className="button button--secondary" onClick={() => setFpAck(true)}>
            {t("sign.card.fingerprint_seen")}
          </button>
        </div>
      ) : null}


      {changed.length ? (
        <div className="sign-card__alert notice notice--warn" role="status">
          <p>{t("sign.card.changed", { fields: changed.map((c) => t(c)).join(", ") })}</p>
        </div>
      ) : null}

      {stopFirst ? (
        <>
          {stopBlock}
          {cancelDialog}
        </>
      ) : null}

      <div className="sign-card__halves" hidden={stopFirst}>
        <header className="sign-card__head">
          <Duo name={isPayment(d) ? "document" : "shield"} size={32} className="sign-card__art" />
          <div className="sign-card__what">
            <h3 className="sign-card__title" id={titleId}>
              {compact ? title : t("sign.card.dated", { title, date: formatDate(d.created_at) })}
            </h3>
            <div className="sign-card__top">
              <StatusBadge status={d.status} />
              {compact ? <span className="sign-card__date num">{formatDate(d.created_at)}</span> : null}
              <span className="sign-card__by">{t("sign.card.prepared_title", { who: t(by) })}</span>
            </div>
          </div>
          <div className="sign-card__sum" data-by="human">
            {d.total_debit || isPayment(d) ? (
              <>
                <p className="sign-card__debit-label">{t("sign.card.debit")}</p>
                <p className="sign-card__total">{d.total_debit ? <BigMoney amount={d.total_debit} currency={d.currency ?? undefined} /> : "—"}</p>
                {payerIban ? (
                  <p className="sign-card__muted" data-part="from">
                    {t("sign.card.debit_from", { account: shortIban(payerIban) })}
                  </p>
                ) : null}
                {d.amount && !isZero(d.fee) ? (
                  // те же числа, что в тексте помощника: «Сумма 228,50 + комиссия банка 1,20» (docs/19, пункт 2)
                  <p className="sign-card__muted" data-part="breakdown">
                    {t("sign.card.debit_breakdown", { amount: formatMoney(d.amount), fee: formatMoney(d.fee ?? "0.00", d.currency ?? undefined) })}
                  </p>
                ) : (
                  <p className="sign-card__muted" data-part="source">
                    {t("sign.card.debit_source")}
                  </p>
                )}
              </>
            ) : mainMoney(d) ? (
              // суммы нет, но есть плата (справка): деньги спишутся — плата и стоит главным числом
              <>
                <p className="sign-card__debit-label">{t("sign.card.fee_debit")}</p>
                <p className="sign-card__total">
                  <BigMoney amount={mainMoney(d)!.amount} currency={d.currency ?? undefined} />
                </p>
              </>
            ) : (
              // документ денег не двигает (напоминание, заявка без платы) — так и говорим, без прочерка вместо суммы
              <p className="sign-card__debit-label">{t("sign.card.no_debit")}</p>
            )}
            {balanceAfter ? (
              <p className="sign-card__after">
                {t("sign.fields.balance_after")}:{" "}
                <span className="amount">
                  {balanceAfter.value}
                  {balanceAfter.unit ? ` ${balanceAfter.unit}` : ""}
                </span>
              </p>
            ) : null}
          </div>
        </header>

        <div className="sign-card__prepared" data-by={d.created_via === "web" ? "human" : "agent"} data-created={d.created_via ?? "agent"}>
          {prepared(false)}
        </div>
        {narrow && allFields ? (
          <Sheet title={t("sign.card.all_fields")} onClose={() => setAllFields(false)}>
            <div className="sheet__fields">
              {prepared(true)}
            </div>
          </Sheet>
        ) : null}

        <div className="sign-card__human" data-by="human" role="group" aria-label={t("sign.card.human_title")}>
          {warnCount ? (
            <p className="sign-card__warn-count" data-check="warning">
              {warningsText(warnCount)}
            </p>
          ) : null}

          {!coding && phase !== "signing" ? (
            narrow || confirmCancel ? null : actions
          ) : (
            <form ref={codeForm} className="code-entry" onSubmit={(e) => void submitCode(e)}>
              {spent ? (
                <>
                  {notice ? <NoticeLine notice={notice} onCheck={() => void reloadAfterChange()} /> : null}
                  <button type="button" className="button button--sign button--wide" onClick={() => void requestCode()}>
                    {t("sign.card.new_code")}
                  </button>
                </>
              ) : (
                <>
                  <label htmlFor={codeId} className="code-entry__label">
                    {t("sign.code_step.label")}
                  </label>
                  <CodeCells id={codeId} inputRef={codeInput} value={code} invalid={notice?.tone === "danger"} disabled={phase === "signing"} onChange={setCode} />
                  {notice ? <NoticeLine notice={notice} onCheck={() => void reloadAfterChange()} /> : null}
                  {phase === "requesting" ? (
                    <p className="sign-card__muted" role="status">
                      {t("sign.card.requesting_code")}
                    </p>
                  ) : null}
                  {challenge?.delivered_to === "telegram" ? <p className="sign-card__muted">{t("sign.card.code_in_telegram")}</p> : null}
                  {challenge && phase !== "requesting" ? <p className="sign-card__muted">{t("sign.card.code_expires", { time: formatTime(challenge.expires_at) })}</p> : null}
                  <button type="submit" className="button button--sign button--wide" disabled={phase !== "code" || code.length < 4} aria-busy={phase === "signing"}>
                    {phase === "signing" ? t("sign.card.signing") : signLabel(d)}
                  </button>
                </>
              )}
              <div className="sign-card__secondary">
                {spent ? null : (
                  <button type="button" className="button button--text" disabled={phase !== "code"} onClick={() => void requestCode()}>
                    {t("sign.code_step.resend")}
                  </button>
                )}
                <button
                  type="button"
                  className="button button--text"
                  disabled={phase !== "code"}
                  onClick={() => {
                    setPhase("idle");
                    expectPhone(0);
                    setChallenge(null);
                    setSpent(false);
                    setCode("");
                    setNotice(null);
                  }}
                >
                  {t("sign.card.cancel_signing", docValues(d))}
                </button>
              </div>
            </form>
          )}

          {notice && !spent && !coding && phase !== "signing" ? <NoticeLine notice={notice} onCheck={() => void reloadAfterChange()} /> : null}

          {stopFirst || (narrow && phase === "idle") ? null : cancelDialog}
        </div>
      </div>
      {stopShown && !stopFirst ? stopBlock : null}
      {!stopFirst && narrow && phase === "idle" ? (confirmCancel ? <div className="sign-card__actions sign-card__sticky">{cancelDialog}</div> : actions) : null}
    </section>
  );
}

/** «Перед подписью: 1 предупреждение / 2 предупреждения / 5 предупреждений» — склонение по числу. */
export function warningsText(count: number): string {
  const n10 = count % 10;
  const n100 = count % 100;
  const form = n10 === 1 && n100 !== 11 ? "one" : n10 >= 2 && n10 <= 4 && (n100 < 12 || n100 > 14) ? "few" : "many";
  return t(`sign.card.warnings_${form}`, { count: String(count) });
}

const CHANGE_KEYS = [
  ["sign.fields.recipient", (x: Document) => x.payee?.name],
  ["sign.fields.recipient_account", (x: Document) => x.payee?.iban],
  ["sign.fields.amount", (x: Document) => x.amount],
  ["sign.fields.fee", (x: Document) => x.fee],
  ["sign.fields.purpose", (x: Document) => x.fields?.purpose],
] as const;

/** Какие подписываемые поля изменились с прошлого показа — ключи подписей полей. */
export function changedFields(before: Document | null, after: Document): (typeof CHANGE_KEYS)[number][0][] {
  if (!before || before.id !== after.id || before.fingerprint === after.fingerprint) return [];
  return CHANGE_KEYS.filter(([, get]) => (get(before) ?? "") !== (get(after) ?? "")).map(([key]) => key);
}

function NoticeLine({ notice, onCheck }: { notice: Notice; onCheck: () => void }) {
  return (
    <div className={`notice notice--${notice.tone}`} role="alert">
      <p>{notice.text}</p>
      {notice.checkStatus ? (
        <button type="button" className="button button--secondary" onClick={onCheck}>
          {t("actions.check_status")}
        </button>
      ) : null}
    </div>
  );
}

/** Файл счёта, по которому подготовлен документ: миниатюра снимка или значок PDF; нажатие открывает файл целиком. */
function InvoiceFile({ attachmentId }: { attachmentId: string }) {
  const { api, session } = useSession();
  const token = session?.access_token ?? "";
  const [file, setFile] = useState<{ url: string; kind: "pdf" | "image" | "sheet"; ext: string } | null>(null);
  useEffect(() => {
    if (!token || typeof URL.createObjectURL !== "function") return;
    let alive = true;
    let made: string | null = null;
    api.agent
      .getAttachment(token, attachmentId)
      .then((blob) => {
        if (!alive) return;
        made = URL.createObjectURL(blob);
        const kind = blob.type.startsWith("image/") ? "image" : blob.type === "application/pdf" ? "pdf" : "sheet";
        setFile({ url: made, kind, ext: blob.type.startsWith("text/csv") ? "csv" : "xlsx" });
      })
      .catch(() => setFile(null)); // файл не получить — карточка без миниатюры, поля и пометки остаются
    return () => {
      alive = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [api, token, attachmentId]);
  if (!file) return null;
  if (file.kind === "sheet")
    // таблица не открывается страницей, а сохраняется: её содержимое — чужие данные
    return (
      <a className="sign-file" href={file.url} download={`${t("sign.file.sheet_name")}.${file.ext}`}>
        <span className="sign-file__icon" aria-hidden="true">
          <Icon name="table" size={20} />
        </span>
        <span>{t("sign.file.open_sheet")}</span>
      </a>
    );
  return (
    <a className="sign-file" href={file.url} target="_blank" rel="noreferrer">
      {file.kind === "pdf" ? (
        <span className="sign-file__icon" aria-hidden="true">
          <Icon name="statement" size={20} />
        </span>
      ) : (
        <img className="sign-file__thumb" src={file.url} alt="" />
      )}
      <span>{t("sign.file.open")}</span>
    </a>
  );
}
