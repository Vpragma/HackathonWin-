import { useCallback, useEffect, useRef, useState } from "react";
import type { AgentApi, ChatStreamEvent } from "../api/agent";
import { ApiError } from "../api/errors";
import type { AgentResponse, PlanStep, RequestState, StepRecord, StreamError, TurnRecord } from "../contracts/agent_response";
import { plainSpaces } from "../format/typo";
import { t } from "../texts";
import { DEFAULT_LIMIT, isTooLong, tooLongText } from "./limit";

/**
 * Одна реплика человека и всё, что помощник по ней прислал. Фаза:
 * streaming — идёт поток; recovering — связь прервалась, спрашиваем итог по trace_id (реплику повторно не шлём);
 * done — есть ответ; lost — итог узнать не удалось; failed — сообщение не ушло или сервис сообщил о сбое.
 */
export interface ChatTurn {
  key: string;
  text: string;
  /** Надпись нажатой кнопки, если уходит другая фраза («Оформить эту карту» → «Оформи карту «Обед»»): в ленте видно нажатое. */
  label?: string;
  /** Файл, приложенный к реплике: имя, размер и вид — для показа в реплике человека. */
  file?: { name: string; size: number; type: string };
  optionId?: string;
  /** Реплику надиктовали: пометка для журнала, на ответ не влияет. */
  voice?: boolean;
  askedAt: string;
  traceId?: string;
  state?: RequestState;
  plan: PlanStep[];
  steps: StepRecord[];
  answer?: AgentResponse;
  phase: "streaming" | "recovering" | "done" | "lost" | "failed";
  /** Сколько раз помощник ответил «ещё работаю» при восстановлении. */
  recoverTries: number;
  /** long — сообщение длиннее предела: повторять бесполезно, текст можно вернуть в поле. */
  failure?: { kind: "send" | "service" | "refused" | "long"; error?: StreamError; text?: string };
}

export interface UseChatOptions {
  agent: AgentApi;
  accessToken: string;
  onUnauthorized: () => void;
  /** Ответ пришёл: можно обновить данные банка (например, появился черновик). */
  onAnswer?: (answer: AgentResponse) => void;
  /** Паузы между вопросами «чем закончился запрос» после обрыва, мс. */
  recoverDelaysMs?: number[];
  storage?: Storage;
  /** Предел сообщения для этого входа. */
  maxMessage?: number;
}

/** Прошлый разговор этой вкладки: к нему можно вернуться из колонки слева. */
export interface PastDialog {
  id: string;
  title: string;
  turns: ChatTurn[];
}

/** Ответ `send`, когда реплика НЕ принята: текст обязан остаться у человека. */
export const NOT_SENT: Promise<void> = Promise.resolve();

const PAST_MAX = 8;
const SESSION_KEY = "hw.chat.session.v1";
/** Реплика, на которую ещё нет ответа: переживает перезагрузку страницы. Файл и код варианта в ней не лежат. */
const PENDING_KEY = "hw.chat.pending.v1";
const DEFAULT_DELAYS = [700, 1000, 1500, 2000, 3000, 3000, 5000, 5000, 5000];

let localSeq = 0;
/** Сколько реплик этой загрузки страницы ещё ждут ответа: переход внутри приложения их не прерывает. */
let inFlight = 0;

function upsertStep(steps: StepRecord[], step: StepRecord): StepRecord[] {
  const i = steps.findIndex((s) => s.id === step.id);
  if (i < 0) return [...steps, step];
  const next = steps.slice();
  next[i] = step;
  return next;
}

export function applyEvent(turn: ChatTurn, e: ChatStreamEvent): ChatTurn {
  switch (e.type) {
    case "state":
      return { ...turn, traceId: e.data.trace_id, state: e.data.state };
    case "plan":
      // План приходит целиком и при пересборке — снова целиком: рисуем заново.
      return { ...turn, plan: e.data.plan };
    case "step":
      return { ...turn, steps: upsertStep(turn.steps, e.data.step) };
    case "answer":
      return {
        ...turn,
        traceId: e.data.trace_id,
        answer: e.data,
        plan: e.data.plan?.length ? e.data.plan : turn.plan,
        steps: e.data.steps?.length ? e.data.steps : turn.steps,
        state: e.data.state ?? turn.state,
        phase: "done",
      };
    case "error":
      return { ...turn, phase: "failed", failure: { kind: "service", error: e.data } };
  }
}

/** Надписи нажатых кнопок по номеру хода: после перезагрузки в ленте то же, что человек нажал. Только в этой вкладке. */
const LABELS_KEY = "hw.chat.labels.v1";
const LABELS_MAX = 40;

