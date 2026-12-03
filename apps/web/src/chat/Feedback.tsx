import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import type { AgentApi, HandoffState } from "../api/agent";
import { ApiError } from "../api/errors";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import type { AgentResponse } from "../contracts/agent_response";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";
import "./feedback.css";

/** Разговор с сотрудником, как его отдаёт сервис: когда сотрудник вошёл и прошлые разговоры этого же чата. */
type Talk = HandoffState & { started_at?: string; past?: Talk[] };

const NONE: Talk = { status: "none", operator: "", messages: [] };

// Законченный разговор с сотрудником стоит в ленте там, где шёл, — под ответом, после которого сотрудник вошёл: новые
// ответы помощника идут ниже него, а не выше. Ключ — trace_id ответа.
const answers = new Map<string, string>(); // trace_id → время ответа: для разговора, открытого заново
let placed: ReadonlyMap<string, Talk[]> = new Map();
const listeners = new Set<() => void>();

function setPlaced(next: ReadonlyMap<string, Talk[]>): void {
  placed = next;
  for (const tell of listeners) tell();
}

function place(traceId: string, talk: Talk): void {
  if (!talk.messages.length) return;
  const next = new Map(placed);
  next.set(traceId, [...(next.get(traceId) ?? []).filter((x) => x.id !== talk.id), talk]);
  setPlaced(next);
}

function isPlaced(id: string | undefined): boolean {
  return [...placed.values()].some((list) => list.some((x) => x.id === id));
}

/** Последний ответ, который был до этого времени. */
function answerBefore(at: string | undefined): string | null {
  const moment = at ? Date.parse(at) : Number.NaN;
  let found: string | null = null;
  let best = Number.NEGATIVE_INFINITY;
  for (const [id, when] of answers) {
    const time = Date.parse(when);
    if (!Number.isNaN(moment) && time <= moment && time >= best) {
      found = id;
      best = time;
    }
  }
  return found;
}

function subscribe(tell: () => void): () => void {
  listeners.add(tell);
  return () => listeners.delete(tell);
}

/**
 * Оценка ответа (docs/20, часть 2, п. 2): «хорошо» и «плохо», на «плохо» — одна строка «что не так». Уходит в раздел
 * «Оценки» пульта банка. Пульта в этом запуске нет (режим «попробуйте сами») — кнопок тоже нет. Помощник не справился или
 * выключен — рядом сразу кнопка «Позвать сотрудника».
 */
export function Rate({ answer, onCallHuman }: { answer: AgentResponse; onCallHuman?: () => void }) {
  const { api, session } = useSession();
  return <AnswerFeedback answer={answer} token={session?.access_token ?? ""} agent={api.agent} onCallHuman={onCallHuman} />;
}

export function AnswerFeedback({ answer, token, agent, onCallHuman }: {
  answer: Pick<AgentResponse, "trace_id" | "kind"> & Partial<Pick<AgentResponse, "created_at" | "refusal">>;
  token: string;
  agent: Pick<AgentApi, "rate">;
  onCallHuman?: () => void;
}) {
  const [value, setValue] = useState<"good" | "bad" | null>(null);
  const [comment, setComment] = useState("");
  const [thanks, setThanks] = useState("");
  const [off, setOff] = useState(false);
  const traceId = answer.trace_id;
  const time = answer.created_at ?? "";

  useEffect(() => {
    answers.set(traceId, time);
    return () => {
      answers.delete(traceId);
    };
  }, [traceId, time]);

  const rate = useCallback(
    async (next: "good" | "bad", text: string | null = null) => {
      setValue(next);
      try {
        const r = await agent.rate(token, traceId, next, text ?? "");
        if (next === "good" || text !== null) setThanks(r.thanks);
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) setOff(true);
        else setValue(null);
      }
    },
    [agent, token, traceId],
  );

  const past = <PastTalks traceId={traceId} />;
  if (off) return past;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void rate("bad", comment.trim());
  };
  const stuck = answer.kind === "error" || answer.refusal?.code === "assistant_disabled";
  const form = value === "bad" && !thanks;
  const call = onCallHuman ? (
    <button type="button" className="rate__send" onClick={onCallHuman}>
      {t("handoff.call")}
    </button>
  ) : null;
  return (
    <>
      <div className="rate">
        <div className="rate__buttons" role="group" aria-label={t("rate.title")}>
          <button type="button" className="rate__btn" aria-pressed={value === "good"} aria-label={t("rate.good")} title={t("rate.good")} onClick={() => void rate("good")}>
            <Icon name="thumb-up" size={16} />
          </button>
          <button type="button" className="rate__btn" aria-pressed={value === "bad"} aria-label={t("rate.bad")} title={t("rate.bad")} onClick={() => void rate("bad")}>
            <Icon name="thumb-down" size={16} />
          </button>
          {onCallHuman && !form && (!stuck || thanks) ? (
            <button type="button" className="rate__btn" aria-label={t("handoff.call")} title={t("handoff.call")} onClick={onCallHuman}>
              <Icon name="user" size={16} />
            </button>
          ) : null}
        </div>
        {thanks ? (
          <p className="rate__thanks" role="status">
            {thanks}
          </p>
        ) : form ? (
          <form className="rate__form" onSubmit={submit}>
            <input className="rate__input" value={comment} maxLength={500} aria-label={t("rate.what")} placeholder={t("rate.what")} onChange={(e) => setComment(e.target.value)} />
            <button type="submit" className="rate__send">
              {t("rate.send")}
            </button>
            {call}
          </form>
        ) : stuck ? (
          call
        ) : null}
      </div>
      {past}
    </>
  );
}

