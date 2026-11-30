import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import type { AgentApi, HandoffState } from "../api/agent";
import { ApiError } from "../api/errors";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import type { AgentResponse } from "../contracts/agent_response";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";

/**
 * Оценка ответа (docs/20, часть 2, п. 2): «хорошо» и «плохо», на «плохо» — одна строка «что не так». Уходит в раздел
 * «Оценки» пульта банка. Пульта в этом запуске нет (режим «попробуйте сами») — кнопок тоже нет.
 */
export function Rate({ answer, onCallHuman }: { answer: AgentResponse; onCallHuman?: () => void }) {
  const { api, session } = useSession();
  const [value, setValue] = useState<"good" | "bad" | null>(null);
  const [comment, setComment] = useState("");
  const [thanks, setThanks] = useState("");
  const [off, setOff] = useState(false);
  const token = session?.access_token ?? "";

  const rate = useCallback(
    async (next: "good" | "bad", text = "") => {
      setValue(next);
      try {
        const r = await api.agent.rate(token, answer.trace_id, next, text);
        if (next === "good" || text) setThanks(r.thanks);
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) setOff(true);
        else setValue(null);
      }
    },
    [api, token, answer.trace_id],
  );

  if (off) return null;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void rate("bad", comment.trim() || t("rate.no_comment"));
  };
  return (
    <div className="rate">
      <div className="rate__buttons" role="group" aria-label={t("rate.title")}>
        <button type="button" className="rate__btn" aria-pressed={value === "good"} aria-label={t("rate.good")} title={t("rate.good")} onClick={() => void rate("good")}>
          <Icon name="thumb-up" size={16} />
        </button>
        <button type="button" className="rate__btn" aria-pressed={value === "bad"} aria-label={t("rate.bad")} title={t("rate.bad")} onClick={() => void rate("bad")}>
          <Icon name="thumb-down" size={16} />
        </button>
      </div>
      {thanks ? (
        <p className="rate__thanks" role="status">
          {thanks}
        </p>
      ) : value === "bad" ? (
        <form className="rate__form" onSubmit={submit}>
          <input className="rate__input" value={comment} maxLength={500} aria-label={t("rate.what")} placeholder={t("rate.what")} onChange={(e) => setComment(e.target.value)} />
          <button type="submit" className="rate__send">
            {t("rate.send")}
          </button>
          {onCallHuman ? (
            <button type="button" className="rate__send" onClick={onCallHuman}>
              {t("handoff.call")}
            </button>
          ) : null}
        </form>
      ) : null}
    </div>
  );
}

const POLL_MS = 3000;

export interface HandoffChat {
  state: HandoffState;
  active: boolean;
  call: () => void;
  say: (text: string) => Promise<void>;
}

const NONE: HandoffState = { status: "none", operator: "", messages: [] };

/** Разговор с сотрудником банка в той же ленте (docs/20, часть 2, п. 1): опрос, пока обращение открыто. */
export function useHandoff(agent: AgentApi, token: string, sessionId: string | null | undefined, lastAnswer: AgentResponse | undefined): HandoffChat {
  const [state, setState] = useState<HandoffState>(NONE);
  const [watch, setWatch] = useState(false);
  const seen = useRef(0);
  const apply = useCallback((next: HandoffState) => {
    setState((prev) => {
      const same = prev.id === next.id;
      const known = same ? prev.messages : [];
      const fresh = next.messages.filter((m) => !known.some((k) => k.n === m.n));
      const messages = [...known, ...fresh];
      seen.current = messages.length ? messages[messages.length - 1].n : 0;
      return { ...next, messages };
    });
    setWatch(next.status === "waiting" || next.status === "active");
  }, []);
  // разговор открыт заново или сменился: один раз узнаём, нет ли уже сотрудника на связи
  useEffect(() => {
    seen.current = 0;
    setState(NONE);
    setWatch(false);
    if (!sessionId || !token) return undefined;
    let alive = true;
    agent
      .handoff(token, sessionId, 0)
      .then((s) => {
        if (alive && s.status !== "none" && s.status !== "closed") apply(s);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [agent, token, sessionId, apply]);
  const asked = lastAnswer?.steps?.some((s) => s.operation === "handoff_to_operator" && s.status === "ok") ?? false;
  useEffect(() => {
    if (asked) setWatch(true);
  }, [asked, lastAnswer?.trace_id]);
  useEffect(() => {
    if (!watch || !sessionId) return undefined;
    let alive = true;
    const ask = () => {
      agent
        .handoff(token, sessionId, seen.current)
        .then((s) => {
          if (alive && s.status !== "none") apply(s);
        })
        .catch((err: unknown) => {
          if (alive && err instanceof ApiError && err.status === 404) setWatch(false);
        });
    };
    ask();
    const timer = window.setInterval(ask, POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [watch, agent, token, sessionId, apply]);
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
  return { state, active: state.status === "active", call, say };
}

/** Лента разговора с сотрудником: кто на связи, его слова и слова клиента. */
export function HandoffFeed({ chat }: { chat: HandoffChat }) {
  const { state } = chat;
  if (state.status === "none") return null;
  return (
    <section className="handoff" aria-label={t("handoff.title")} aria-live="polite">
      {state.status === "waiting" ? (
        <p className="handoff__line">
          <Icon name="clock" size={16} />
          <span>{t("handoff.waiting")}</span>
        </p>
      ) : null}
      {state.messages.map((m) =>
        m.author === "system" ? (
          <p key={m.n} className="handoff__line">
            {m.text}
          </p>
        ) : (
          <div key={m.n} className="handoff__msg" data-author={m.author}>
            {m.author === "operator" ? <span className="handoff__who">{t("handoff.who", { name: m.name || state.operator })}</span> : null}
            <p className="handoff__text">
              <BankText value={m.text} />
            </p>
          </div>
        ),
      )}
    </section>
  );
}