function savedLabels(storage: Storage): Record<string, string> {
  try {
    const raw: unknown = JSON.parse(storage.getItem(LABELS_KEY) ?? "{}");
    return raw && typeof raw === "object" ? (raw as Record<string, string>) : {};
  } catch {
    return {};
  }
}

function saveLabel(storage: Storage, traceId: string, label: string): void {
  const all = Object.entries(savedLabels(storage)).filter(([id]) => id !== traceId);
  storage.setItem(LABELS_KEY, JSON.stringify(Object.fromEntries([...all, [traceId, label]].slice(-LABELS_MAX))));
}

function fromRecord(r: TurnRecord, labels: Record<string, string>): ChatTurn {
  return {
    key: `t${++localSeq}`,
    text: r.user_message,
    label: typeof labels[r.trace_id] === "string" ? labels[r.trace_id] : undefined,
    optionId: r.option_id ?? undefined,
    askedAt: r.created_at,
    traceId: r.trace_id,
    plan: r.response?.plan ?? [],
    steps: r.response?.steps ?? [],
    answer: r.response ?? undefined,
    phase: r.response ? "done" : "recovering",
    recoverTries: 0,
  };
}

function takePending(storage: Storage): { text: string; askedAt: string } | null {
  try {
    const raw = JSON.parse(storage.getItem(PENDING_KEY) ?? "null") as { text?: unknown; askedAt?: unknown } | null;
    storage.removeItem(PENDING_KEY);
    return raw && typeof raw.text === "string" && raw.text ? { text: raw.text, askedAt: String(raw.askedAt ?? "") } : null;
  } catch {
    return null;
  }
}

