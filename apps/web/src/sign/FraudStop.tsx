import { useEffect, useId, useRef, useState } from "react";
import type { FraudAssessment } from "../contracts/agent_response";
import type { FraudHold } from "../contracts/bank";
import { t } from "../texts";
import { BankText } from "../components/BankText";
import { assistantName, useFace } from "../v4/face";
import { Paper, PaperAmount, PaperHead } from "../v7/Paper";
import { StopStamp } from "../v7/marks";
import { PenMark } from "./Leaf";

/** Что сделать прямо сейчас — крупно, по признаку: звонок, просьба о коде, подменённый счёт, спешка. */
function orderOf(codes: string[]): "hang_up" | "code" | "supplier" | "wait" {
  if (codes.includes("safe_account") || codes.includes("authority")) return "hang_up";
  if (codes.includes("code_request")) return "code";
  if (codes.includes("iban_changed")) return "supplier";
  return "wait";
}

const FIRST_SIGNALS = 2;

/**
 * Антимошенник, уровень 2 «стоп» (docs/15-standout.md, раздел 5). Помощник не запрещает — решает человек, — но
 * черновик на паузе в самом банке: пока человек не ответит на вопрос и не выждет паузу, банк не выдаёт код подписи.
 * Главная кнопка здесь — «Отменить платёж»; «Всё равно продолжить» — тихая. Тон спокойный, без обвинений.
 * Вид: стол красный, лист гаснет и стоит со штампом; сверху — что делать прямо сейчас. Ответил — остаётся строка с паузой.
 */
