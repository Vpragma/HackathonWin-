// Помощник в оболочке банка из ТЗ — вкладка нижнего меню (work/HUMAN.md, записи 02.12 01:15 и 01:45).
// Ответ — одна короткая фраза и родной элемент приложения: остатки — карточки счетов, найденные платежи — строки как в
// «Документах», черновик — карточка как на последнем шаге формы. Пока помощник работает — живая строка шагов из потока
// сервиса; потом она сворачивается в «Что я сделал · N шагов». «Почему ты так решил?» — отдельным листом из трёх частей.
// Подписывает человек: тем же листом с кодом, что и в форме платежа. У помощника пропуска подписи нет.
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router";

import type { Fact, ResponseView } from "../contracts/agent_response";
import { feedbackApi } from "../api/agent";
import { AnswerFeedback, HandoffFeed, useHandoff } from "../chat/Feedback";
import { SseParser } from "../api/sse";
import { attachProblem, fileSize } from "../chat/Attachment";
import { t } from "../texts";
import { useVoice } from "../voice/useVoice";
import { A, attr, bank, type Doc, statusKind } from "./api";
import { GoButton, type Win } from "./AppWindow";
import { mark, seen } from "./fresh";
import { isReturning, reducedMotion } from "./motion";
import { FaultStrip } from "./Check";
import { DOC_TITLE, SignSheet, StatusLine } from "./Documents";
import { RequestSignSheet, type RequestDoc } from "./RequestSign";
import { accountTitle } from "./Home";
import { useTz } from "./TzApp";
import { iban, Icon, money, Sheet, useModal } from "./ui";

type Option = { id: string; label: string };
type Step = { id: string; title: string; brief?: string | null; status: string; operation?: string | null };
type Check = { code: string; result: string; text: string };
type ErrorInfo = { what: string; why?: string | null; next_text?: string | null; next?: Option[] };
type Reply = {
  trace_id: string;
  created_at?: string;
  kind: import("../contracts/agent_response").AgentResponse["kind"];
  session_id: string;
  summary: string;
  model?: string | null;
  options?: Option[];
  steps?: Step[];
  checks?: Check[];
  assumptions?: { text: string }[];
  pending_action?: { document_id: string; document_number: string; fingerprint?: string } | null;
  error?: ErrorInfo | null;
  refusal?: { text?: string | null } | null;
  fraud?: { level: number; advice?: string | null; signals?: { title: string; text: string }[] } | null;
  /** действие интерфейса: адрес экрана оболочки с параметрами (view.link_url), окно рисует этот экран */
  facts?: Fact[];
  view?: ResponseView | null;
};
type ModelOption = { id: string; title: string; ready: boolean; active: boolean };
type Mode = { rules_only?: boolean; model_line?: string; contour?: string; note?: string | null; models?: ModelOption[] };

type Mine = { who: "me"; text: string; file?: string };
type Payment = { date: string; payee: string; amount: string; id?: string };
type PaymentTable = { rows: Payment[]; total: string };
type Bot = {
  feedback?: Pick<Reply, "trace_id" | "created_at" | "kind">;
  /** факты ответа: у каждого числа в тексте — источник (запрос к банку или формула) */
  facts?: Fact[];
  payments?: PaymentTable;
  forecastTotal?: string;
  who: "bot";
  text: string;
  kind: string;
  steps: Step[];
  checks: Check[];
  notes: string[];
  options: Option[];
  doc?: { id: string; number: string; fingerprint?: string };
  found: number[];
  ops?: string[];
  link?: string;
  alarm?: { advice: string; signals: string[] };
  more: string[];
  /** Остатки: ответ — карточки счетов. */
  money?: boolean;
  /** Объяснение «почему»: разобрано на три части, показывается листом. */
  why?: Why;
};
type Message = Mine | Bot;
type Why = { about: string; got: string[]; derived: string[]; assumed: string[]; tail: string[] };

const AGENT = "/agent/api/v1";
const feedback = feedbackApi(AGENT, "tz");
const MODEL_KEY = "tz-model"; // выбор модели этого посетителя: живёт, пока открыта вкладка
export const WHY = "Почему ты так решил?";
export const ACCEPTED_NOTE = "принят банком. Это ещё не исполнение: дальше проверки банка и расчёт, статус обновится на «Исполнен».";
const NOT_CONNECTED = "Помощник сейчас не подключён к этому банку. Все операции доступны в разделах приложения.";
const STEP_MARK: Record<string, string> = { ok: "✓", error: "✕", clarification: "?", refused: "✕", skipped: "–" };
const WHY_HEADS = { got: "Что я получил из банка:", derived: "Что из этого вывел:", assumed: "Что предположил и чего не знаю:" } as const;
// запрос к API банка → коротко, как его назовёт человек
const PATHS: [RegExp, string][] = [
  [/^POST .*\/documents\/\d+\/sign$/, "Подписание"],
  [/^POST .*\/(otp|hold)$/, "Код и пауза"],
  [/^PATCH .*\/documents\/\d+$/, "Заполнение документа"],
  [/^POST .*\/documents$/, "Создание документа"],
  [/^GET .*\/accounts\/.*\/balance$/, "Остаток по счёту"],
  [/^GET .*\/counterparties/, "Контрагенты"],
  [/^GET .*\/documents/, "Документы"],
  [/^GET .*\/clients\/\d+$/, "Данные клиента"],
];

