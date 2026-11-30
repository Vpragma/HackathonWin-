import { useEffect, useId, useRef, useState } from "react";
import type { FraudAssessment } from "../contracts/agent_response";
import type { FraudHold } from "../contracts/bank";
import { t } from "../texts";
import { Art } from "../v4/Art";

/**
 * Антимошенник, уровень 2 «стоп» (docs/15-standout.md, раздел 5). Помощник не запрещает — решает человек, — но
 * черновик на паузе в самом банке: пока человек не ответит на вопрос и не выждет паузу, банк не выдаёт код подписи.
 * Главная кнопка здесь — «Отменить платёж»; «Всё равно продолжить» — тихая. Тон спокойный, без обвинений.
 */
export function FraudStop({
  fraud,
  hold,
  payment,
  words,
  payee,
  amount,
  onCancel,
  onAnswer,
  onReleased,
}: {
  fraud: FraudAssessment;
  hold: FraudHold | null | undefined;
  payment: boolean;
  /** Слова вида документа: «Отменить заявку», а не «Отменить платёж». */
  words: Record<string, string>;
  /** Кому и сколько — крупно, сразу под заголовком (круг 2: это было серой сноской внизу). */
  payee?: string | null;
  amount?: string | null;
  onCancel: () => void;
  onAnswer: (answer: "nobody" | "someone") => Promise<void>;
  onReleased: () => void;
}) {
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

  return (
    <section className="fraud-stop" role="alert" aria-labelledby={titleId} data-acknowledged={acknowledged ? "true" : undefined}>
      <Art name="shield-stop" size={72} className="fraud-stop__art" />
      <div className="fraud-stop__head">
        <h4 className="fraud-stop__title" id={titleId}>
          {t(payment ? "sign.fraud.title" : "sign.fraud.title_card")}
        </h4>
        {payee || amount ? (
          <p className="fraud-stop__who">
            {amount ? <span className="fraud-stop__amount num">{amount}</span> : null}
            {amount && payee ? <span className="fraud-stop__sep"> · </span> : null}
            {payee ? <span className="fraud-stop__payee">{payee}</span> : null}
          </p>
        ) : null}
      </div>
      {fraud.advice ? <p className="fraud-stop__advice">{fraud.advice}</p> : null}
      {hold?.answer === "someone" ? <p className="fraud-stop__advice">{t("sign.fraud.someone_advice")}</p> : null}
      <ul className="fraud-stop__signals" aria-label={t("sign.fraud.signals")}>
        {(fraud.signals ?? []).map((s) => (
          <li key={s.code}>{s.text}</li>
        ))}
      </ul>
      {!acknowledged && !asking ? (
        <div className="fraud-stop__actions">
          <button type="button" className="button button--primary button--danger" onClick={onCancel}>
            {t("actions.cancel_doc", words)}
          </button>
          <button type="button" className="button button--secondary fraud-stop__continue" onClick={() => setAsking(true)}>
            {t("sign.fraud.continue")}
          </button>
        </div>
      ) : null}

      {!acknowledged && asking ? (
        <div ref={question} className="fraud-stop__question" role="group" aria-label={t("sign.fraud.question")}>
          <p className="fraud-stop__question-text">{t("sign.fraud.question")}</p>
          <div className="fraud-stop__actions">
            <button type="button" className="button button--secondary" disabled={busy} onClick={() => void answer("someone")}>
              {t("sign.fraud.answer_someone")}
            </button>
            <button type="button" className="button button--secondary" disabled={busy} onClick={() => void answer("nobody")}>
              {t("sign.fraud.answer_nobody")}
            </button>
            <button type="button" className="button button--primary button--danger" onClick={onCancel}>
              {t("actions.cancel_doc", words)}
            </button>
          </div>
        </div>
      ) : null}

      {acknowledged ? (
        <p className="fraud-stop__pause" role="status" aria-live="polite">
          {left > 0 ? t("sign.fraud.pause_left", { time: clock }) : t("sign.fraud.pause_over")}
        </p>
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