export function FraudStop({
  fraud,
  hold,
  payment,
  words,
  number,
  title,
  time,
  payee,
  purpose,
  amount,
  currency,
  confirming = false,
  onCallHuman,
  onCancel,
  onAnswer,
  onReleased,
}: {
  fraud: FraudAssessment;
  hold: FraudHold | null | undefined;
  payment: boolean;
  /** Слова вида документа: «Отменить заявку», а не «Отменить платёж». */
  words: Record<string, string>;
  number: string;
  title: string;
  time?: string | null;
  /** Кому и сколько — крупно, сразу под заголовком (круг 2: это было серой сноской внизу). */
  payee?: string | null;
  /** За что — на листе компьютера: там между суммой и штампом есть место. */
  purpose?: string | null;
  amount?: string | null;
  currency?: string;
  /** Открыт вопрос «Отменить?»: свои кнопки убраны, на их месте — ответы на него. */
  confirming?: boolean;
  /** Позвать сотрудника банка — вторая кнопка. */
  onCallHuman?: () => void;
  onCancel: () => void;
  onAnswer: (answer: "nobody" | "someone") => Promise<void>;
  onReleased: () => void;
}) {
  const face = useFace();
  const [allSignals, setAllSignals] = useState(false);
  const titleId = useId();
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const acknowledged = Boolean(hold?.acknowledged_at);
  const left = useCountdown(acknowledged ? (hold?.seconds_left ?? 0) : null, onReleased);
  const minutes = Math.floor(left / 60);
  const clock = `${minutes}:${String(left % 60).padStart(2, "0")}`;

  // вопрос и ответы видны целиком: на телефоне последний ответ иначе уходил под поле ввода
  const question = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!asking) return;
    const timer = setTimeout(() => question.current?.scrollIntoView?.({ block: "nearest" }), 60);
    return () => clearTimeout(timer);
  }, [asking]);

  async function answer(value: "nobody" | "someone") {
    setBusy(true);
    try {
      await onAnswer(value);
      setAsking(false);
    } finally {
      setBusy(false);
    }
  }

  const signals = fraud.signals ?? [];
  const codes = signals.map((x) => x.code);
  const shown = allSignals ? signals : signals.slice(0, FIRST_SIGNALS);
  const order = t(`v7_sign.stop_orders.${orderOf(codes)}`);
  // совет начинается с того же приказа («Положите трубку и позвоните…») — второй раз его не повторяем
  const advice = fraud.advice?.startsWith(order) ? fraud.advice.slice(order.length).trim() : fraud.advice;
  const acts = !acknowledged && !confirming;

  if (acknowledged)
    return (
      <section className="fraud-stop leaf" role="alert" aria-labelledby={titleId} data-acknowledged="true">
        <h4 className="fraud-stop__title" id={titleId}>
          {t(payment ? "sign.fraud.title" : "sign.fraud.title_card")}
        </h4>
        <p className="fraud-stop__pause" role="status" aria-live="polite">
          {left > 0 ? t("sign.fraud.pause_left", { time: clock }) : t("sign.fraud.pause_over")}
        </p>
        {hold?.answer === "someone" ? <p className="fraud-stop__advice">{t("sign.fraud.someone_advice")}</p> : fraud.advice ? <p className="fraud-stop__advice">{fraud.advice}</p> : null}
        <ul className="fraud-stop__signals" aria-label={t("sign.fraud.signals")}>
          {signals.map((s) => (
            <li key={s.code}>{s.text}</li>
          ))}
        </ul>
        <details className="fraud-stop__more">
          <summary>{t("sign.fraud.more")}</summary>
          <p className="fraud-stop__note">{t("sign.fraud.note", { pause: String(hold?.pause_s ?? fraud.pause_s ?? 60) })}</p>
        </details>
      </section>
    );

  return (
    <section className="fraud-stop" role="alert" aria-labelledby={titleId} data-asking={acts && asking ? "true" : undefined}>
      {/* до кнопки — только кто остановил, что делать и почему (не больше пяти строк); лист, совет и признаки — под ней */}
      <div className="fraud-stop__say">
        <p className="fraud-stop__who">
          <PenMark size={24} />
          <span>{t("v7_sign.stopped", { ...words, doc_number: number })}</span>
        </p>
        {/* приказ и совет — одной фразой: «Положите трубку и позвоните в банк по номеру на карте.» */}
        <p className="fraud-stop__todo">
          <span className="fraud-stop__order">{order}</span>
          {advice ? <> <span className="fraud-stop__call">{advice}</span></> : null}
        </p>
      </div>

      {acts && !asking ? (
        <div className="fraud-stop__actions">
          <button type="button" className="button button--primary button--danger" onClick={onCancel}>
            {t("actions.cancel_doc", words)}
          </button>
          {onCallHuman ? (
            <button type="button" className="button button--secondary" onClick={onCallHuman}>
              {t("v7_sign.call_human")}
            </button>
          ) : null}
        </div>
      ) : null}

      {acts && asking ? (
        <div ref={question} className="fraud-stop__question" role="group" aria-label={t("sign.fraud.question")}>
          <p className="fraud-stop__question-text">{t("sign.fraud.question")}</p>
          <div className="fraud-stop__actions">
            <button type="button" className="button button--primary button--danger" onClick={onCancel}>
              {t("actions.cancel_doc", words)}
            </button>
            <button type="button" className="button button--secondary" disabled={busy} onClick={() => void answer("someone")}>
              {t("sign.fraud.answer_someone")}
            </button>
            <button type="button" className="button button--secondary" disabled={busy} onClick={() => void answer("nobody")}>
              {t("sign.fraud.answer_nobody")}
            </button>
          </div>
        </div>
      ) : null}

      <Paper plain state="stopped" className="fraud-stop__paper">
        <PaperHead as="p" title={title} seed={number} />
        <div className="fraud-stop__doc">
          {amount ? <PaperAmount amount={amount} currency={currency} /> : null}
          {payee ? (
            <p className="lf-name fraud-stop__payee">
              <BankText value={payee} />
            </p>
          ) : null}
          {purpose ? (
            <p className="fraud-stop__purpose">
              <BankText value={purpose} />
              <span className="fraud-stop__from">{t("v7_sign.purpose_past")}</span>
            </p>
          ) : null}
        </div>
        <StopStamp word={t("v7_sign.stop_stamp")} line={[time, assistantName(face.id)].filter(Boolean).join(" · ")} />
      </Paper>

      <div className="fraud-stop__info">
        <h4 className="fraud-stop__title" id={titleId}>
          {t(payment ? "sign.fraud.title" : "sign.fraud.title_card")}
        </h4>
        {codes.includes("safe_account") ? <p className="fraud-stop__lead">{t("v7_sign.bank_never")}</p> : fraud.scheme ? <p className="fraud-stop__lead">{fraud.scheme}</p> : null}
        <ul className="fraud-stop__signals" aria-label={t("sign.fraud.signals")}>
          {shown.map((s) => (
            <li key={s.code}>{s.text}</li>
          ))}
        </ul>
        {signals.length > shown.length ? (
          <button type="button" className="fraud-stop__all" onClick={() => setAllSignals(true)}>
            {t("v7_sign.more_signals", { count: String(signals.length - shown.length) })}
          </button>
        ) : null}
      </div>
      {acts && !asking ? (
        <button type="button" className="button button--text fraud-stop__continue" onClick={() => setAsking(true)}>
          {t("sign.fraud.continue")}
        </button>
      ) : null}
      {/* учебные оговорки — под значком «?», а не текстом на карточке (docs/17, шаг 5) */}
      <details className="fraud-stop__more">
        <summary>{t("sign.fraud.more")}</summary>
        <p className="fraud-stop__note">{t("sign.fraud.note", { pause: String(hold?.pause_s ?? fraud.pause_s ?? 60) })}</p>
      </details>
    </section>
  );
}

/** Обратный отсчёт от числа банка: секунды тикают на экране, а по нулю карточка перечитывает документ у банка. */
function useCountdown(from: number | null, onZero: () => void): number {
  const [left, setLeft] = useState(from ?? 0);
  useEffect(() => {
    if (from === null) return;
    setLeft(from);
    if (from <= 0) return;
    const started = Date.now();
    const timer = setInterval(() => {
      const rest = Math.max(0, from - Math.floor((Date.now() - started) / 1000));
      setLeft(rest);
      if (rest <= 0) {
        clearInterval(timer);
        onZero();
      }
    }, 250);
    return () => clearInterval(timer);
  }, [from, onZero]);
  return left;
}
