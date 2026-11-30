import { Fragment, useEffect, useState } from "react";
import { ApiError } from "../api/errors";
import type { JournalIntegrity } from "../api/agent";
import type { LlmExchange } from "../contracts/agent_response";
import type { JournalEvent } from "../contracts/journal";
import { BankText } from "../components/BankText";
import { useNarrow } from "../components/useNarrow";
import { useSession } from "../session/SessionProvider";
import { hasText, t } from "../texts";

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

  const shown = (list: JournalEvent[]) => list.filter((e) => actor === "all" || e.actor === actor || (actor === "agent" && e.actor === "system"));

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
          {t("journal.verify")}
        </button>
      </div>
      {integrity ? (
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
        ) : narrow ? (
          <ol className="journal__list">
            {shown(state.value).map((e) => {
              const brief = e.event === "bank_response" && (e.result_brief ?? "ok") === "ok" ? "" : stateWord(e.result_brief ?? "");
              return (
                <li key={e.event_id} className="journal__item" data-actor={e.actor} data-event-status={e.status ?? "ok"}>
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
                    {(e.status ?? "ok") === "ok" ? null : <b className="journal__status"> {word("journal.statuses", e.status)}</b>}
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
                  <tr key={e.event_id} data-actor={e.actor} data-status={undefined} data-event-status={e.status ?? "ok"} data-child={e.parent_id ? "true" : undefined}>
                    <td className="num">{clock(e.ts)}</td>
                    <td>{word("journal.actors", e.actor)}</td>
                    <td>{word("journal.events", e.event)}</td>
                    <td className="journal__tool">{e.tool ?? ""}</td>
                    <td className="journal__result">
                      <BankText value={stateWord(e.result_brief ?? "")} />
                    </td>
                    <td>{word("journal.statuses", e.status ?? "ok")}</td>
                    <td className="num">{e.duration_ms ? t("why.step_duration", { duration: String(e.duration_ms) }) : ""}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        )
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
      {state.status === "ready"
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
                {t("model_view.model", { model: x.model })}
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
    </div>
  );
}
