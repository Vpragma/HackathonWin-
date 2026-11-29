import { useState, type FormEvent } from "react";
import { Icon } from "../components/Icon";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";

/**
 * Строка ввода помощнику на экранах банка (круг 3: «ИИ показывают композицией — одна строка ввода — главный
 * предмет»). Написал и отправил — открывается разговор с этой репликой; готовит помощник, подписываете вы.
 */
export function AskBar({ placeholder }: { placeholder: string }) {
  const { ask } = useShell();
  const [text, setText] = useState("");
  function submit(e: FormEvent) {
    e.preventDefault();
    const value = text.trim();
    if (!value) return;
    setText("");
    ask(value);
  }
  return (
    <form className="askbar" onSubmit={submit} role="search" aria-label={t("v4.ask_bar")}>
      <input className="askbar__input" value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} aria-label={placeholder} />
      <button type="submit" className="askbar__send" disabled={!text.trim()} aria-label={t("chat.send")}>
        <Icon name="arrow-up" size={18} />
      </button>
    </form>
  );
}
