import { useId, useState, type FormEvent } from "react";
import { AttachButton, AttachmentChip, useAttachment } from "../chat/Attachment";
import { Icon } from "../components/Icon";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";

/**
 * Поле «Напишите, что нужно» на каждом экране банка (12.15: «Платежи» и «Аналитика» обходились без помощника): то же поле,
 * что в разговоре, на том же месте. Написал и отправил — открывается разговор с этой репликой или файлом счёта.
 */
export function AskBar() {
  const { ask, send, openChat, busy } = useShell();
  const [text, setText] = useState("");
  const attach = useAttachment();
  const id = useId();

  function submit(e: FormEvent) {
    e.preventDefault();
    const value = text.trim();
    const file = attach.file ?? undefined;
    if ((!value && !file) || busy) return;
    setText("");
    attach.clear();
    if (file) {
      void send(value, undefined, file);
      openChat();
      return;
    }
    ask(value);
  }

  return (
    <div className="askbar">
      <form className="composer" onSubmit={submit} role="search" aria-label={t("v4.ask_bar")}>
        <div className="composer__box">
          <label htmlFor={id} className="visually-hidden">
            {t("actions.ask_assistant")}
          </label>
          <AttachButton onPick={attach.offer} disabled={busy} />
          <input id={id} className="composer__input" value={text} maxLength={4000} placeholder={t("v4.ask_short")} onChange={(e) => setText(e.target.value)} autoComplete="off" />
          <button type="submit" className="composer__send" disabled={(!text.trim() && !attach.file) || busy} aria-label={t("chat.send")} title={t("chat.send")}>
            <Icon name="arrow-up" size={20} />
          </button>
        </div>
        {attach.file ? <AttachmentChip file={attach.file} preview={attach.preview} onRemove={attach.clear} /> : null}
        {attach.problem ? (
          <p className="notice notice--warn" role="alert">
            {t(`chat.attach.problem_${attach.problem}`)}
          </p>
        ) : null}
      </form>
    </div>
  );
}
