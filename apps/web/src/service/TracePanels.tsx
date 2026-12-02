import { Fragment, useEffect, useState } from "react";
import { ApiError } from "../api/errors";
import type { JournalIntegrity } from "../api/agent";
import type { LlmExchange } from "../contracts/agent_response";
import type { JournalEvent } from "../contracts/journal";
import { BankText } from "../components/BankText";
import { useNarrow } from "../components/useNarrow";
import { plainLabels } from "../format/labels";
import { useSession } from "../session/SessionProvider";
import { hasAgentText, hasText, t, tAgent, type AgentTextKey } from "../texts";

type Load<T> = { status: "loading" } | { status: "missing" } | { status: "error" } | { status: "ready"; value: T };

function useLoad<T>(load: () => Promise<T>, deps: unknown[]): Load<T> {
  const { expire } = useSession();
  const [state, setState] = useState<Load<T>>({ status: "loading" });
  useEffect(() => {
    let alive = true;
    setState({ status: "loading" });
    load().then(
      (value) => alive && setState({ status: "ready", value }),
      (err: unknown) => {
        if (!alive) return;
        if (err instanceof ApiError && err.isUnauthorized) expire();
        else setState({ status: err instanceof ApiError && err.status === 404 ? "missing" : "error" });
      },
    );
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return state;
}

/** «10:41:03.120» — время события по Минску до миллисекунд. */
function clock(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const minsk = new Date(d.getTime() + 3 * 3600_000).toISOString();
  return minsk.slice(11, 23);
}

/** Время записи на телефоне: первая — часами, остальные — на сколько позже неё. */
function later(first: string, iso: string): string {
  const ms = Date.parse(iso) - Date.parse(first);
  if (!Number.isFinite(ms) || iso === first) return clock(iso).slice(0, 8);
  return ms < 1000 ? t("v6.later_ms", { ms: String(Math.max(0, Math.round(ms))) }) : t("v6.later_s", { s: (ms / 1000).toFixed(1).replace(".", ",") });
}

/** Имя операции словами: «get_balances» → «Остатки по счетам»; незнакомое — пусто. */
function toolTitle(name: string): string {
  const key = `operations.${name}.title`;
  return hasAgentText(key) ? tAgent(key as AgentTextKey) : "";
}

const TOOL = /\b[a-z]+(?:_[a-z0-9]+)+\b/g;
/** Служебная запись: «id=acc_1, kind=current», JSON — человеку её не показываем. */
const RAW = /(?:^|[\s,(;])[a-z_]+=\S|^\s*(?:\{|\[(?![A-ZА-ЯЁ_]+_\d+\]))/;

/** Строка журнала для человека: служебное убрано, операции названы словами. Сырьё целиком — по «Показать как есть». */
export function humanBrief(brief: string): string {
  if (RAW.test(brief)) return "";
  const words = brief.replace(TOOL, (name) => toolTitle(name) || "…");
  return /^[\s…,:;.]*$/.test(words) ? "" : words;
}

/** Слова записи — человеческими (пробное жюри 01.12): «статус SIGNED» → «Подписан», «уровень green» → «Нет замечаний». */
export function plainBrief(brief: string): string {
  const status = /^статус ([A-Z_]+)$/.exec(brief);
  if (status && hasAgentText(`doc_status.${status[1]}.label`)) return tAgent(`doc_status.${status[1]}.label` as AgentTextKey);
  const level = /^уровень (green|yellow|red)\b/.exec(brief);
  if (level) return t(`sign.recipient_check_levels.${level[1]}` as "sign.recipient_check_levels.green");
  if (LONG_TEMPLATE.test(brief)) return t(brief.includes("в список под ответом") ? "journal.long_answer_list" : "journal.long_answer");
  if (LONG_MODEL.test(brief)) return t("journal.long_model");
  return brief.replace(/^(?:answer|confirmation_required|clarification|refusal|error): /, "");
}

const LONG_TEMPLATE = /^шаблон длиннее предела/;
const LONG_MODEL = /^текст модели длиннее предела/;

/** Длина ответа — забота банка, а не «Внимание» для человека: ответ показан целиком. */
function plainStatus(e: JournalEvent): string {
  const brief = e.result_brief ?? "";
  return LONG_TEMPLATE.test(brief) || LONG_MODEL.test(brief) ? "ok" : (e.status ?? "ok");
}

const ACTORS = ["all", "user", "agent", "policy", "bank"] as const;
type ActorFilter = (typeof ACTORS)[number];

function word(prefix: string, key: string | null | undefined): string {
  const k = `${prefix}.${key ?? ""}`;
  return key && hasText(k) ? t(k) : (key ?? "");
}

/**
 * Журнал запроса (work/DESIGN.md, 6.17): события по порядку, у кого действие, ответ банка — под своим вызовом.
 * Персональные данные — метками, как в журнале; интерфейс их не раскрывает. Выгрузка — файл JSONL.
 */
export function TraceJournal({ traceId }: { traceId: string }) {
  const { api, session } = useSession();
  const token = session?.access_token ?? "";
  const state = useLoad(() => api.agent.getTrace(token, traceId), [api, token, traceId]);
  const [actor, setActor] = useState<ActorFilter>("all");
  const [exportError, setExportError] = useState(false);
  const [integrity, setIntegrity] = useState<JournalIntegrity | null>(null);
  const [checking, setChecking] = useState(false);
  const narrow = useNarrow();
  const [raw, setRaw] = useState(false);
  // слова человека дословно — в журнале их нет, их отдаёт только его же разговор (круг 2, А-53)
  const said = useLoad(() => api.agent.turnWords(token, traceId), [api, token, traceId]);
  const words = said.status === "ready" ? said.value.text : "";
  // надиктованная реплика: рядом со словами остаётся пометка журнала «ввод голосом»
  const spoken = tAgent("voice.journal");
  const own = (e: JournalEvent) => (e.result_brief === spoken ? `${words} · ${spoken}` : words);
  const briefOf = (e: JournalEvent) => (e.event === "user_message" && words ? own(e) : humanBrief(plainLabels(plainBrief(stateWord(e.result_brief ?? "")))));

  // «Проверить целостность» (docs/15, раздел 3): вся цепочка отпечатков и сверка с якорями — одной строкой
  async function verify() {
    setChecking(true);
    try {
      setIntegrity(await api.agent.verifyJournal(token));
    } catch {
      setIntegrity({ ok: false, records: 0, last_seq: 0, anchor_at: null, anchors_checked: [], breach: null, duration_ms: 0, line: t("journal.verify_failed"), note: "" });
    } finally {
      setChecking(false);
    }
  }

  async function download() {
    setExportError(false);
    try {
      const blob = await api.agent.exportTrace(token, traceId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `trace-${traceId}.jsonl`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      setExportError(true);
    }
  }

  // строка «Ответ банка» без единого слова человеку не нужна: она целиком — по «Показать как есть»
  const empty = (e: JournalEvent) => e.event === "bank_response" && (e.status ?? "ok") === "ok" && ["", "ok"].includes(briefOf(e));
  const shown = (list: JournalEvent[]) =>
    list.filter((e) => (actor === "all" || e.actor === actor || (actor === "agent" && e.actor === "system")) && (raw || !empty(e)));

  return (
    <div className="journal">
      <p className="journal__id">
        {t("journal.trace_id", { trace_id: "" })}
        <code>{traceId}</code>
      </p>
      <p className="journal__note">{t("journal.personal_data_note")}</p>
      <div className="journal__tools">
        <div className="segments" role="group" aria-label={t("journal.columns.actor")}>
          {ACTORS.map((a) => (
            <button key={a} type="button" className="segments__item" aria-pressed={actor === a} onClick={() => setActor(a)}>
              {a === "all" ? t("home.filter_all") : t(`journal.actors.${a}`)}
            </button>
          ))}
        </div>
        <button type="button" className="button button--text" onClick={() => void download()}>
          {t("journal.export")}
        </button>
        <button type="button" className="button button--secondary" onClick={() => void verify()} aria-busy={checking}>
          {t(checking ? "v6.verifying" : "journal.verify")}
        </button>
      </div>
      {checking ? (
        // «проверяю» и итог — на одном месте: нажал и сразу видно (круг 2, п. 2)
        <div className="journal__integrity" role="status" data-checking="true">
          <p className="journal__integrity-line">{t("v6.verifying_long")}</p>
        </div>
      ) : integrity ? (
        <div className="journal__integrity" role="status" data-ok={integrity.ok ? "true" : "false"}>
          <p className="journal__integrity-line">{integrity.line}</p>
          <p className="journal__note">{integrity.note}</p>
        </div>
      ) : null}
      {exportError ? (
        <p className="notice notice--danger" role="alert">
          {t("faults.error")}
        </p>
      ) : null}

      {state.status === "loading" ? <p role="status">{t("a11y.loading")}</p> : null}
      {state.status === "missing" || state.status === "error" ? <p className="empty">{t("journal.empty")}</p> : null}
      {state.status === "ready" ? (
        state.value.length === 0 ? (
          <p className="empty">{t("journal.empty")}</p>
        ) : shown(state.value).length === 0 ? (
          <p className="empty">{t("v6.none_by_filter")}</p>
        ) : narrow && !raw ? (
          <ol className="journal__list">
            {shown(state.value).map((e) => {
              const brief = briefOf(e);
              const status = plainStatus(e);
              return (
                <li key={e.event_id} className="journal__item" data-actor={e.actor} data-event-status={status}>
                  <p className="journal__line">
                    <span className="journal__event">{word("journal.events", e.event)}</span>
                    <time className="num" dateTime={e.ts}>
                      {later(state.value[0].ts, e.ts)}
                    </time>
                  </p>
                  <p className="journal__sub">
                    <span className="journal__who">{word("journal.actors", e.actor)}</span>
                    {brief ? (
                      <>
                        {" · "}
                        <BankText value={brief} />
                      </>
                    ) : null}
                    {status === "ok" ? null : <b className="journal__status"> {word("journal.statuses", status)}</b>}
                  </p>
                </li>
              );
            })}
          </ol>
        ) : (
          <table className="journal__table">
            <thead>
              <tr>
                <th scope="col">{t("journal.columns.time")}</th>
                <th scope="col">{t("journal.columns.actor")}</th>
                <th scope="col">{t("journal.columns.event")}</th>
                <th scope="col">{t("journal.columns.operation")}</th>
                <th scope="col">{t("journal.columns.result")}</th>
                <th scope="col">{t("journal.columns.status")}</th>
                <th scope="col">{t("journal.columns.duration")}</th>
              </tr>
            </thead>
            <tbody>
              {shown(state.value)
                .map((e: JournalEvent) => (
                  <tr key={e.event_id} data-actor={e.actor} data-status={undefined} data-event-status={raw ? (e.status ?? "ok") : plainStatus(e)} data-child={e.parent_id ? "true" : undefined}>
                    <td className="num">{clock(e.ts)}</td>
                    <td>{word("journal.actors", e.actor)}</td>
                    <td>{word("journal.events", e.event)}</td>
                    <td className="journal__tool">{raw ? (e.tool ?? "") : toolTitle(e.tool ?? "")}</td>
                    <td className="journal__result">
                      <BankText value={raw ? stateWord(e.result_brief ?? "") : briefOf(e)} />
                    </td>
                    <td>{word("journal.statuses", raw ? (e.status ?? "ok") : plainStatus(e))}</td>
                    <td className="num">{e.duration_ms ? t("why.step_duration", { duration: String(e.duration_ms) }) : ""}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        )
      ) : null}
      {state.status === "ready" && state.value.length ? (
        <button type="button" className="sheet__go" aria-expanded={raw} onClick={() => setRaw((v) => !v)}>
          {t(raw ? "v6.raw_hide" : "v6.raw_show")}
        </button>
      ) : null}
    </div>
  );
}

/** Состояние запроса в журнале — по-русски («understanding» → «Понимаю запрос»); остальное — как записано. */
function stateWord(brief: string): string {
  const key = `journal.states.${brief}`;
  return /^[a-z_]+$/.test(brief) && hasText(key) ? t(key) : brief;
}

const LABEL = /(\[[A-ZА-ЯЁ_]+_\d+\])/;

/** Текст с метками: «[КОНТРАГЕНТ_1]» — плашкой, остальное — текстом. */
function Labelled({ text }: { text: string }) {
  return (
    <>
      {text.split(LABEL).map((part, i) =>
        LABEL.test(part) ? (
          <span key={i} className="label-chip">
            {part}
          </span>
        ) : (
          <Fragment key={i}>{part}</Fragment>
        ),
      )}
    </>
  );
}

/**
 * «Что видела модель» (work/DESIGN.md, 6.16): ровно то, что ушло в модель, — метки вместо имён, УНП и счетов.
 * Таблицы «метка → значение» здесь нет: её нет и в ответе сервиса.
 */
export function ModelView({ traceId, said }: { traceId: string; said?: string }) {
  const { api, session } = useSession();
  const token = session?.access_token ?? "";
  const narrow = useNarrow();
  const state = useLoad<LlmExchange[]>(() => api.agent.getLlm(token, traceId), [api, token, traceId]);
  // фраза человека, какой её записал журнал: имена в нём — метками
  const trace = useLoad<JournalEvent[]>(() => api.agent.getTrace(token, traceId), [api, token, traceId]);
  const safe = trace.status === "ready" ? (trace.value.find((e) => e.event === "user_message")?.result_brief ?? "") : "";
  const none = state.status === "ready" && state.value.length === 0;
  const [raw, setRaw] = useState(false);

  if (narrow && none)
    // модель не вызывалась — показывать нечего, кроме главного: что она увидела бы вместо имён
    return (
      <div className="model-view model-view--none">
        <p className="model-view__main">{t("v6.model_none")}</p>
        {said && LABEL.test(safe) ? (
          <dl className="model-view__pair">
            <div>
              <dt>{t("v6.model_you")}</dt>
              <dd>
                <BankText value={said} />
              </dd>
            </div>
            <div>
              <dt>{t("v6.model_safe")}</dt>
              <dd>
                <Labelled text={safe} />
              </dd>
            </div>
          </dl>
        ) : null}
        <p className="model-view__meta">{t("v6.model_note")}</p>
      </div>
    );

  return (
    <div className="model-view">
      <p className="model-view__hint">{t("model_view.hint")}</p>
      {state.status === "loading" ? <p role="status">{t("a11y.loading")}</p> : null}
      {state.status === "missing" || state.status === "error" ? <p className="empty">{t("journal.empty")}</p> : null}
      {state.status === "ready" && state.value.length === 0 ? <p className="empty">{t("model_view.empty")}</p> : null}
      {state.status === "ready" && narrow ? state.value.map((x) => <ExchangeShort key={x.event_id} x={x} raw={raw} />) : null}
      {state.status === "ready" && (!narrow || raw)
        ? state.value.map((x) => (
            <section key={x.event_id} className="model-view__call">
              <h3 className="faults__title">{word("model_view.purpose", x.purpose)}</h3>
              {/^запись (\S+):/.test(x.model ?? "") ? (
                // режим повтора (docs/14, раздел 2): честно видно, что ответ — из записи, а модель не вызывалась
                <p className="model-view__replay" role="note">
                  {t("model_view.replayed", { date: /^запись (\S+):/.exec(x.model ?? "")?.[1] ?? "" })}
                </p>
              ) : null}
              <p className="model-view__meta">
                {/* клиенту — без названия модели и поставщика (запись 07:30, блок 1); название — только в пульте */}
                {t("model_view.model", { model: /^(stub|replay|record)/.test(x.model ?? "") ? "встроенные правила" : "ИИ" })}
                {x.tokens_in != null ? `, ${t("model_view.tokens", { tokens_in: String(x.tokens_in), tokens_out: String(x.tokens_out ?? 0) })}` : ""}
              </p>
              {(x.messages ?? [])
                .filter((m) => (m.text ?? "").trim() || (m.tool_calls ?? []).length)
                .map((m, i) => (
                  <div key={i} className="model-view__msg" data-role={m.role}>
                    <p className="model-view__role">{word("model_view.roles", m.role)}</p>
                    {(m.text ?? "").trim() ? (
                      <p className="model-view__text">
                        <Labelled text={m.text ?? ""} />
                      </p>
                    ) : null}
                    {(m.tool_calls ?? []).length ? (
                      <p className="model-view__meta">
                        {t("model_view.tool_calls")}: {(m.tool_calls ?? []).map((c) => String((c as { name?: unknown }).name ?? "")).join(", ")}
                      </p>
                    ) : null}
                  </div>
                ))}
              {x.tools?.length ? (
                <p className="model-view__meta">
                  {t("model_view.tools")}: {x.tools.join(", ")}
                </p>
              ) : null}
              {x.response_text || (x.response_tool_calls ?? []).length ? (
                <div className="model-view__msg" data-role="assistant">
                  <p className="model-view__role">{t("model_view.response")}</p>
                  {x.response_text ? (
                    <p className="model-view__text">
                      <Labelled text={x.response_text} />
                    </p>
                  ) : null}
                  {(x.response_tool_calls ?? []).length ? (
                    <p className="model-view__meta">
                      {t("model_view.tool_calls")}: {(x.response_tool_calls ?? []).map((c) => String((c as { name?: unknown }).name ?? "")).join(", ")}
                    </p>
                  ) : null}
                </div>
              ) : null}
            </section>
          ))
        : null}
      <p className="model-view__meta">{t("model_view.labels_note")}</p>
      <p className="model-view__meta">{t("model_view.system_hidden")}</p>
      {narrow && state.status === "ready" ? (
        <button type="button" className="sheet__go" aria-expanded={raw} onClick={() => setRaw((v) => !v)}>
          {t(raw ? "v6.raw_hide" : "v6.raw_show")}
        </button>
      ) : null}
    </div>
  );
}

/** Обращение к модели для человека: что она прочитала и что выбрала. Служебные имена и поля — только в «Показать как есть». */
function ExchangeShort({ x, raw }: { x: LlmExchange; raw: boolean }) {
  if (raw) return null;
  const said = (x.messages ?? []).filter((m) => m.role === "user" && (m.text ?? "").trim() && !RAW.test(m.text ?? ""));
  const bank = (x.messages ?? []).some((m) => m.role === "tool" || RAW.test(m.text ?? ""));
  const chosen = (x.response_tool_calls ?? []).map((c) => toolTitle(String((c as { name?: unknown }).name ?? ""))).filter(Boolean);
  const replay = /^запись (\S+):/.exec(x.model ?? "")?.[1];
  return (
    <section className="model-view__call">
      <h3 className="faults__title">{word("model_view.purpose", x.purpose)}</h3>
      {replay ? (
        <p className="model-view__replay" role="note">
          {t("model_view.replayed", { date: replay })}
        </p>
      ) : null}
      {said.map((m, i) => (
        <div key={i} className="model-view__msg" data-role={m.role}>
          <p className="model-view__role">{word("model_view.roles", m.role)}</p>
          <p className="model-view__text">
            <Labelled text={m.text ?? ""} />
          </p>
        </div>
      ))}
      {bank ? <p className="model-view__meta">{t("v6.bank_data")}</p> : null}
      {x.tools?.length ? <p className="model-view__meta">{t("v6.model_tools", { count: String(x.tools.length) })}</p> : null}
      {x.response_text || chosen.length ? (
        <div className="model-view__msg" data-role="assistant">
          <p className="model-view__role">{t("model_view.response")}</p>
          {x.response_text && !RAW.test(x.response_text) ? (
            <p className="model-view__text">
              <Labelled text={x.response_text} />
            </p>
          ) : null}
          {chosen.length ? <p className="model-view__text">{t("v6.model_chose", { list: chosen.join(", ") })}</p> : null}
        </div>
      ) : null}
    </section>
  );
}