export function useChat({ agent, accessToken, onUnauthorized, onAnswer, recoverDelaysMs = DEFAULT_DELAYS, storage = sessionStorage, maxMessage = DEFAULT_LIMIT }: UseChatOptions) {
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(() => storage.getItem(SESSION_KEY));
  const [past, setPast] = useState<PastDialog[]>([]);
  const busyRef = useRef(false);
  const [busy, setBusy] = useState(false);
  // ход, который занимает разговор: освобождает его только он сам
  const busyKey = useRef<string | null>(null);
  const alive = useRef(true);
  // что осталось без ответа от прошлой загрузки страницы: читается один раз
  const unsent = useRef<{ text: string; askedAt: string } | null | undefined>(undefined);
  const callbacks = useRef({ onUnauthorized, onAnswer });
  callbacks.current = { onUnauthorized, onAnswer };

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const hold = useCallback((key: string) => {
    busyRef.current = true;
    busyKey.current = key;
    setBusy(true);
  }, []);
  const release = useCallback((key: string) => {
    if (busyKey.current !== key) return;
    busyRef.current = false;
    busyKey.current = null;
    if (alive.current) setBusy(false);
  }, []);

  const update = useCallback((key: string, fn: (t: ChatTurn) => ChatTurn) => {
    if (!alive.current) return;
    setTurns((all) => all.map((t) => (t.key === key ? fn(t) : t)));
  }, []);

  const rememberSession = useCallback(
    (id: string | undefined) => {
      if (!id) return;
      storage.setItem(SESSION_KEY, id);
      setSessionId(id);
    },
    [storage],
  );

  const handleError = useCallback((err: unknown) => {
    if (err instanceof ApiError && err.isUnauthorized) {
      callbacks.current.onUnauthorized();
      return true;
    }
    return false;
  }, []);

  /** Обрыв связи: спрашиваем итог по trace_id, пока помощник не ответит или не кончатся попытки. */
  const recover = useCallback(
    async (key: string, traceId: string) => {
      update(key, (t) => ({ ...t, phase: "recovering" }));
      for (let i = 0; i <= recoverDelaysMs.length; i++) {
        if (!alive.current) return;
        try {
          const answer = await agent.getTurn(accessToken, traceId);
          if (answer) {
            update(key, (t) => applyEvent(t, { type: "answer", data: answer }));
            rememberSession(answer.session_id);
            release(key);
            callbacks.current.onAnswer?.(answer);
            return;
          }
          update(key, (t) => ({ ...t, recoverTries: t.recoverTries + 1 }));
        } catch (err) {
          if (handleError(err)) return;
          // Сеть ещё не вернулась — пробуем снова после паузы.
        }
        if (i < recoverDelaysMs.length) await new Promise((r) => setTimeout(r, recoverDelaysMs[i]));
      }
      update(key, (t) => ({ ...t, phase: "lost" }));
    },
    [agent, accessToken, recoverDelaysMs, update, rememberSession, release, handleError],
  );

  /** Последняя реплика истории ещё без ответа («Работаю»): пока он не пришёл, разговор занят, как и при обычном ходе. */
  const resume = useCallback(
    (restored: ChatTurn[]) => {
      const last = restored[restored.length - 1];
      for (const turn of restored) {
        if (turn.phase !== "recovering" || !turn.traceId) continue;
        const main = turn === last && !busyRef.current;
        if (main) hold(turn.key);
        void recover(turn.key, turn.traceId).finally(() => release(turn.key));
      }
    },
    [recover, hold, release],
  );

  /**
   * Отправить реплику. `NOT_SENT` — она НЕ принята (идёт ответ, пусто): тот, кто звал, обязан оставить текст у человека.
   * Принята — реплика уже стоит в ленте, дальше с ней разбирается разговор.
   */
  const send = useCallback(
    (text: string, optionId?: string, file?: File, voice?: boolean, label?: string): Promise<void> => {
      const message = plainSpaces(text).trim(); // неразрывные пробелы подсказок — только для показа
      if ((!message && !optionId && !file) || busyRef.current) return NOT_SENT;
      const key = `t${++localSeq}`;
      hold(key);
      // «Повторить» после неудачи: та же реплика встаёт на место не ушедшей, а не второй раз
      setTurns((all) => all.filter((x) => x.failure?.kind !== "long" && !(x.failure?.kind === "send" && x.text === message && x.optionId === optionId)));
      const shown = file ? { name: file.name, size: file.size, type: file.type } : undefined;
      const turn: ChatTurn = { key, text: message, label: label && label !== message ? label : undefined, file: shown, optionId, voice: voice || undefined, askedAt: new Date().toISOString(), plan: [], steps: [], phase: "streaming", recoverTries: 0 };
      setTurns((all) => [...all, turn]);
      if (message && !file) storage.setItem(PENDING_KEY, JSON.stringify({ text: message, askedAt: turn.askedAt }));

      inFlight += 1;
      const run = async () => {
      let traceId: string | undefined;
      let answered = false;
      let serviceError = false;
      try {
        // файл счёта сначала ложится в разговор (вид проверяет сервис по содержимому), потом уходит реплика с ним
        let attachmentId: string | null = null;
        let session = sessionId;
        if (file) {
          const info = await agent.uploadAttachment(accessToken, file, session);
          attachmentId = info.attachment_id;
          session = info.session_id;
          rememberSession(info.session_id);
        }
        await agent.streamChat(accessToken, { message, session_id: session, option_id: optionId ?? null, channel: "web", attachment_id: attachmentId, ...(voice ? { voice } : {}) }, (e) => {
          if (e.type === "state") {
            traceId = e.data.trace_id;
            rememberSession(e.data.session_id);
            if (turn.label) saveLabel(storage, e.data.trace_id, turn.label);
          }
          if (e.type === "answer") {
            answered = true;
            traceId = e.data.trace_id;
            rememberSession(e.data.session_id);
            // ответ на экране — кнопки под ним живые сразу, не дожидаясь, пока сервер закроет соединение
            storage.removeItem(PENDING_KEY);
            queueMicrotask(() => release(key));
            callbacks.current.onAnswer?.(e.data);
          }
          if (e.type === "error") serviceError = true;
          update(key, (t) => applyEvent(t, e));
        });
        if (!answered && !serviceError) {
          if (traceId) await recover(key, traceId);
          else update(key, (t) => ({ ...t, phase: "failed", failure: { kind: "send" } }));
        }
      } catch (err) {
        if (!handleError(err)) {
          // Реплика могла дойти: если знаем её след — узнаём итог, а не отправляем заново.
          const said = err instanceof ApiError && err.status >= 400 && err.status < 500 ? err.said : "";
          if (traceId) await recover(key, traceId);
          // слишком длинно — правдой и с числами, а не «проверьте соединение»: повтор того же не поможет
          else if (isTooLong(err) && !file) update(key, (t) => ({ ...t, phase: "failed", failure: { kind: "long", text: tooLongText(message, maxMessage) } }));
          // отказ с объяснением (файл не подошёл, гостю таблицы нельзя) — его словами, а не «проверьте соединение»
          else if (said) update(key, (t) => ({ ...t, phase: "failed", failure: { kind: "refused", text: said } }));
          // сервер ответил, что банк молчит: его словами; про соединение — только когда ответа не было вовсе
          else if (err instanceof ApiError && err.told) update(key, (t) => ({ ...t, phase: "failed", failure: { kind: "send", text: err.told } }));
          else update(key, (t) => ({ ...t, phase: "failed", failure: { kind: "send" } }));
        }
      } finally {
        inFlight -= 1;
        if (busyKey.current === key) storage.removeItem(PENDING_KEY);
        release(key);
      }
      };
      return run();
    },
    [agent, accessToken, sessionId, storage, update, recover, rememberSession, hold, release, handleError, maxMessage],
  );

  /** После перезагрузки страницы — история диалога; незаконченные реплики дочитываем по trace_id. */
  useEffect(() => {
    const id = storage.getItem(SESSION_KEY);
    // страницу перезагрузили раньше ответа: сервер такой ход прекращает. Реплику не теряем и сами второй раз не шлём
    if (unsent.current === undefined) unsent.current = inFlight > 0 ? null : takePending(storage);
    const lost = unsent.current;
    const orphan: ChatTurn | null = lost ? { ...lost, key: `t${++localSeq}`, plan: [], steps: [], phase: "failed" as const, recoverTries: 0, failure: { kind: "send" as const, text: t("v7_sign.reloaded") } } : null;
    const keepOrphan = (restored: ChatTurn[]) => (orphan && !restored.some((r) => r.text === orphan.text && r.askedAt >= orphan.askedAt) ? [...restored, orphan] : restored);
    if (!id) {
      if (orphan) setTurns((now) => (now.length ? now : [orphan]));
      return;
    }
    let cancelled = false;
    const known = new Set(turns.map((x) => x.key)); // что было на экране до запроса истории — она и заменит
    agent.getSession(accessToken, id).then(
      (history) => {
        // пока история шла, человек мог начать новый разговор — её не показываем — или уже написать: реплика остаётся
        if (cancelled || storage.getItem(SESSION_KEY) !== id) return;
        const restored = (history.turns ?? []).map((r) => fromRecord(r, savedLabels(storage)));
        setTurns((now) => {
          // реплика, на которую ответ ещё идёт, на экране остаётся всегда
          const fresh = now.filter((x) => !known.has(x.key) || x.phase === "streaming");
          return [...keepOrphan(restored).filter((r) => !fresh.some((x) => x.traceId && x.traceId === r.traceId)), ...fresh];
        });
        resume(restored);
      },
      (err: unknown) => {
        if (cancelled || handleError(err)) return;
        // Диалог не нашёлся (например, другой вход) — начинаем новый.
        storage.removeItem(SESSION_KEY);
        setSessionId(null);
        if (orphan) setTurns((now) => (now.length ? now : [orphan]));
      },
    );
    return () => {
      cancelled = true;
    };
    // Только при входе: история нужна один раз.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accessToken]);

  /** Отложить текущий разговор в «Недавние»: первая реплика — его название. */
  const keep = useCallback(
    (list: PastDialog[]): PastDialog[] => {
      const title = turns.find((x) => x.text)?.text;
      if (!sessionId || !title) return list;
      return [{ id: sessionId, title, turns }, ...list.filter((x) => x.id !== sessionId)].slice(0, PAST_MAX);
    },
    [sessionId, turns],
  );

  const newDialog = useCallback(() => {
    if (busyRef.current) return;
    setPast(keep);
    storage.removeItem(SESSION_KEY);
    setSessionId(null);
    setTurns([]);
  }, [storage, keep]);

  /**
   * Вернуться к прошлому разговору: его реплики на экране, следующая реплика уйдёт в него же. В этой вкладке его нет
   * (перезагрузка, другое устройство) — история приходит с сервера; разговор забыт и там — начинается новый.
   */
  const openDialog = useCallback(
    (id: string) => {
      if (busyRef.current || storage.getItem(SESSION_KEY) === id) return;
      const wanted = past.find((x) => x.id === id);
      setPast((list) => keep(list).filter((x) => x.id !== id));
      storage.setItem(SESSION_KEY, id);
      setSessionId(id);
      setTurns(wanted?.turns ?? []);
      if (wanted) return;
      const here = () => alive.current && storage.getItem(SESSION_KEY) === id;
      agent.getSession(accessToken, id).then(
        (history) => {
          if (!here()) return;
          const restored = (history.turns ?? []).map((r) => fromRecord(r, savedLabels(storage)));
          // пока история шла, человек уже мог написать: его реплика остаётся под ней
          setTurns((now) => [...restored.filter((r) => !now.some((x) => x.traceId && x.traceId === r.traceId)), ...now]);
          resume(restored);
        },
        (err: unknown) => {
          if (!here() || handleError(err)) return;
          storage.removeItem(SESSION_KEY);
          setSessionId(null);
        },
      );
    },
    [agent, accessToken, past, storage, keep, resume, handleError],
  );

  return { turns, busy, send, sessionId, newDialog, past, openDialog };
}

/** Разговор, который открыт сейчас: вернувшись в прежний банк тем же гостем, человек видит его снова. */
export function chatSession(storage: Storage = sessionStorage): string | null {
  return storage.getItem(SESSION_KEY);
}

export function rememberChatSession(id: string, storage: Storage = sessionStorage): void {
  storage.setItem(SESSION_KEY, id);
}

export function clearChatSession(storage: Storage = sessionStorage): void {
  storage.removeItem(SESSION_KEY);
  storage.removeItem(LABELS_KEY);
  storage.removeItem(PENDING_KEY);
}
