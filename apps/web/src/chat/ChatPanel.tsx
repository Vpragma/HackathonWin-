import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import type { AgentResponse } from "../contracts/agent_response";
import { useSession } from "../session/SessionProvider";
import { t, tList } from "../texts";
import { TurnView } from "./TurnView";
import { useChat } from "./useChat";

const MAX_LEN = 4000;

/**
 * Область помощника (work/DESIGN.md, 6.28): только разговор — колонка по центру, поле ввода закреплено внизу.
 * Подписать здесь можно только в карточке подписи — кнопкой и кодом; текст в чате ничего не подписывает.
 */
export function ChatPanel({ onBankChanged, suggestions }: { onBankChanged: () => void; suggestions?: string[] }) {
  const { api, session, expire } = useSession();
  const inputId = useId();
  const input = useRef<HTMLTextAreaElement>(null);
  const feed = useRef<HTMLDivElement>(null);
  const [text, setText] = useState("");
  const [tooLong, setTooLong] = useState(false);

  // Любой ответ мог поменять банк (черновик, отмена): данные колонки банка перечитываются.
  const onAnswer = useCallback((_answer: AgentResponse) => onBankChanged(), [onBankChanged]);

  const { turns, busy, send } = useChat({
    agent: api.agent,
    accessToken: session?.access_token ?? "",
    onUnauthorized: expire,
    onAnswer,
  });

  // Новая реплика — видна без прокрутки руками.
  useEffect(() => {
    const el = feed.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [turns.length]);

  function submit(e: FormEvent) {
    e.preventDefault();
    const message = text.trim();
    if (!message || busy) return;
    if (message.length > MAX_LEN) {
      setTooLong(true);
      return;
    }
    setTooLong(false);
    setText("");
    void send(message);
  }

  const prefill = useCallback((value: string) => {
    setText(value);
    queueMicrotask(() => {
      const el = input.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(value.length, value.length);
    });
  }, []);

  // Легенда линий — только под первым маршрутом с воротами подписи (6.29).
  const legendAt = turns.findIndex((x) => Boolean(x.answer?.pending_action));
  // Помощник отключён банком (6.20): разговор виден, поле ввода неактивно, банк работает как обычно.
  const disabled = turns.length > 0 && turns[turns.length - 1].answer?.refusal?.code === "assistant_disabled";
  const last = turns.length - 1;

  return (
    <section className="assistant" aria-labelledby="assistant-title">
      <h2 id="assistant-title" className="visually-hidden">
        {t("chat.title")}
      </h2>

      <div className="assistant__scroll" ref={feed}>
        <div className="conv">
          {turns.length === 0 ? (
            <div className="assistant__empty">
              <p className="assistant__subtitle">{t("chat.subtitle")}</p>
              <p className="assistant__examples-title">{t("chat.suggestions_title")}</p>
              <ul className="assistant__examples">
                {(suggestions?.length ? suggestions : tList("chat.suggestions")).map((s) => (
                  <li key={s}>
                    <button type="button" className="chip" onClick={() => prefill(s)}>
                      {s}
                    </button>
                  </li>
                ))}
              </ul>
              <p className="assistant__disclaimer">{t("chat.disclaimer")}</p>
            </div>
          ) : (
            turns.map((turn, i) => (
              <TurnView
                key={turn.key}
                turn={turn}
                busy={busy}
                past={i < last}
                showLegend={i === legendAt}
                onChoose={(o) => void send(o.label, o.id)}
                onAsk={(value) => void send(value)}
                onPrefill={prefill}
                onBankChanged={onBankChanged}
                onRetry={(failed) => void send(failed.text, failed.optionId)}
              />
            ))
          )}
        </div>
      </div>

      {disabled ? (
        <div className="conv">
          <p className="assistant__disabled" role="status">
            {t("chat.disabled_block")}
          </p>
        </div>
      ) : null}

      <div className="assistant__composer">
        <form className="composer conv" onSubmit={submit}>
          <label htmlFor={inputId} className="visually-hidden">
            {t("chat.input_label")}
          </label>
          <textarea
            id={inputId}
            ref={input}
            className="composer__input"
            rows={1}
            value={text}
            placeholder={disabled ? t("chat.disabled_input") : t("chat.input_placeholder")}
            disabled={disabled}
            aria-invalid={tooLong || undefined}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
          />
          <button type="submit" className="button button--primary composer__send" disabled={!text.trim() || busy || disabled}>
            {t("chat.send")}
          </button>
        </form>
        {tooLong ? (
          <p className="notice notice--warn conv" role="alert">
            {t("chat.errors.too_long")}
          </p>
        ) : null}
      </div>
    </section>
  );
}
