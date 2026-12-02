// Помощник в оболочке банка из ТЗ: круглая кнопка чата и «Инфо → Написать в чат» (work/tz/app/video/INDEX.md, раздел 3).
// Разговор идёт с сервисом помощника по банку «tz». В ответе сразу видно, что помощник сделал (шаги), что проверил и что
// предположил; из ответа — к документу: «Подписать и отправить», «Открыть в форме», «Показать в документах».
// Подписывает человек: тем же листом с кодом, что и в форме платежа. У помощника пропуска подписи нет.
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { attachProblem, fileSize } from "../chat/Attachment";
import { t } from "../texts";
import { useVoice } from "../voice/useVoice";
import { bank, type Doc, statusKind } from "./api";
import { FaultStrip } from "./Check";
import { SignSheet } from "./Documents";
import { useTz } from "./TzApp";
import { Icon } from "./ui";

type Option = { id: string; label: string };
type Step = { id: string; title: string; brief?: string | null; status: string };
type Check = { code: string; result: string; text: string };
type ErrorInfo = { what: string; why?: string | null; next_text?: string | null; next?: Option[] };
type Reply = {
  kind: string;
  session_id: string;
  summary: string;
  model?: string | null;
  options?: Option[];
  steps?: Step[];
  checks?: Check[];
  assumptions?: { text: string }[];
  pending_action?: { document_id: string; document_number: string } | null;
  error?: ErrorInfo | null;
  refusal?: { text?: string | null } | null;
  fraud?: { level: number; advice?: string | null; signals?: { title: string; text: string }[] } | null;
};
type ModelOption = { id: string; title: string; ready: boolean; active: boolean };
type Mode = { rules_only?: boolean; model_line?: string; contour?: string; note?: string | null; models?: ModelOption[] };

type Mine = { who: "me"; text: string; file?: string };
type Bot = {
  who: "bot";
  text: string;
  kind: string;
  steps: Step[];
  checks: Check[];
  notes: string[];
  options: Option[];
  doc?: { id: string; number: string };
  found: number[];
  alarm?: { advice: string; signals: string[] };
  more: string[];
  /** Кто разобрал просьбу: модель (её имя) или код помощника без модели. Пусто — говорить нечего. */
  by?: string;
};
type Message = Mine | Bot;

const AGENT = "/agent/api/v1";
const MODEL_KEY = "tz-model"; // выбор модели этого посетителя: живёт, пока открыта вкладка
export const WHY = "Почему ты так решил?";
export const ACCEPTED_NOTE = "принят банком. Это ещё не исполнение: дальше проверки банка и расчёт, статус обновится на «Исполнен».";
const NOT_CONNECTED = "Помощник сейчас не подключён к этому банку. Все операции доступны в разделах приложения.";
const HINTS = ["Сколько у меня денег?", "Найди последний платёж поставщику", "Повтори последний платёж поставщику", "Хватит ли денег на регулярные платежи?"];
const STEP_MARK: Record<string, string> = { ok: "✓", error: "✕", clarification: "?", refused: "✕", skipped: "–" };

/** «claude-haiku-5-5» → «Claude Haiku 5.5»; правила и записи — не модель. */
export function modelTitle(name: string | null | undefined): string {
  name = (name ?? "").replace(/^(claude|gigachat|openai_compat|local):/, "");
  if (!name || /^(stub|replay|record)/.test(name)) return "";
  const m = /^claude-([a-z]+)-(\d+)-(\d+)$/.exec(name);
  if (m) return `Claude ${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}.${m[3]}`;
  return /^gigachat/i.test(name) ? "GigaChat" : name;
}

/** Фото .webp и .heic — в JPEG прямо в браузере: их читает не всякая модель. null — браузер такое фото не открывает. */
export async function asPhoto(file: File): Promise<File | null> {
  if (!/image\/(webp|heic|heif)/i.test(file.type) && !/\.(webp|heic|heif)$/i.test(file.name)) return file;
  try {
    const picture = await createImageBitmap(file);
    const canvas = document.createElement("canvas");
    const scale = Math.min(1, 2400 / Math.max(picture.width, picture.height));
    canvas.width = Math.round(picture.width * scale);
    canvas.height = Math.round(picture.height * scale);
    canvas.getContext("2d")?.drawImage(picture, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.9));
    return blob ? new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) : null;
  } catch {
    return null;
  }
}