/** Клиенту — «ИИ», без названия модели и её поставщика (запись 07:30, блок 1); правила и записи — не модель. */
export function modelTitle(name: string | null | undefined): string {
  name = (name ?? "").replace(/^(claude|gigachat|openai_compat|local):/, "");
  return !name || /^(stub|replay|record)/.test(name) ? "" : "ИИ";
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

/** Номера документов из текста ответа, которые есть среди документов клиента: по ним — строки документов. */
function foundIn(text: string, docs: Doc[]): number[] {
  const ids = new Set<number>();
  for (const m of text.matchAll(/№\s*(\d{6,12})/g)) {
    if (docs.some((d) => String(d.id) === m[1])) ids.add(Number(m[1]));
  }
  return [...ids];
}

/** Ответ «почему» по трём заголовкам; не похож — null, он остаётся обычным сообщением. */
export function whyOf(text: string): Why | null {
  const lines = text.split("\n");
  if (!lines.some((l) => l === WHY_HEADS.got)) return null;
  const out: Why = { about: lines[0], got: [], derived: [], assumed: [], tail: [] };
  let part: "got" | "derived" | "assumed" | "tail" = "tail";
  for (const line of lines.slice(1)) {
    if (line === WHY_HEADS.got) part = "got";
    else if (line === WHY_HEADS.derived) part = "derived";
    else if (line === WHY_HEADS.assumed) part = "assumed";
    else (out[part] as string[]).push(line.replace(/^—\s*/, ""));
  }
  return out;
}

/** «запрос GET /api/v1/clients/2000000020/documents, ответ 200» → «Документы · 200» и полный путь отдельно. */
export function requestLine(line: string): { short: string; full: string } | null {
  const m = /^запрос (\w+) (\S+), ответ (.+)$/.exec(line);
  if (!m) return null;
  const call = `${m[1]} ${m[2].replace(/\?.*$/, "")}`;
  const name = PATHS.find(([re]) => re.test(call))?.[1] ?? m[2];
  return { short: `${name} · ${m[3]}`, full: `${m[1]} ${m[2]}` };
}

type Props = { hidden: boolean; onClose: () => void; say: { text: string; n: number } | null; back?: { label: string; go: () => void } };

export function Assistant({ hidden, onClose, say, back }: Props) {
  const tz = useTz();
  const navigate = useNavigate();
  const [items, setItems] = useState<Message[]>([]);
  const [text, setText] = useState("");
  // знакомство при первом открытии (запись 02.12 07:40, В): один раз на посетителя; автотестам — только по ?intro=1
  const [intro, setIntro] = useState(() => !seen("intro") && (!navigator.webdriver || new URLSearchParams(window.location.search).has("intro")));
  useEffect(() => {
    if (!hidden) mark("opened");
  }, [hidden]);
  const [busy, setBusy] = useState(false);
  const [live, setLive] = useState<Step[]>([]);
  const [mode, setMode] = useState<Mode | null>(null);
  // выбор модели клиенту не показывается (запись 02.12 11:15): модель меняет сотрудник в пульте
  const [model] = useState<string>(() => sessionStorage.getItem(MODEL_KEY) ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [fileNote, setFileNote] = useState("");
  const [signing, setSigning] = useState<Doc | null>(null);
  const [asking, setAsking] = useState<RequestDoc | null>(null); // заявка банка «З-…»: подпись через модуль подтверждения
  const [why, setWhy] = useState<Why | null>(null);
  const sessionId = useRef<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const said = useRef(0);
  const auth = { Authorization: `Bearer ${tz.session.accessToken}`, "X-Bank": "tz" };
  const answers = items.filter((m) => m.who === "bot").length;
  const lastReply = items.filter((m): m is Bot => m.who === "bot").at(-1)?.feedback;
  const human = useHandoff(feedback, tz.session.accessToken, sessionId.current, lastReply);
  const voice = useVoice({ field, text, setText, blocked: busy });

  useEffect(() => {
    fetch(`${AGENT}/assistant/mode${model ? `?model=${model}` : ""}`, { headers: auth, credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((m: Mode | null) => setMode(m))
      .catch(() => setMode(null));
    // строка о модели: при открытии и после каждого ответа (модель могли переключить в пульте)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [answers, model]);
  useEffect(() => {
    if (hidden || isReturning()) return; // вернулись из окна — разговор на том же месте (motion.ts)
    // длинный ответ: вопрос человека — вверху целиком, ответ читается сверху (запись 02.12 11:15: без срезанной полосы)
    const list = end.current?.parentElement;
    const asked = list?.querySelectorAll<HTMLElement>(".tz-msg--me");
    const last = asked && asked.length ? asked[asked.length - 1] : null;
    if (list && last && !busy && list.scrollHeight - last.offsetTop > list.clientHeight) {
      list.scrollTo({ top: last.offsetTop - 8, behavior: reducedMotion() ? "auto" : "smooth" });
    } else end.current?.scrollIntoView({ block: "end", behavior: reducedMotion() ? "auto" : "smooth" });
  }, [items, busy, live, hidden]);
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

  /** Реплика помощнику потоком: шаги видны по ходу работы, ответ — последним событием. */
  const ask = async (body: object): Promise<Reply | string> => {
    const res = await fetch(`${AGENT}/chat/stream`, {
      method: "POST",
      headers: { ...auth, "Content-Type": "application/json", Accept: "text/event-stream" },
      credentials: "same-origin",
      body: JSON.stringify(body),
    });
    if (!res.ok || !res.body) return failure(res);
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    const parser = new SseParser();
    let reply: Reply | null = null;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      for (const ev of parser.push(decoder.decode(value, { stream: true }))) {
        if (ev.event === "step") {
          const step = (JSON.parse(ev.data) as { step: Step }).step;
          setLive((prev) => [...prev.filter((s) => s.id !== step.id), step]);
        } else if (ev.event === "answer") reply = JSON.parse(ev.data) as Reply;
        else if (ev.event === "error") return NOT_CONNECTED;
      }
    }
    return reply ?? NOT_CONNECTED;
  };

  const send = async (message: string, o: { optionId?: string; label?: string; attached?: File | null } = {}) => {
    mark("talked"); // после первого разговора карточка «Новое» на главной сворачивается в строку
    const shown = (o.label ?? message).trim();
    const attached = o.attached ?? null;
    if ((!shown && !attached) || busy) return;
    if (human.state.status === "active" || human.state.status === "waiting") {
      if (attached) { setFileNote("Сотруднику можно отправить текстовое сообщение."); return; }
      if (!shown) return;
      setBusy(true);
      try {
        await human.say(shown);
        setText("");
        setFileNote("");
      } catch {
        setFileNote("Сообщение не доставлено. Попробуйте ещё раз.");
      } finally {
        setBusy(false);
      }
      return;
    }
    const dictated = voice.finish();
    push({ who: "me", text: shown, file: attached ? `${attached.name} · ${fileSize(attached.size)}` : undefined });
    setText("");
    setFile(null);
    setFileNote("");
    setBusy(true);
    setLive([]);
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
      const r = await ask({
        message: o.optionId ? "" : message.trim(),
        session_id: sessionId.current ?? undefined,
        option_id: o.optionId,
        attachment_id: attachmentId,
        voice: dictated || undefined,
        model: model || undefined,
      });
      if (typeof r === "string") {
        push(plain(r));
        return;
      }
      sessionId.current = r.session_id;
      const doc = r.pending_action
    ? { id: r.pending_action.document_id, number: r.pending_action.document_number, fingerprint: r.pending_action.fingerprint }
    : undefined;
      const body = r.kind === "error" && r.error ? r.error.what : r.summary || r.refusal?.text || r.error?.what || "Ответа нет.";
      // «стоп» антимошенника: банк поставил документ на паузу. Уровень «обратить внимание» виден строкой проверки
      const stop = Boolean(r.fraud && r.fraud.level >= 2);
      const checks = (r.checks ?? []).filter((c) => c.text && !(stop && c.code === "fraud_risk"));
      const explained = whyOf(body);
      const ops = (r.steps ?? []).map((s) => s.operation ?? "");
      push({
        who: "bot",
        text: body,
        feedback: { trace_id: r.trace_id, created_at: r.created_at, kind: r.kind },
        payments: paymentTable(r, tz.docs),
        facts: r.facts ?? [],
        forecastTotal: r.facts?.find((f) => f.label === "Известные списания" && f.unit === "BYN")?.value,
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
        money: r.kind === "answer" && ops.includes("tz_money"),
        ops,
        link: r.view?.link_url?.startsWith("/tz") ? r.view.link_url : undefined,
        why: explained ?? undefined,
      });
      if (explained) setWhy(explained);
      // помощник мог создать, изменить или удалить документ: данные приложения — по свежим ответам банка, без «Загрузка…»
      if (doc || (r.steps ?? []).length > 0) void tz.refresh();
    } catch {
      push(plain(NOT_CONNECTED));
    } finally {
      setBusy(false);
      setLive([]);
    }
  };

  // фраза, с которой вкладку открыли из приложения («Проверка по ТЗ», карточка документа, строка на главной)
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
    navigate(to, { state: { back: "/tz/assistant" } }); // «назад» из журнала и защиты данных — в разговор
  };
  // новый разговор: прежний закрывается, следующая реплика начнёт новую сессию помощника
  const newChat = () => {
    sessionId.current = null;
    setItems([]);
    setText("");
    setLive([]);
    setSigning(null);
    setAsking(null);
    setWhy(null);
  };

  const openSign = async (id: string) => {
    if (isRequest(id)) {
      const m = items.find((x): x is Bot => x.who === "bot" && x.doc?.id === id);
      if (m?.doc?.fingerprint) setAsking({ id, number: m.doc.number, fingerprint: m.doc.fingerprint, what: m.text.split("\n")[0] ?? "" });
      return;
    }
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

  const lastBot = items.reduce((at, m, i) => (m.who === "bot" ? i : at), -1);
  const voiceLine = voice.supported && voice.state !== "off" && voice.state !== "stopped" ? `${t(`voice.${voice.state}`)}${voice.on ? ` ${t("voice.note")}` : ""}` : "";

  return (
    <section className="tz-chat" aria-label="Помощник" hidden={hidden}>
      <header className="tz-top tz-chat__top">
        <div className="tz-top__title tz-top__title--left">
          {back ? (
            <button type="button" className="tz-back" onClick={back.go}>
              <Icon name="back" size={18} />
              {back.label}
            </button>
          ) : null}
          <h1>Помощник</h1>
        </div>
        <div className="tz-top__right">
          {items.length > 0 ? (
            <button type="button" className="tz-top__btn" onClick={newChat} aria-label="Новый чат" title="Новый чат" disabled={busy}>
              <Icon name="plus" />
            </button>
          ) : null}
          <button type="button" className="tz-top__btn" onClick={() => leave("/tz/privacy")} aria-label="Как защищены данные">
            <Icon name="shield" />
          </button>
          <button type="button" className="tz-top__btn" onClick={() => leave("/tz/actions")} aria-label="Журнал действий">
            <Icon name="list" />
          </button>
        </div>
      </header>
      {hidden ? null : <FaultStrip />}
      <div className="tz-chat__list">
        {items.length === 0 ? (
          <div className="tz-chat__hello tz-hello">
            <span className="tz-chat__spark" aria-hidden="true">
              <Icon name="spark" size={28} />
            </span>
            <h2>{greeting(firstName(tz.client))}</h2>
            <p>Спросите про деньги или поручите платёж — подготовлю, вы подпишете своим кодом.</p>
            <div className="tz-tiles2">
              {tiles(tz.docs.filter((d) => statusKind(d) === "ready").length).map(([label, icon, phrase]) => (
                <button key={label} type="button" className="tz-tile2" disabled={busy} onClick={() => (phrase ? void send(phrase) : leave("/tz/documents?tab=sign"))}>
                  <Icon name={icon} size={22} />
                  <span>{label}</span>
                </button>
              ))}
            </div>
          </div>
        ) : null}
        {items.map((m, i) =>
          m.who === "me" ? (
            <div key={i} className="tz-msg tz-msg--me">
              {m.text ? <p>{m.text}</p> : null}
              {m.file ? <p className="tz-msg__file">Файл: {m.file}</p> : null}
            </div>
          ) : (
            <div key={i}>
            <BotMessage
              m={m}
              last={i === lastBot}
              busy={busy}
              onOption={(o) => void send("", { optionId: o.id, label: o.label })}
              onWhy={() => (m.why ? setWhy(m.why) : void send(WHY))}
              onSign={(id) => void openSign(id)}
              leave={leave}
            />
            {m.feedback && <AnswerFeedback answer={m.feedback} token={tz.session.accessToken} agent={feedback}
              onCallHuman={i === lastBot && human.state.status !== "waiting" && !human.active ? human.call : undefined} />}
            </div>
          ),
        )}
        {busy ? (
          <div className="tz-msg tz-msg--bot tz-msg--wait" role="status" aria-live="polite">
            {live.length === 0 ? (
              <p className="tz-live">
                <i className="tz-live__dot" aria-hidden="true" />
                Смотрю данные банка…
              </p>
            ) : (
              <ol className="tz-live tz-live--steps">
                {live.map((s, n) => (
                  <li key={s.id} data-status={s.status}>
                    <i aria-hidden="true">{n === live.length - 1 && s.status !== "ok" ? "" : STEP_MARK[s.status] ?? "•"}</i>
                    {s.title}
                    {s.brief ? <small> → {s.brief}</small> : null}
                  </li>
                ))}
              </ol>
            )}
          </div>
        ) : null}
        <HandoffFeed chat={human} />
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
            ? "Фото счёта этот ИИ не читает: выберите в шапке «ИИ» или приложите PDF."
            : "Фото счёта прочитает ИИ целиком: имена, УНП и счета на снимке не скрываются. PDF читает код, в ИИ он не уходит."}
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
      <form
        className="tz-chat__form"
        onSubmit={submit}
        // режим ввода снимается, только когда фокус ушёл из строки целиком: «Отправить», микрофон и скрепка — внутри неё,
        // это предотвращает смену геометрии формы между нажатием и отправкой.
        onBlur={(e) => {
          const next = e.relatedTarget as Node | null;
          if (next && e.currentTarget.contains(next)) return;
          e.currentTarget.closest(".tz-app")?.removeAttribute("data-typing");
        }}
      >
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
          placeholder="Спросите или поручите…"
          aria-label="Сообщение помощнику"
          maxLength={1000}
          onFocus={(e) => e.currentTarget.closest(".tz-app")?.setAttribute("data-typing", "1")}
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
      {asking ? (
        <RequestSignSheet
          doc={asking}
          onClose={() => setAsking(null)}
          onDone={() => {
            push(plain(`Заявка № ${asking.number} отправлена в банк. Банк рассмотрит её и сообщит решение — она видна в «Документах». Деньги поступят на счёт только после одобрения.`));
            setAsking(null);
          }}
        />
      ) : null}
      {why ? <WhySheet why={why} onClose={() => setWhy(null)} /> : null}
      {!hidden && intro ? (
        <Intro
          onDone={() => {
            mark("intro");
            setIntro(false);
          }}
        />
      ) : null}
    </section>
  );
}

type BotProps = {
  m: Bot;
  last: boolean;
  busy: boolean;
  onOption: (o: Option) => void;
  onWhy: () => void;
  onSign: (id: string) => void;
  leave: (to: string) => void;
};

/** Дата и сумма — из ответа. Получатель — из документа той же сессии по его номеру в факте. */
function paymentTable(reply: Reply, docs: Doc[]): PaymentTable | undefined {
  const ids = reply.view?.table_fact_ids;
  if (!ids || ids.length < 2) return;
  const facts = new Map(reply.facts?.map((f) => [f.id, f]));
  const total = facts.get(reply.view?.total_fact_id ?? "");
  if (!total || total.unit !== "BYN") return;
  const rows: Payment[] = [];
  for (const id of ids) {
    const f = facts.get(id);
    const match = /^Платёж\s+№\s*(\d+)\s+от\s+(\d{2}\.\d{2}\.\d{4})$/u.exec(f?.label ?? "");
    const doc = match && docs.find((d) => String(d.id) === match[1]);
    if (!doc || !match || f?.unit !== "BYN" || !attr(doc, A.payee)) return;
    rows.push({ id: match[1], date: match[2], payee: attr(doc, A.payee), amount: f.value + " BYN" });
  }
  return { rows, total: total.value + " BYN" };
}

function PaymentList({ rows, total }: { rows: Payment[]; total?: string }) {
  return (
    <div className="tz-payment-list">
      <ul aria-label="Платежи">
        {rows.map((row, i) => (
          <li key={row.id ?? i}>
            <small>
              {row.date}
              {row.id && ` · № ${row.id}`}
            </small>
            <span>{row.payee}</span>
            <strong>{row.amount}</strong>
          </li>
        ))}
      </ul>
      {total && (
        <p className="tz-payment-list__total">
          <span>Итого</span>
          <strong>{total}</strong>
        </p>
      )}
    </div>
  );
}

function ReplyText({ text, message }: { text: string; message: Bot }) {
  const table = message.payments;
  const lines = text.split("\n");
  const [proof, setProof] = useState<Fact | null>(null);
  const prove = proofsFor(message.facts ?? [], setProof);
  const parts = lines.map((line, index) => {
    // Сроки будущих платежей есть в тексте прогноза. Факты относятся к прошлым списаниям.
    const start = line.search(/\d{2}\.\d{2}(?:\.\d{4})?\s+—\s+/u);
    if (start >= 0) {
      const items = line
        .slice(start)
        .replace(/\.$/u, "")
        .split(/;\s+(?=\d{2}\.\d{2})/u);
      const rows = items.map((item) => /^(\d{2}\.\d{2}(?:\.\d{4})?)\s+—\s+(.+)\s+—\s+([\d\s]+,\d{2}\s+BYN)$/u.exec(item));
      if (rows.length >= 2 && rows.every((r) => r !== null))
        return (
          <div key={index}>
            <p>{line.slice(0, start).trimEnd()}</p>
            <PaymentList
              rows={rows.map((r) => ({ date: r[1], payee: r[2], amount: r[3] }))}
              total={message.forecastTotal && message.forecastTotal + " BYN"}
            />
          </div>
        );
    }
    const numbered = /^№\s*(\d+)\s+от\s+\d{2}\.\d{2}\.\d{4}\s+—\s+[\d\s]+,\d{2}\s+BYN\.?$/u.exec(line);
    if (numbered && table?.rows.some((row) => row.id === numbered[1])) return null;
    // строки-перечисления («№ … от …», «Счёт …0020: …», «На счёт …») — пунктами списка с отступом, чтобы читалось
    if (/^(?:№\s*\d|(?:На\s+)?[Сс]ч[её]т\s+…\d{4}|•|–\s)/u.test(line))
      return <p key={index} className="tz-msg__item">{prove(line.replace(/^[•–]\s*/u, ""))}</p>;
    return <p key={index}>{prove(line)}</p>;
  });
  // главное — первая строка ответа: выделена мятной плашкой, когда за ней есть подробности
  const first = parts.findIndex((p) => p !== null);
  if (first >= 0 && lines.length > 1 && typeof lines[first] === "string" && !/^(?:№|•|–)/u.test(lines[first]))
    parts[first] = (
      <p key={first} className="tz-msg__lead">
        {prove(lines[first])}
      </p>
    );
  // длинный ответ — свёрнут: первые строки, итог («Итого», «Всего») и кнопка «Развернуть»
  const [open, setOpen] = useState(false);
  const shown = parts.filter((p) => p !== null);
  const tableRows = table?.rows.length ?? 0;
  const long = shown.length + tableRows > FOLD_AT;
  if (!long || open)
    return (
      <div className="tz-msg__text">
        {parts}
        {table && <PaymentList {...table} />}
        {long ? (
          <button type="button" className="tz-fold" onClick={() => setOpen(false)}>
            Свернуть
          </button>
        ) : null}
        {proof ? <ProofCard fact={proof} facts={message.facts ?? []} onPick={setProof} onClose={() => setProof(null)} /> : null}
      </div>
    );
  const head = shown.slice(0, FOLD_KEEP);
  const totals = parts.filter((p, i) => p !== null && !head.includes(p) && TOTAL_RE.test(lines[i] ?? ""));
  const hidden = shown.length - head.length - totals.length + Math.max(0, tableRows - FOLD_KEEP);
  return (
    <div className="tz-msg__text">
      {head}
      {totals}
      {table && <PaymentList rows={table.rows.slice(0, FOLD_KEEP)} total={table.total} />}
      <button type="button" className="tz-fold" onClick={() => setOpen(true)} aria-expanded={false}>
        Развернуть{hidden > 0 ? ` · ещё ${hidden}` : ""}
      </button>
      {proof ? <ProofCard fact={proof} facts={message.facts ?? []} onPick={setProof} onClose={() => setProof(null)} /> : null}
    </div>
  );
}

/** Числа в строке ответа — нажимаемые: каждое находит свой факт (по порядку появления, если число встречается дважды). */
function proofsFor(facts: Fact[], open: (f: Fact) => void): (line: string) => ReactNode {
  if (!PROOFS_ON) return (line) => line; // нажимаемые числа выключены (слово человека 02.12 18:47)
  const flat = (v: string) => v.replace(/[\u00a0\u202f]/gu, " ").trim();
  const byValue = new Map<string, Fact[]>();
  for (const f of facts) {
    const v = flat(f.value);
    if (!/\d/u.test(v) || (v.length < 4 && !v.includes(","))) continue; // «2» и даты не трогаем: слишком легко спутать
    if (f.kind === "date") continue;
    byValue.set(v, [...(byValue.get(v) ?? []), f]);
  }
  if (!byValue.size) return (line) => line;
  const used = new Map<string, number>();
  const values = [...byValue.keys()].sort((a, b) => b.length - a.length).map((v) => v.replace(/[.*+?^${}()|[\]\\]/gu, "\\$&").replace(/ /gu, "[ \\u00a0\\u202f]"));
  const re = new RegExp(`(?<![\\d,.])(?:${values.join("|")})(?![\\d]|,\\d)`, "gu");
  return (line) => {
    const out: ReactNode[] = [];
    let at = 0;
    for (const m of line.matchAll(re)) {
      const v = flat(m[0]);
      const list = byValue.get(v);
      if (!list) continue;
      const n = used.get(v) ?? 0;
      used.set(v, n + 1);
      const fact = list[Math.min(n, list.length - 1)];
      out.push(line.slice(at, m.index));
      out.push(
        <button
          key={`${m.index}-${fact.id}`}
          type="button"
          className="tz-num"
          onClick={(e) => {
            e.stopPropagation(); // число внутри окна раздела: нажатие — пруф, а не переход в раздел
            e.preventDefault();
            open(fact);
          }}
          title={fact.label}
        >
          {m[0]}
        </button>,
      );
      at = (m.index ?? 0) + m[0].length;
    }
    if (!out.length) return line;
    out.push(line.slice(at));
    return out;
  };
}

/** Строка с нажимаемыми числами и своим окошком пруфа — для строк вне ответа-текста (итог над карточками счетов). */
function Proved({ text, facts }: { text: string; facts: Fact[] }) {
  const [proof, setProof] = useState<Fact | null>(null);
  return (
    <>
      {proofsFor(facts, setProof)(text)}
      {proof ? <ProofCard fact={proof} facts={facts} onPick={setProof} onClose={() => setProof(null)} /> : null}
    </>
  );
}

/** Что за запрос — словами человека: «GET …/documents» → «список документов». */
function requestWords(request: string): string {
  const path = request.replace(/^\w+\s+/u, "");
  if (/\/balance/u.test(path)) return "остаток счёта";
  if (/\/documents\/[^/]+$/u.test(path)) return "документ";
  if (/\/documents/u.test(path)) return "список ваших документов";
  if (/\/counterparties/u.test(path)) return "справочник получателей";
  if (/\/ext\/credit-offers/u.test(path)) return "предложения по кредитам";
  if (/\/clients\/[^/]+$/u.test(path)) return "данные организации и её счета";
  return "данные";
}

/** «f1 + f2» → «сложил», «f1 − f2» → «вычел»: как посчитано, одним словом. */
function formulaWords(formula: string): string {
  if (/аннуитет/u.test(formula)) return "Посчитано по формуле равных платежей из суммы, ставки и срока.";
  const plus = formula.includes("+");
  const minus = /[−-]/u.test(formula);
  const times = /[×*]/u.test(formula);
  if (times) return "Посчитано из чисел ниже.";
  if (plus && !minus) return "Сложил числа ниже — каждое можно нажать и проверить.";
  if (minus && !plus) return "Вычел одно число из другого — каждое можно нажать и проверить.";
  return "Посчитано из чисел ниже — каждое можно нажать и проверить.";
}

/** Окошко пруфа: откуда число — сначала словами, ниже подробности запроса для проверки. Рисуется поверх всего экрана
 *  (через портал), чтобы не обрезаться внутри окна раздела в ответе. */
function ProofCard({ fact, facts, onPick, onClose }: { fact: Fact; facts: Fact[]; onPick: (f: Fact) => void; onClose: () => void }) {
  const byId = new Map(facts.map((f) => [f.id, f]));
  const unit = fact.unit ? ` ${fact.unit}` : "";
  const time = fact.at ? new Date(fact.at).toLocaleTimeString("ru-RU", { timeZone: "Europe/Minsk" }) : "";
  const source = fact.source ?? "bank";
  const said =
    source === "bank"
      ? `Это число прислал банк${fact.request ? ` в ответ на запрос «${requestWords(fact.request)}»` : ""}${time ? ` в ${time}` : ""}. Помощник его не менял.`
      : source === "calc"
        ? formulaWords(fact.formula ?? "")
        : source === "user"
          ? "Это число назвали вы — помощник взял его из вашего сообщения."
          : source === "registry"
            ? "Это число из реестра, который проверяет помощник."
            : "Это правило банка.";
  const formula = fact.formula
    ? fact.formula.split(/(f\d+)/u).map((part, i) => {
        const f = byId.get(part);
        return f ? (
          <button key={i} type="button" className="tz-num" onClick={() => onPick(f)} title={f.label}>
            {f.value}
          </button>
        ) : (
          <span key={i}>{part.replace(/аннуитет:\s*/u, "").replace(/\s+/gu, " ")}</span>
        );
      })
    : null;
  const parts = (fact.formula?.match(/f\d+/gu) ?? []).map((id) => byId.get(id)).filter((f): f is Fact => Boolean(f));
  const card = (
    <div className="tz-veil tz-veil--center tz-veil--proof" role="presentation" onClick={onClose}>
      <section className="tz-dialog tz-proof" role="dialog" aria-modal="true" aria-label={`Откуда число: ${fact.label}`} onClick={(e) => e.stopPropagation()}>
        <h2>{fact.label}</h2>
        <p className="tz-proof__value">
          {fact.value}
          {unit}
        </p>
        <p className="tz-proof__said">{said}</p>
        {formula ? (
          <>
            <p className="tz-proof__formula">
              {formula}
              <span> = {fact.value}</span>
            </p>
            {parts.length ? (
              <ul className="tz-proof__parts">
                {parts.map((f) => (
                  <li key={f.id}>
                    <button type="button" className="tz-num" onClick={() => onPick(f)}>
                      {f.value}
                      {f.unit ? ` ${f.unit}` : ""}
                    </button>{" "}
                    — {f.label.toLowerCase()}
                  </li>
                ))}
              </ul>
            ) : null}
          </>
        ) : null}
        {source === "bank" && (fact.request || fact.request_id) ? (
          <details className="tz-proof__tech">
            <summary>Подробности для проверки</summary>
            <dl className="tz-proof__rows">
              {fact.request ? (
                <>
                  <dt>Запрос</dt>
                  <dd>{fact.request.replace(/^(\w+) \/api\/v1/u, "$1 ")}</dd>
                </>
              ) : null}
              {fact.request_id ? (
                <>
                  <dt>X-Request-ID</dt>
                  <dd className="tz-proof__id">{fact.request_id}</dd>
                </>
              ) : null}
              <dt>В ответе банка</dt>
              <dd>{fact.raw}</dd>
            </dl>
          </details>
        ) : null}
        <div className="tz-dialog__actions">
          <button type="button" className="tz-link" onClick={onClose}>
            Понятно
          </button>
        </div>
      </section>
    </div>
  );
  const host = typeof document !== "undefined" ? (document.querySelector(".tz-frame") as HTMLElement | null) : null;
  return host ? createPortal(card, host) : card;
}

const PROOFS_ON = false;
const FOLD_AT = 6;
const FOLD_KEEP = 3;
const TOTAL_RE = /^(?:Итого|Всего|Итог)/u;

/** Ответ помощника: короткая фраза, родной элемент приложения, «что я сделал» свёрнуто. */
function BotMessage({ m, last, busy, onOption, onWhy, onSign, leave }: BotProps) {
  const tz = useTz();
  const lines = m.text.split("\n").filter(Boolean);
  const draft = m.doc ? tz.docs.find((d) => String(d.id) === m.doc?.id) : undefined;
  // фраза — первая строка; остальное либо показано окном в приложение, либо уходит в «подробнее»
  const found = m.found.map((id) => tz.docs.find((d) => d.id === id)).filter((d): d is Doc => Boolean(d));
  const win = windowOf(m, Boolean(draft), found);
  if (win) return <BotWithWindow m={m} win={win} last={last} busy={busy} onOption={onOption} onWhy={onWhy} onSign={onSign} leave={leave} />;
  const native = Boolean(m.money || (m.doc && draft) || m.why);
  const head = m.why ? "Объяснение открыто отдельным листом." : m.money ? (lines.find((l) => l.startsWith("Всего")) ?? lines[0]) : native ? lines[0] : null;
  // у черновика карточка уже показывает сумму, получателя, назначение и счёт; важные пояснения остаются строками
  const rest = m.doc && draft
    ? lines.slice(1).filter((l) => !/^(Платёж №|Назначение:|Счёт списания —)/.test(l))
    : native
      ? []
      : found.length > 0
        ? lines.filter((l, n) => n === 0 || !/^(№|Источник)/.test(l)) // найденное показано строками документов
        : lines;
  const warn = m.checks.filter((c) => c.result !== "passed");
  const passed = m.checks.filter((c) => c.result === "passed");
  return (
    <div className={`tz-msg tz-msg--bot${m.kind === "error" ? " tz-msg--bad" : ""}`}>
      {head ? (
        <p className="tz-msg__text">
          <Proved text={head} facts={m.facts ?? []} />
        </p>
      ) : null}
      {rest.length && !(m.doc && draft) ? <ReplyText text={rest.join("\n")} message={m} /> : null}
      {m.more.map((x) => (
        <p key={x} className="tz-msg__more">
          {x}
        </p>
      ))}
      {m.money ? <MoneyCards /> : null}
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
      {m.doc && draft ? <DraftCard doc={draft} /> : null}
      {m.doc && draft && rest.length ? <p className="tz-msg__more">{rest.join("\n")}</p> : null}
      {m.doc && !draft ? <p className="tz-msg__text">{lines.slice(1).join("\n")}</p> : null}
      {warn.map((c) => (
        <p key={c.code} className="tz-warn" data-result={c.result}>
          {c.text}
        </p>
      ))}
      {passed.length > 0 ? (
        <details className="tz-fold">
          <summary>Проверено: {passed.length}</summary>
          <ul>
            {passed.map((c) => (
              <li key={c.code}>{c.text}</li>
            ))}
          </ul>
        </details>
      ) : null}
      {m.doc ? (
        <div className="tz-msg__acts">
          <button type="button" className={m.alarm ? "tz-second" : "tz-primary"} disabled={busy} onClick={() => onSign(m.doc?.id ?? "")}>
            {m.alarm ? "Подписать после паузы" : "Подписать и отправить"}
          </button>
          {isRequest(m.doc.id) ? null : (
            <>
              <button type="button" className="tz-second" onClick={() => leave(`/tz/create/payment?doc=${m.doc?.id}`)}>
                Изменить
              </button>
              <button type="button" className="tz-link tz-center" onClick={() => leave(`/tz/documents/${m.doc?.id}`)}>
                Показать в документах
              </button>
            </>
          )}
        </div>
      ) : null}
      {found.length > 0 ? (
        <div className="tz-found-docs">
          {found.slice(0, 3).map((d) => (
            <DocRow key={d.id} doc={d} onOpen={() => leave(`/tz/documents/${d.id}`)} />
          ))}
          {found.length > 1 ? (
            <button type="button" className="tz-link tz-left" onClick={() => leave(`/tz/documents?ids=${found.map((d) => d.id).join(",")}`)}>
              Показать в документах: {found.length}
            </button>
          ) : null}
        </div>
      ) : null}
      {m.options.length > 0 ? (
        <div className="tz-msg__options">
          {m.options.map((o) => (
            <button key={o.id} type="button" className="tz-chip" disabled={busy} onClick={() => onOption(o)}>
              {o.label}
            </button>
          ))}
        </div>
      ) : null}
      {m.notes.length > 0 ? (
        <details className="tz-fold tz-fold--notes">
          <summary>Допущения: {m.notes.length}</summary>
          <ul>
            {m.notes.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
        </details>
      ) : null}
      {m.steps.length > 0 ? (
        <details className="tz-fold tz-did" aria-label="Что сделал помощник">
          <summary>
            Что я сделал · {m.steps.length} {m.steps.length === 1 ? "шаг" : m.steps.length < 5 ? "шага" : "шагов"}
          </summary>
          <ol>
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
        </details>
      ) : null}
      {last && m.kind !== "note" && !m.why && (m.steps.length > 0 || m.kind !== "answer") ? (
        <button type="button" className="tz-why" disabled={busy} onClick={onWhy}>
          {WHY}
        </button>
      ) : null}
      {m.why ? (
        <button type="button" className="tz-why" onClick={onWhy}>
          Открыть объяснение
        </button>
      ) : null}
    </div>
  );
}

/** Заявка банка («З-…»): не платёжное поручение организаторов — подпись через модуль подтверждения, правки в форме нет. */
export function isRequest(id: string): boolean {
  return /^Z\d+$/.test(id);
}

/** Имя для приветствия (запись 02.12 09:30, п. 4). У ИП — из названия: «ИП ВАСИН АЛЕКСАНДР СЕРГЕЕВИЧ» → «Александр»
 *  (руководитель в данных банка у ИП бывает чужой). У организации — имя руководителя. Имени нет — пусто. */
export function firstName(client: { name?: string; type?: { nameShort?: string | null; description?: string | null } | null; contacts?: { chiefName?: string | null } | null } | null | undefined): string {
  if (!client) return "";
  const name = (client.name ?? "").trim();
  const ip = /^(ИП|ИНДИВИДУАЛЬНЫЙ ПРЕДПРИНИМАТЕЛЬ)\s/i.test(name) || /^ИП$/i.test(client.type?.nameShort ?? "");
  const person = ip ? name.replace(/^(ИП|ИНДИВИДУАЛЬНЫЙ ПРЕДПРИНИМАТЕЛЬ)\s+/i, "") : (client.contacts?.chiefName ?? "");
  const word = person.trim().split(/\s+/)[1] ?? "";
  return /^[А-ЯЁа-яё-]{2,}$/.test(word) ? word[0].toUpperCase() + word.slice(1).toLowerCase() : "";
}

/** «Добрый день, Александр»; имени нет — без имени. */
function greeting(name: string): string {
  const h = new Date().getHours();
  const part = h < 5 ? "Доброй ночи" : h < 12 ? "Доброе утро" : h < 18 ? "Добрый день" : "Добрый вечер";
  return name ? `${part}, ${name}` : part;
}

/** Плитки 2×2 пустого экрана — из состояния клиента: есть документы на подпись — первая плитка о них. */
function tiles(toSign: number): [string, string, string][] {
  return [
    ["Сколько у меня денег?", "coins", "Сколько у меня денег?"],
    toSign > 0 ? [`На подпись: ${toSign}`, "sign", ""] : ["Где мой платёж?", "docs", "Где мой платёж?"],
    ["Повторить платёж", "repeat", "Повтори последний платёж"],
    ["Траты за месяц", "statement", "Сколько я потратил в этом месяце?"],
  ];
}

function isoOf(ddmmyyyy: string): string {
  const [d, mo, y] = ddmmyyyy.split(".");
  return `${y}-${mo}-${d}`;
}

/** Действие интерфейса из ответа: какой экран показать окном, с какими параметрами и что подсветить. Без окна —
 *  вопросы не по теме, «почему», расчёты «хватит ли» и ошибки (запись 02.12 07:40, А). */
const STATS_OPS = ["tz_spending", "analyze_spending", "get_spending_trends", "find_savings"];

export function windowOf(m: Bot, hasDraft: boolean, found: Doc[]): Win | null {
  if (m.kind === "error" || m.kind === "refusal" || m.why) return null;
  if (m.money) return { kind: "money" };
  if (m.link) return { kind: "screen", to: m.link };
  if (m.doc && hasDraft) {
    const source = [...m.text.matchAll(/№\s?(\d{5,})/g)].map((x) => x[1]).find((n) => n !== m.doc?.id);
    return { kind: "draft", id: m.doc.id, from: source };
  }
  if (found.length > 0) return { kind: "docs", ids: found.map((d) => d.id) };
  if ((m.ops ?? []).some((op) => STATS_OPS.includes(op))) {
    // траты, категории, «больше обычного» — в статистику с тем же периодом (запись 02.12 13:55, п. 2)
    const dates = [...m.text.matchAll(/(\d{2}\.\d{2}\.\d{4})/g)].map((x) => isoOf(x[1]));
    return { kind: "screen", to: dates.length >= 2 ? `/tz/stats?from=${dates[0]}&to=${dates[1]}` : "/tz/stats" };
  }
  return null;
}

/** Ответ с переходом (запись 02.12 11:45, п. 5): ответ полностью текстом — суммы, номера, статусы, даты; под ним
 *  действия и одна кнопка «Перейти в …» в нужный раздел с тем же отбором. Строка источника — тихой строкой ниже. */
function BotWithWindow({ m, win, last, busy, onOption, onWhy, onSign, leave }: BotProps & { win: Win }) {
  const lines = m.text.split("\n").filter(Boolean);
  const source = lines.filter((l) => l.startsWith("Источник"));
  const body = lines.filter((l) => !l.startsWith("Источник"));
  const warn = m.checks.filter((c) => c.result !== "passed");
  const passed = m.checks.filter((c) => c.result === "passed");
  return (
    <div className="tz-msg tz-msg--bot tz-msg--win">
      <ReplyText text={body.join("\n")} message={m} />
      {m.more.map((x) => (
        <p key={x} className="tz-msg__more">
          {x}
        </p>
      ))}
      {source.length ? <p className="tz-msg__src">{source.join(" ")}</p> : null}
      {warn.map((c) => (
        <p key={c.code} className="tz-warn" data-result={c.result}>
          {c.text}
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
      {win.kind === "draft" ? (
        <div className="tz-msg__acts">
          <button type="button" className={m.alarm ? "tz-second" : "tz-primary"} disabled={busy} onClick={() => onSign(win.id)}>
            {m.alarm ? "Подписать после паузы" : "Подписать и отправить"}
          </button>
          <button type="button" className="tz-second" onClick={() => leave(`/tz/create/payment?doc=${win.id}`)}>
            Изменить
          </button>
        </div>
      ) : null}
      <GoButton win={win} />
      {passed.length > 0 ? (
        <details className="tz-fold">
          <summary>Проверено: {passed.length}</summary>
          <ul>
            {passed.map((c) => (
              <li key={c.code}>{c.text}</li>
            ))}
          </ul>
        </details>
      ) : null}
      {m.options.length > 0 ? (
        <div className="tz-msg__options">
          {m.options.map((o) => (
            <button key={o.id} type="button" className="tz-chip" disabled={busy} onClick={() => onOption(o)}>
              {o.label}
            </button>
          ))}
        </div>
      ) : null}
      <div className="tz-msg__pills">
        {m.steps.length > 0 ? (
          <details className="tz-fold tz-did tz-pill" aria-label="Что сделал помощник">
            <summary>Что я сделал · {m.steps.length}</summary>
            <ol>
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
          </details>
        ) : null}
        {last ? (
          <button type="button" className="tz-why tz-pill" disabled={busy} onClick={onWhy}>
            {WHY}
          </button>
        ) : null}
      </div>
    </div>
  );
}

/** Остатки — те же карточки счетов, что на главной: номер, вид счёта, сумма крупно. */
function MoneyCards() {
  const tz = useTz();
  const shown = tz.accounts.filter((a) => a.listed);
  return (
    <div className="tz-mini-accs">
      {shown.map((a) => {
        const b = tz.balances[a.number];
        return (
          <button key={a.number} type="button" className="tz-mini-acc" onClick={() => undefined} tabIndex={-1}>
            <small>{accountTitle(a)}</small>
            <strong>{b && "amount" in b ? `${money(b.amount)} BYN` : b && "failed" in b ? "Остаток недоступен" : "—"}</strong>
            <span>{iban(a.number).slice(-9)}</span>
          </button>
        );
      })}
    </div>
  );
}

/** Черновик — как последний шаг формы: получатель, счёт, сумма крупно, назначение, счёт списания. */
function DraftCard({ doc }: { doc: Doc }) {
  return (
    <div className="tz-draft">
      <p className="tz-draft__kind">
        {DOC_TITLE} № {doc.id}
      </p>
      <p className="tz-draft__sum">
        {money(attr(doc, A.amount))} <small>BYN</small>
      </p>
      <dl>
        <dt>Получатель</dt>
        <dd>{attr(doc, A.payee)}</dd>
        <dt>Счёт получателя</dt>
        <dd>{iban(attr(doc, A.payeeAccount))}</dd>
        <dt>Назначение</dt>
        <dd>{attr(doc, A.purpose)}</dd>
        <dt>Со счёта</dt>
        <dd>{iban(attr(doc, A.account))}</dd>
      </dl>
    </div>
  );
}

/** Строка документа — как в «Документах»: статус, сумма, получатель; нажатие — карточка. */
function DocRow({ doc, onOpen }: { doc: Doc; onOpen: () => void }) {
  return (
    <button type="button" className="tz-docrow" onClick={onOpen}>
      <span>
        <StatusLine doc={doc} />
        <strong>{attr(doc, A.payee)}</strong>
        <small>
          № {doc.id} · {attr(doc, A.date)}
        </small>
      </span>
      <b>{money(attr(doc, A.amount))} BYN</b>
    </button>
  );
}

/** «Почему ты так решил?» — лист из трёх частей; запросы к банку короткими строками, полный путь — по нажатию. */
/** «Счета получателя: У ООО Бета счетов: 1» → «У ООО Бета счетов: 1»: шаг словами, без служебной рубрики. */
function humanStep(line: string): string {
  const m = /^([А-ЯЁ][^:]{2,28}):\s+(.+)$/.exec(line);
  return m && /^[А-ЯЁA-Z«]/.test(m[2]) ? m[2] : line;
}

function WhySheet({ why, onClose }: { why: Why; onClose: () => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const calls = why.got.filter((line) => requestLine(line));
  const facts = why.got.filter((line) => !requestLine(line));
  return (
    <Sheet title="Почему я так решил" onClose={onClose}>
      <p className="tz-why__about">{why.about}</p>
      {/* шагами по-человечески (запись 02.12 07:30, блок 3, п. 5); запросы к банку — свёрнуты */}
      <h3 className="tz-why__head">Как я решал</h3>
      <ol className="tz-why__steps">
        {why.derived.map((line) => (
          <li key={line}>{humanStep(line)}</li>
        ))}
      </ol>
      {facts.length > 0 ? (
        <>
          <h3 className="tz-why__head">Что взял из банка</h3>
          <ul className="tz-why__list">
            {facts.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </>
      ) : null}
      <h3 className="tz-why__head">Что предположил и чего нет в данных</h3>
      <ul className="tz-why__list">
        {[...why.assumed, ...why.tail].map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      {calls.length > 0 ? (
        <details className="tz-why__calls">
          <summary>Показать запросы к банку: {calls.length}</summary>
          <ul className="tz-why__list">
            {calls.map((line) => {
              const call = requestLine(line);
              return (
                <li key={line}>
                  <button type="button" className="tz-why__call" aria-expanded={open === line} onClick={() => setOpen(open === line ? null : line)}>
                    {call?.short}
                  </button>
                  {open === line ? <code>{call?.full}</code> : null}
                </li>
              );
            })}
          </ul>
        </details>
      ) : null}
    </Sheet>
  );
}

const INTRO: [string, string, string][] = [
  ["spark", "Помощник в банке", "Спросите о деньгах и платежах или поручите дело — словами, голосом или фото счёта."],
  ["docs", "Ответ — с окном в раздел", "В ответе — экран приложения с тем, что нашёл помощник. Нажмите окно — откроется сам раздел."],
  ["shield", "Подписываете только вы", "Помощник готовит черновик. Деньги уходят только после вашего кода, а ваши данные защищены."],
];

/** Знакомство поверх экрана: три подсказки, «Далее» и «Пропустить». */
function Intro({ onDone }: { onDone: () => void }) {
  const box = useRef<HTMLElement>(null);
  const [step, setStep] = useState(0);
  useModal(box, onDone);
  const [icon, title, text] = INTRO[step];
  return (
    <div className="tz-veil tz-veil--center" role="presentation">
      <section ref={box} tabIndex={-1} className="tz-dialog tz-intro" role="dialog" aria-modal="true" aria-label="Знакомство с помощником">
        <span className="tz-intro__icon" aria-hidden="true">
          <Icon name={icon} size={28} />
        </span>
        <p className="tz-intro__step">
          {step + 1} из {INTRO.length}
        </p>
        <h2>{title}</h2>
        <p className="tz-intro__text">{text}</p>
        <div className="tz-intro__acts">
          <button type="button" className="tz-link" onClick={onDone}>
            Пропустить
          </button>
          <button type="button" className="tz-primary" onClick={() => (step + 1 < INTRO.length ? setStep(step + 1) : onDone())}>
            {step + 1 < INTRO.length ? "Далее" : "Начать"}
          </button>
        </div>
      </section>
    </div>
  );
}