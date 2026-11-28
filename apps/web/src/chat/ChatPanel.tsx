import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import type { AgentResponse } from "../contracts/agent_response";
import { useSession } from "../session/SessionProvider";
import { t, tList } from "../texts";
import { TurnView } from "./TurnView";
import { useChat } from "./useChat";

const MAX_LEN = 4000;

/**
 * Колонка помощника внутри экрана банка: разговор маршрутами, поле ввода, подсказки. Подписать здесь можно
 * только в карточке подписи — кнопкой и кодом; текст в чате ничего не подписывает.
 */
export function ChatPanel({ onBankChanged, suggestions }: { onBankChanged: () => void; suggestions?: string[] }) {
  const { api, session, expire } = useSession();
  const inputId = useId();
  const input = useRef<HTMLTextAreaElement>(null);
  const feed = useRef<HTMLDivElement>(null);
  const [text, setText] = useState("");
  const [tooLong, setTooLong] = useState(false);

  const onAnswer = useCallback(
    (answer: AgentResponse) => {
      if (answer.pending_action || answer.pending_actions?.length) onBankChanged();
    },
    [onBankChanged],
  );

  const { turns, busy, send } = useChat({
    agent: api.agent,
    accessToken: session?.access_token ?? "",
    onUnauthorized: expire,
    onAnswer,
  });

  // Новая реплика и новые события — видны без прокрутки руками.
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

  return (
    <aside className="assistant" aria-labelledby="assistant-title">
      <header className="assistant__head">
        <h2 id="assistant-title" className="assistant__title">
          {t("chat.title")}
        </h2>
        <p className="assistant__subtitle">{t("chat.subtitle")}</p>
      </header>

      <div className="assistant__feed" ref={feed}>
        {turns.length === 0 ? (
          <div className="assistant__empty">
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
          </div>
        ) : (
          turns.map((turn, i) => (
            <TurnView
              key={turn.key}
              turn={turn}
              busy={busy}
              showLegend={i === turns.findIndex((x) => x.plan.length > 0 || x.steps.length > 0)}
              onChoose={(o) => void send(o.label, o.id)}
              onAsk={(value) => void send(value)}
              onPrefill={prefill}
              onBankChanged={onBankChanged}
              onRetry={(failed) => void send(failed.text, failed.optionId)}
            />
          ))
        )}
      </div>

      <form className="composer" onSubmit={submit}>
        <label htmlFor={inputId} className="visually-hidden">
          {t("chat.input_label")}
        </label>
        <textarea
          id={inputId}
          ref={input}
          className="composer__input"
          rows={2}
          value={text}
          placeholder={t("chat.input_placeholder")}
          aria-invalid={tooLong || undefined}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <button type="submit" className="button button--primary" disabled={!text.trim() || busy}>
          {t("chat.send")}
        </button>
      </form>
      {tooLong ? (
        <p className="notice notice--warn" role="alert">
          {t("chat.errors.too_long")}
        </p>
      ) : null}
      <p className="assistant__disclaimer">{t("chat.disclaimer")}</p>
    </aside>
  );
}