function plain(text: string): Bot {
  return { who: "bot", text, kind: "note", steps: [], checks: [], notes: [], options: [], found: [], more: [] };
}

/** Номера документов из текста ответа, которые есть среди документов клиента: по ним — «Показать в документах». */
function foundIn(text: string, docs: Doc[]): number[] {
  const ids = new Set<number>();
  for (const m of text.matchAll(/№\s*(\d{6,12})/g)) {
    if (docs.some((d) => String(d.id) === m[1])) ids.add(Number(m[1]));
  }
  return [...ids];
}

type Props = { hidden: boolean; onClose: () => void; say: { text: string; n: number } | null };

export function Assistant({ hidden, onClose, say }: Props) {
  const tz = useTz();
  const navigate = useNavigate();
  const [items, setItems] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<Mode | null>(null);
  const [model, setModel] = useState<string>(() => sessionStorage.getItem(MODEL_KEY) ?? "");
  const [picking, setPicking] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [fileNote, setFileNote] = useState("");
  const [signing, setSigning] = useState<Doc | null>(null);
  const sessionId = useRef<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const said = useRef(0);
  const auth = { Authorization: `Bearer ${tz.session.accessToken}`, "X-Bank": "tz" };
  const answers = items.filter((m) => m.who === "bot").length;
  const voice = useVoice({ field, text, setText, blocked: busy });

  useEffect(() => {
    fetch(`${AGENT}/assistant/mode${model ? `?model=${model}` : ""}`, { headers: auth, credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((m: Mode | null) => setMode(m))
      .catch(() => setMode(null));
    // строка о модели: при открытии окна и после каждого ответа (модель могли переключить в пульте)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [answers, model]);
  useEffect(() => {
    if (!hidden) end.current?.scrollIntoView({ block: "end" });
  }, [items, busy, hidden]);
  const stopVoice = voice.stop;
  useEffect(() => {
    if (hidden) stopVoice();
  }, [hidden, stopVoice]);

  const push = (m: Message) => setItems((prev) => [...prev.map((x) => (x.who === "bot" ? { ...x, options: [] } : x)), m]);

  const failure = async (res: Response): Promise<string> => {
    try {
      const body = (await res.json()) as { error?: { what?: string; why?: string | null; next_text?: string | null } };
      if (body.error?.what) return [body.error.what, body.error.why, body.error.next_text].filter(Boolean).join(" ");
    } catch {
      // тела нет — скажем по коду ответа
    }
    if (res.status === 401) return "Вход устарел. Выйдите и войдите в приложение ещё раз.";
    return NOT_CONNECTED;
  };

  const send = async (message: string, o: { optionId?: string; label?: string; attached?: File | null } = {}) => {
    const shown = (o.label ?? message).trim();
    const attached = o.attached ?? null;
    if ((!shown && !attached) || busy) return;
    const dictated = voice.finish();
    push({ who: "me", text: shown, file: attached ? `${attached.name} · ${fileSize(attached.size)}` : undefined });
    setText("");
    setFile(null);
    setFileNote("");
    setBusy(true);
    try {
      let attachmentId: string | undefined;
      if (attached) {
        const form = new FormData();
        form.append("file", attached);
        if (sessionId.current) form.append("session_id", sessionId.current);
        const up = await fetch(`${AGENT}/attachments`, { method: "POST", headers: auth, credentials: "same-origin", body: form });
        if (!up.ok) {
          push(plain(await failure(up)));
          return;
        }
        const saved = (await up.json()) as { attachment_id: string; session_id: string };
        attachmentId = saved.attachment_id;
        sessionId.current = saved.session_id;
      }
      const res = await fetch(`${AGENT}/chat`, {
        method: "POST",
        headers: { ...auth, "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          message: o.optionId ? "" : message.trim(),
          session_id: sessionId.current ?? undefined,
          option_id: o.optionId,
          attachment_id: attachmentId,
          voice: dictated || undefined,
          model: model || undefined,
        }),
      });
      if (!res.ok) {
        push(plain(await failure(res)));
        return;
      }
      const r = (await res.json()) as Reply;
      sessionId.current = r.session_id;
      const doc = r.pending_action ? { id: r.pending_action.document_id, number: r.pending_action.document_number } : undefined;
      const body = r.kind === "error" && r.error ? r.error.what : r.summary || r.refusal?.text || r.error?.what || "Ответа нет.";
      // «стоп» антимошенника: банк поставил документ на паузу. Уровень «обратить внимание» виден строкой проверки
      const stop = Boolean(r.fraud && r.fraud.level >= 2);
      const checks = (r.checks ?? []).filter((c) => c.text && !(stop && c.code === "fraud_risk"));
      push({
        who: "bot",
        text: body,
        kind: r.kind,
        // одна и та же фраза в шаге и в ответе — шум: остаётся в ответе
        steps: (r.steps ?? []).map((s) => (s.brief && body.includes(s.brief.replace(/[.!]$/, "")) ? { ...s, brief: null } : s)),
        checks: doc ? checks : [],
        notes: (r.assumptions ?? []).map((a) => a.text).filter(Boolean),
        options: r.kind === "error" ? (r.error?.next ?? []) : (r.options ?? []),
        doc,
        found: doc ? [] : foundIn(body, tz.docs),
        alarm: stop && r.fraud ? { advice: r.fraud.advice ?? "", signals: (r.fraud.signals ?? []).map((s) => s.text || s.title) } : undefined,
        more: r.kind === "error" ? [r.error?.why ?? "", r.error?.next_text ?? ""].filter(Boolean) : [],
        by: modelTitle(r.model) ? `Просьбу разобрала модель ${modelTitle(r.model)}` : (r.steps ?? []).length > 0 ? "Просьбу разобрал код помощника, модель не вызывалась" : undefined,
      });
      // помощник мог создать, изменить или удалить документ: списки приложения — по свежим данным банка
      if (doc || (r.steps ?? []).length > 0) void tz.refresh();
    } catch {
      push(plain(NOT_CONNECTED));
    } finally {
      setBusy(false);
    }
  };

  // фраза, с которой окно открыли из приложения («Проверка по ТЗ»): уходит один раз
  useEffect(() => {
    if (!say || say.n === said.current || busy) return;
    said.current = say.n;
    void send(say.text);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [say, busy]);

  const offer = async (raw: File | null | undefined) => {
    if (!raw) return;
    const next = await asPhoto(raw);
    if (next === null) {
      setFileNote("Такое фото браузер не открывает. Сохраните его как JPEG или сделайте снимок экрана.");
      setFile(null);
      return;
    }
    const bad = attachProblem(next);
    setFileNote(bad ? t(`chat.attach.problem_${bad}`) : "");
    setFile(bad ? null : next);
  };

  const leave = (to: string) => {
    onClose();
    navigate(to);
  };

  const openSign = async (id: string) => {
    let doc = tz.docs.find((d) => String(d.id) === id);
    if (!doc) {
      try {
        doc = (await bank.documents(tz.session)).find((d) => String(d.id) === id);
      } catch {
        doc = undefined;
      }
    }
    // подписать можно только заполненный документ; остальное видно в его карточке
    if (doc && statusKind(doc) === "ready") setSigning(doc);
    else leave(`/tz/documents/${id}`);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void send(text, { attached: file });
  };

  const chooseModel = (id: string) => {
    sessionStorage.setItem(MODEL_KEY, id);
    setModel(id);
    setPicking(false);
  };

  const lastBot = items.reduce((at, m, i) => (m.who === "bot" ? i : at), -1);
  const line = mode?.model_line ?? mode?.contour ?? "Готовит операции, подписываете вы";
  const voiceLine = voice.supported && voice.state !== "off" && voice.state !== "stopped" ? `${t(`voice.${voice.state}`)}${voice.on ? ` ${t("voice.note")}` : ""}` : "";

  return (
    <div className="tz-chat" role="dialog" aria-modal="true" aria-label="Помощник" hidden={hidden}>
      <header className="tz-top">
        <button type="button" className="tz-top__btn" onClick={onClose} aria-label="Закрыть чат">
          <Icon name="close" />
        </button>
        <div className="tz-top__title">
          <h1>Помощник</h1>
          <p data-testid="tz-model-line">{line}</p>
        </div>
        <div className="tz-top__right">
          {mode?.models ? (
            <button type="button" className="tz-model" aria-expanded={picking} aria-label="Выбрать модель" onClick={() => setPicking((v) => !v)}>
              {mode.models.find((m) => m.active)?.title ?? "Модель"}
            </button>
          ) : null}
          <button type="button" className="tz-top__btn" onClick={() => leave("/tz/actions")} aria-label="Журнал действий">
            <Icon name="list" />
          </button>
        </div>
      </header>
      {picking && mode?.models ? (
        <div className="tz-models" role="group" aria-label="Модель для вашего разговора">
          {mode.models.map((m) => (
            <button key={m.id} type="button" aria-pressed={m.active} disabled={!m.ready} onClick={() => chooseModel(m.id)}>
              {m.title}
              {m.ready ? null : <small>не подключена</small>}
            </button>
          ))}
          <p>Выбор действует только на ваш разговор.</p>
        </div>
      ) : null}
      <FaultStrip />
      <div className="tz-chat__list">
        {items.length === 0 ? (
          <div className="tz-chat__hello">
            <p>Спросите про деньги и платежи или попросите подготовить платёж. Можно голосом или приложить счёт — фото или PDF. Отправку подтверждаете вы — кодом.</p>
            {HINTS.map((h) => (
              <button key={h} type="button" className="tz-chip" disabled={busy} onClick={() => void send(h)}>
                {h}
              </button>
            ))}
          </div>
        ) : null}
        {items.map((m, i) =>
          m.who === "me" ? (
            <div key={i} className="tz-msg tz-msg--me">
              {m.text ? <p>{m.text}</p> : null}
              {m.file ? <p className="tz-msg__file">Файл: {m.file}</p> : null}
            </div>
          ) : (
            <div key={i} className={`tz-msg tz-msg--bot${m.kind === "error" ? " tz-msg--bad" : ""}`}>
              {m.steps.length > 0 ? (
                <ol className="tz-did" aria-label="Что сделал помощник">
                  {m.steps.map((s) => (
                    <li key={s.id} data-status={s.status}>
                      <i aria-hidden="true">{STEP_MARK[s.status] ?? "•"}</i>
                      <span>
                        {s.title}
                        {s.brief ? <small>{s.brief}</small> : null}
                      </span>
                    </li>
                  ))}
                </ol>
              ) : null}
              <p className="tz-msg__text">{m.text}</p>
              {m.more.map((x) => (
                <p key={x} className="tz-msg__more">
                  {x}
                </p>
              ))}
              {m.alarm ? (
                <div className="tz-alarm" role="alert">
                  <strong>Похоже на обман</strong>
                  {m.alarm.signals.map((s) => (
                    <p key={s}>{s}</p>
                  ))}
                  {m.alarm.advice ? <p>{m.alarm.advice}</p> : null}
                  <p>Банк приостановил документ: пока идёт пауза, код не выдаётся и подпись не принимается.</p>
                </div>
              ) : null}
              {m.checks.length > 0 ? (
                <ul className="tz-checks" aria-label="Проверки перед отправкой">
                  {m.checks
                    .filter((c) => c.result !== "passed")
                    .map((c) => (
                      <li key={c.code} data-result={c.result}>
                        {c.text}
                      </li>
                    ))}
                  <li data-result="passed">Проверок без замечаний: {m.checks.filter((c) => c.result === "passed").length}</li>
                </ul>
              ) : null}
              {m.notes.map((x) => (
                <p key={x} className="tz-msg__note">
                  {x}
                </p>
              ))}
              {m.doc ? (
                <div className="tz-msg__acts">
                  <button type="button" className={m.alarm ? "tz-second" : "tz-primary"} disabled={busy} onClick={() => void openSign(m.doc?.id ?? "")}>
                    {m.alarm ? "Подписать после паузы" : "Подписать и отправить"}
                  </button>
                  <button type="button" className="tz-second" onClick={() => leave(`/tz/create/payment?doc=${m.doc?.id}`)}>
                    Открыть в форме
                  </button>
                  <button type="button" className="tz-second" onClick={() => leave(`/tz/documents/${m.doc?.id}`)}>
                    Показать в документах
                  </button>
                </div>
              ) : null}
              {m.found.length > 0 ? (
                <button
                  type="button"
                  className="tz-second"
                  onClick={() => leave(m.found.length === 1 ? `/tz/documents/${m.found[0]}` : `/tz/documents?ids=${m.found.join(",")}`)}
                >
                  {m.found.length === 1 ? `Показать документ № ${m.found[0]}` : `Показать в документах: ${m.found.length}`}
                </button>
              ) : null}
              {m.options.map((o) => (
                <button key={o.id} type="button" className="tz-chip" disabled={busy} onClick={() => void send("", { optionId: o.id, label: o.label })}>
                  {o.label}
                </button>
              ))}
              {i === lastBot && m.kind !== "note" && (m.steps.length > 0 || m.kind !== "answer") && !m.text.startsWith("Объясняю") ? (
                <button type="button" className="tz-why" disabled={busy} onClick={() => void send(WHY)}>
                  {WHY}
                </button>
              ) : null}
            </div>
          ),
        )}
        {busy ? <div className="tz-msg tz-msg--bot tz-msg--wait">Думаю…</div> : null}
        <div ref={end} />
      </div>
      {file ? (
        <div className="tz-chat__file">
          <Icon name="statement" size={18} />
          <span>
            {file.name} · {fileSize(file.size)}
          </span>
          <button type="button" className="tz-top__btn" onClick={() => setFile(null)} aria-label="Убрать файл">
            <Icon name="close" size={18} />
          </button>
        </div>
      ) : null}
      {file && file.type.startsWith("image/") && mode && !mode.rules_only ? (
        <p className="tz-chat__note" role="note">
          {mode.models?.some((m) => m.id === "gigachat" && m.active)
            ? "Фото счёта читает только Claude: выберите её в шапке или приложите PDF."
            : "Фото счёта прочитает модель целиком: имена, УНП и счета на снимке не скрываются. PDF читает код, в модель он не уходит."}
        </p>
      ) : null}
      {fileNote ? (
        <p className="tz-chat__note" role="alert">
          {fileNote}
        </p>
      ) : null}
      {voiceLine ? (
        <p className="tz-chat__note" role="status">
          {voiceLine}
        </p>
      ) : null}
      <form className="tz-chat__form" onSubmit={submit}>
        <button type="button" className="tz-round tz-round--soft" disabled={busy} onClick={() => picker.current?.click()} aria-label="Приложить счёт: фото или PDF">
          <Icon name="clip" />
        </button>
        <input
          ref={picker}
          type="file"
          accept="application/pdf,image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif,.webp"
          hidden
          tabIndex={-1}
          aria-hidden="true"
          onChange={(e) => {
            void offer(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
        <textarea
          ref={field}
          rows={1}
          value={text}
          onChange={(e) => voice.typed(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
          placeholder="Напишите помощнику"
          aria-label="Сообщение помощнику"
          maxLength={1000}
        />
        {voice.supported ? (
          <button
            type="button"
            className={`tz-round tz-round--soft${voice.on ? " is-on" : ""}`}
            disabled={busy}
            onClick={voice.toggle}
            aria-pressed={voice.on}
            aria-label={voice.on ? "Остановить запись" : "Сказать голосом"}
          >
            <Icon name={voice.on ? "stop" : "mic"} />
          </button>
        ) : null}
        <button type="submit" className="tz-round tz-round--solid" disabled={busy || (!text.trim() && !file)} aria-label="Отправить">
          <Icon name="send" />
        </button>
      </form>
      {signing ? (
        <SignSheet
          doc={signing}
          onClose={() => setSigning(null)}
          onDone={(signed) => {
            setSigning(null);
            const note = plain(`Документ № ${signed.id} ${ACCEPTED_NOTE}`);
            push({ ...note, found: [signed.id] });
            void tz.refresh();
          }}
        />
      ) : null}
    </div>
  );
}