const POLL_MS = 3000;

export interface HandoffChat {
  state: HandoffState;
  active: boolean;
  call: () => void;
  say: (text: string) => Promise<void>;
  /** Показать сотруднику личные данные или скрыть их снова (03.12): решает только клиент. */
  reveal?: (show: boolean) => void;
}

/**
 * Разговор с сотрудником банка в той же ленте (docs/20, часть 2, п. 1). После каждого ответа один раз узнаём, не позвал ли
 * помощник сотрудника сам (клиент попросил словами или помощник не справился); пока обращение открыто — спрашиваем по кругу.
 */
export function useHandoff(agent: Pick<AgentApi, "handoff" | "callHuman" | "sayToHuman"> & Partial<Pick<AgentApi, "revealToHuman">>, token: string, sessionId: string | null | undefined, lastAnswer: Pick<AgentResponse, "trace_id"> | undefined): HandoffChat {
  const [state, setState] = useState<Talk>(NONE);
  const [watch, setWatch] = useState(false);
  const now = useRef<Talk>(NONE);
  const anchor = useRef<string | null>(null); // ответ, после которого сотрудник вошёл в разговор
  const last = useRef<string | null>(null);
  const first = useRef(true);
  const off = useRef(false); // пульта в этом запуске нет: спрашивать некого
  const traceId = lastAnswer?.trace_id ?? null;
  last.current = traceId;

  const show = useCallback((next: Talk) => {
    now.current = next;
    setState(next);
    setWatch(next.status === "waiting" || next.status === "active");
  }, []);

  /** Законченный разговор — на своё место в ленте; под последним ответом он остаётся как есть. */
  const settle = useCallback(() => {
    const done = now.current;
    if (done.status !== "closed") return;
    const where = anchor.current ?? answerBefore(done.started_at);
    if (where && where !== last.current) {
      place(where, done);
      anchor.current = null;
      show(NONE);
    }
  }, [show]);

  const apply = useCallback(
    (next: Talk) => {
      for (const old of next.past ?? []) {
        const where = old.id === now.current.id || isPlaced(old.id) ? null : answerBefore(old.started_at);
        if (where) place(where, old);
      }
      if (next.status === "none") return;
      const same = now.current.id === next.id;
      if (!same && now.current.status === "closed") {
        place(anchor.current ?? last.current ?? "", now.current);
        anchor.current = null;
      }
      const known = same ? now.current.messages : [];
      const messages = [...known, ...next.messages.filter((m) => !known.some((k) => k.n === m.n))];
      if (next.status === "active" && !anchor.current) anchor.current = last.current;
      const changed = !same || now.current.status !== next.status || messages.length !== known.length;
      if (changed) show({ ...next, messages });
      if (next.status === "closed") settle();
    },
    [settle, show],
  );

  const seen = () => {
    const known = now.current.messages;
    return known.length ? known[known.length - 1].n : 0;
  };

  const ask = useCallback(async () => {
    if (!sessionId || !token || off.current) return;
    try {
      const whole = first.current;
      const got = (await agent.handoff(token, sessionId, whole ? 0 : seen())) as Talk;
      first.current = false;
      apply(got);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        off.current = true;
        setWatch(false);
      }
    }
  }, [agent, token, sessionId, apply]);

  // разговор открыт заново или сменился
  useEffect(() => {
    first.current = true;
    off.current = false;
    anchor.current = null;
    setPlaced(new Map());
    show(NONE);
  }, [sessionId, token, show]);
  // пришёл ответ: помощник мог позвать сотрудника сам; законченный разговор уходит на своё место
  useEffect(() => {
    if (!traceId) return;
    settle();
    void ask();
  }, [traceId, ask, settle]);
  useEffect(() => {
    if (!watch) return undefined;
    const timer = window.setInterval(() => void ask(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [watch, ask]);

  const call = useCallback(() => {
    if (!sessionId) return;
    agent
      .callHuman(token, sessionId)
      .then(apply)
      .catch(() => undefined);
  }, [agent, token, sessionId, apply]);
  const say = useCallback(
    async (text: string) => {
      if (!sessionId) return;
      apply(await agent.sayToHuman(token, sessionId, text));
    },
    [agent, token, sessionId, apply],
  );
  const reveal = useCallback(
    (show: boolean) => {
      if (!sessionId || !agent.revealToHuman) return;
      agent
        .revealToHuman(token, sessionId, show)
        .then((next) => apply({ ...next, messages: next.messages ?? [] }))
        .catch(() => undefined);
    },
    [agent, token, sessionId, apply],
  );
  return { state, active: state.status === "active", call, say, reveal: agent.revealToHuman ? reveal : undefined };
}

function Messages({ talk }: { talk: HandoffState }) {
  return (
    <>
      {talk.messages.map((m, i) =>
        m.author === "system" ? (
          <p key={m.n} className="handoff__line">
            {m.text}
          </p>
        ) : (
          <div key={m.n} className="handoff__msg" data-author={m.author}>
            {m.author === "operator" && !(talk.messages[i - 1]?.author === "operator" && talk.messages[i - 1]?.name === m.name) ? (
              <span className="handoff__who">
                <Icon name="user" size={16} />
                <span>{t("handoff.who", { name: m.name || talk.operator })}</span>
              </span>
            ) : null}
            <p className="handoff__text">
              <BankText value={m.text} />
            </p>
          </div>
        ),
      )}
    </>
  );
}

/** Законченные разговоры с сотрудником под ответом, после которого они шли. */
function PastTalks({ traceId }: { traceId: string }) {
  const all = useSyncExternalStore(subscribe, () => placed);
  const mine = all.get(traceId);
  if (!mine?.length) return null;
  return (
    <>
      {mine.map((talk) => (
        <section key={talk.id} className="handoff handoff--past" aria-label={t("handoff.title")}>
          <Messages talk={talk} />
        </section>
      ))}
    </>
  );
}

/** Лента разговора с сотрудником: кто на связи, его слова и слова клиента. */
export function HandoffFeed({ chat }: { chat: HandoffChat }) {
  const { state } = chat;
  const box = useRef<HTMLElement>(null);
  const count = state.messages.length;
  // новое сообщение видно без прокрутки руками: лента держится за начало последнего ответа, а разговор идёт ниже него
  useEffect(() => {
    if (state.status === "active" && count) box.current?.lastElementChild?.scrollIntoView?.({ block: "nearest" });
  }, [count, state.status]);
  if (state.status === "none") return null;
  return (
    <section className="handoff" aria-label={t("handoff.title")} aria-live="polite" ref={box}>
      {state.status === "waiting" ? (
        <p className="handoff__line">
          <Icon name="clock" size={16} />
          <span>{t("handoff.waiting")}</span>
        </p>
      ) : null}
      <Messages talk={state} />
      {chat.reveal && (state.status === "active" || state.status === "waiting") ? <Reveal state={state} reveal={chat.reveal} /> : null}
    </section>
  );
}

/** Данные клиента сотрудник видит только с его согласия: просьба оператора — выбор; без просьбы — переключатель. */
function Reveal({ state, reveal }: { state: HandoffState; reveal: (show: boolean) => void }) {
  if (state.reveal_asked) {
    return (
      <div className="handoff__reveal" role="group" aria-label={t("handoff.reveal_show")}>
        <button type="button" className="rate__send" onClick={() => reveal(true)}>
          {t("handoff.reveal_yes")}
        </button>
        <button type="button" className="rate__send" onClick={() => reveal(false)}>
          {t("handoff.reveal_no")}
        </button>
      </div>
    );
  }
  return (
    <div className="handoff__reveal">
      {!state.revealed ? <p className="handoff__line">{t("handoff.hidden_note")}</p> : null}
      <button type="button" className="rate__send" onClick={() => reveal(!state.revealed)}>
        {state.revealed ? t("handoff.reveal_hide") : t("handoff.reveal_show")}
      </button>
    </div>
  );
}
