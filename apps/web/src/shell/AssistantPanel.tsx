import { useEffect, useRef } from "react";
import { Link } from "react-router";

import { BankMark, Icon } from "../components/Icon";
import { ChatPanel } from "../chat/ChatPanel";
import { currentBank } from "../bankChoice";
import { t } from "../texts";
import { useShell } from "./ShellContext";

/**
 * Помощник поверх страницы (work/HUMAN.md, 16:20, раздел А): поле в шапке открывает разговор панелью справа, на
 * телефоне — на весь экран. Страница видна рядом: человек видит и ответ, и то, о чём спросил. Разговор тот же,
 * что в разделе «Помощник».
 */
export function AssistantPanel({ onClose }: { onClose: () => void }) {
  const { turns, busy, send, bankChanged, draft: pendingDraft, takeDraft, maxMessage } = useShellPanel();
  const box = useRef<HTMLElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    box.current?.querySelector<HTMLTextAreaElement>("textarea")?.focus();
  }, []);

  return (
    <aside className="chat-drawer" ref={box} role="dialog" aria-modal="false" aria-label={t("v2.panel.title")}>
      <header className="chat-drawer__head">
        <BankMark bank={currentBank()} size={24} />
        <h2 className="chat-drawer__title">{t("v2.panel.title")}</h2>
        <Link className="chat-drawer__full" to="/assistant" onClick={onClose}>
          {t("v2.panel.full")}
        </Link>
        <button type="button" className="icon-button" onClick={onClose} aria-label={t("v2.panel.close")} title={t("v2.panel.close")}>
          <Icon name="close" size={20} />
        </button>
      </header>
      <ChatPanel turns={turns} busy={busy} send={send} onBankChanged={bankChanged} draft={pendingDraft} takeDraft={takeDraft} maxMessage={maxMessage} />
    </aside>
  );
}

function useShellPanel() {
  const shell = useShell();
  return { ...shell, draft: shell.pendingDraft };
}
