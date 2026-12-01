import { useId, useRef, useState, type FormEvent } from "react";
import { AttachButton, AttachmentChip, useAttachment } from "../chat/Attachment";
import { Icon } from "../components/Icon";
import { DEFAULT_LIMIT, LengthNote, lengthOf } from "../chat/limit";
import { NOT_SENT } from "../chat/useChat";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";
import { useVoice } from "../voice/useVoice";
import { VoiceButton, VoiceLine } from "../voice/Voice";

/**
 * Поле «Напишите, что нужно» на каждом экране банка (12.15: «Платежи» и «Аналитика» обходились без помощника): то же поле,
 * что в разговоре, на том же месте. Написал и отправил — открывается разговор с этой репликой или файлом счёта.
 */
export function AskBar() {
  const { ask, send, openChat, busy, maxMessage = DEFAULT_LIMIT } = useShell();
  const [text, setText] = useState("");
  const attach = useAttachment();
  const id = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  const voice = useVoice({ field, text, setText, blocked: busy });
  const tooLong = lengthOf(text.trim()) > maxMessage;

  function submit(e: FormEvent) {
    e.preventDefault();
    const value = text.trim();
    const file = attach.file ?? undefined;
    if ((!value && !file) || busy || tooLong) return;
    const dictated = voice.finish();
    if (file) {
      if (send(value, undefined, file, dictated) === NOT_SENT) return;
      setText("");
      attach.clear();
      openChat();
      return;
    }
    setText("");
    ask(value, dictated); // не принята — уходит в поле разговора, а не пропадает
  }

  return (
    <div className="askbar">
      <form className="composer" onSubmit={submit} role="search" aria-label={t("v4.ask_bar")}>
        <div className="composer__box">
          <label htmlFor={id} className="visually-hidden">
            {t("actions.ask_assistant")}
          </label>
          <AttachButton onPick={attach.offer} disabled={busy} />
          {/* несколько строк, как в разговоре: надиктованное видно целиком, до последнего слова */}
          <textarea
            id={id}
            ref={field}
            className="composer__input"
            rows={1}
            value={text}
            aria-invalid={tooLong || undefined}
            placeholder={t("v4.ask_short")}
            onChange={(e) => voice.typed(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
            autoComplete="off"
          />
          <VoiceButton voice={voice} disabled={busy} />
          <button type="submit" className="composer__send" disabled={(!text.trim() && !attach.file) || busy || tooLong} aria-label={t("chat.send")} title={t("chat.send")}>
            <Icon name="arrow-up" size={20} />
          </button>
        </div>
        <VoiceLine voice={voice} />
        <LengthNote text={text} limit={maxMessage} />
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
