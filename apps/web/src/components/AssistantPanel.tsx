import { useId, useState, type FormEvent } from "react";
import { t, tList } from "../texts";

/**
 * Колонка помощника внутри экрана банка. На этапе каркаса помощник не подключён: поле ввода есть,
 * а вместо ответа — честное «помощник недоступен» (то же состояние, что при отключении помощника).
 */
export function AssistantPanel() {
  const inputId = useId();
  const [text, setText] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    setNotice(t("chat.unavailable"));
  }

  return (
    <aside className="assistant" aria-labelledby="assistant-title">
      <header className="assistant__head">
        <h2 id="assistant-title" className="assistant__title">
          {t("chat.title")}
        </h2>
        <p className="assistant__subtitle">{t("chat.subtitle")}</p>
      </header>

      <div className="assistant__feed" aria-live="polite">
        <div className="assistant__empty">
          <p className="assistant__examples-title">{t("chat.suggestions_title")}</p>
          <ul className="assistant__examples">
            {tList("chat.suggestions").map((s) => (
              <li key={s}>
                <button type="button" className="chip" onClick={() => setText(s)}>
                  {s}
                </button>
              </li>
            ))}
          </ul>
        </div>
        {notice ? (
          <p className="notice" role="status">
            {notice}
          </p>
        ) : null}
      </div>

      <form className="composer" onSubmit={onSubmit}>
        <label htmlFor={inputId} className="visually-hidden">
          {t("chat.input_label")}
        </label>
        <textarea
          id={inputId}
          className="composer__input"
          rows={2}
          value={text}
          placeholder={t("chat.input_placeholder")}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <button type="submit" className="button button--primary" disabled={!text.trim()}>
          {t("chat.send")}
        </button>
      </form>
      <p className="assistant__disclaimer">{t("chat.disclaimer")}</p>
    </aside>
  );
}
