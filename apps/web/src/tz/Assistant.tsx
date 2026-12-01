// Окно помощника в оболочке банка из ТЗ: круглая кнопка чата и «Инфо → Написать в чат».
// Простой разговор с сервисом помощника по банку «tz»: ответ, кнопки-варианты, ссылка на подготовленный документ.
// Подписи здесь нет: документ открывается в «Документах», подписывает человек кодом. Нет связи с помощником — честно сказано.
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { useTz } from "./TzApp";
import { Icon } from "./ui";

type Option = { id: string; label: string };
type Reply = {
  kind: string;
  session_id: string;
  summary: string;
  options?: Option[];
  pending_action?: { document_id: string; document_number: string } | null;
  error?: { what: string; why?: string } | null;
};
type Message = { who: "me" | "bot"; text: string; options?: Option[]; doc?: { id: string; number: string } };

const AGENT = "/agent/api/v1";
const HINTS = ["Сколько у меня денег?", "Найди последний платёж", "Хватит ли денег на регулярные платежи?"];

export function Assistant({ onClose }: { onClose: () => void }) {
  const tz = useTz();
  const navigate = useNavigate();
  const [items, setItems] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const sessionId = useRef<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const headers = { Authorization: `Bearer ${tz.session.accessToken}`, "X-Bank": "tz", "Content-Type": "application/json" };

  useEffect(() => {
    fetch(`${AGENT}/assistant/mode`, { headers, credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((mode: { contour?: string } | null) => setNote(mode?.contour ?? ""))
      .catch(() => setNote(""));
    // строка о модели запрашивается один раз
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [items, busy]);

  const send = async (message: string, optionId?: string, label?: string) => {
    const said = (label ?? message).trim();
    if (!said || busy) return;
    setItems((prev) => [...prev.map((m) => ({ ...m, options: undefined })), { who: "me", text: said }]);
    setText("");
    setBusy(true);
    try {
      const res = await fetch(`${AGENT}/chat`, {
        method: "POST",
        headers,
        credentials: "same-origin",
        body: JSON.stringify({ message: optionId ? "" : message, session_id: sessionId.current ?? undefined, option_id: optionId }),
      });
      if (!res.ok) throw new Error(String(res.status));
      const r = (await res.json()) as Reply;
      sessionId.current = r.session_id;
      const doc = r.pending_action ? { id: r.pending_action.document_id, number: r.pending_action.document_number } : undefined;
      setItems((prev) => [...prev, { who: "bot", text: r.summary || r.error?.what || "Ответа нет.", options: r.options, doc }]);
      if (doc || /отмен|удал|избранн/i.test(r.summary)) void tz.reload();
    } catch {
      setItems((prev) => [...prev, { who: "bot", text: "Помощник сейчас не подключён к этому банку. Все операции доступны в разделах приложения." }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="tz-chat" role="dialog" aria-modal="true" aria-label="Помощник">
      <header className="tz-top">
        <button type="button" className="tz-top__btn" onClick={onClose} aria-label="Закрыть чат">
          <Icon name="close" />
        </button>
        <div className="tz-top__title">
          <h1>Помощник</h1>
          <p>{note || "Готовит операции, подписываете вы"}</p>
        </div>
        <div className="tz-top__right" />
      </header>
      <div className="tz-chat__list">
        {items.length === 0 ? (
          <div className="tz-chat__hello">
            <p>Спросите про деньги и платежи или попросите подготовить платёж. Отправку подтверждаете вы — кодом.</p>
            {HINTS.map((h) => (
              <button key={h} type="button" className="tz-chip" onClick={() => void send(h)}>
                {h}
              </button>
            ))}
          </div>
        ) : null}
        {items.map((m, i) => (
          <div key={i} className={`tz-msg tz-msg--${m.who}`}>
            <p>{m.text}</p>
            {m.doc ? (
              <button
                type="button"
                className="tz-primary"
                onClick={() => {
                  onClose();
                  navigate(`/tz/documents/${m.doc?.id}`);
                }}
              >
                Открыть документ № {m.doc.number}
              </button>
            ) : null}
            {(m.options ?? []).map((o) => (
              <button key={o.id} type="button" className="tz-chip" disabled={busy} onClick={() => void send("", o.id, o.label)}>
                {o.label}
              </button>
            ))}
          </div>
        ))}
        {busy ? <div className="tz-msg tz-msg--bot tz-msg--wait">Думаю…</div> : null}
        <div ref={end} />
      </div>
      <form
        className="tz-chat__form"
        onSubmit={(e) => {
          e.preventDefault();
          void send(text);
        }}
      >
        <input type="text" value={text} onChange={(e) => setText(e.target.value)} placeholder="Напишите помощнику" aria-label="Сообщение помощнику" maxLength={1000} />
        <button type="submit" className="tz-round tz-round--solid" disabled={busy || !text.trim()} aria-label="Отправить">
          <Icon name="chevron" />
        </button>
      </form>
    </div>
  );
}
