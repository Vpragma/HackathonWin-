import { useEffect, useState, type FormEvent } from "react";
import { shown } from "../chat/shown";
import { Icon } from "../components/Icon";
import { formatDate } from "../format/date";
import { Columns } from "./charts";
import { at, atOr } from "./text";
import type { Handoff, HandoffFull, Overview, Period, Step, TurnRow } from "./types";
import { Button, can, channelName, clientName, Empty, Field, Loading, Masked, Notes, num, Panel, percent, Pill, saveFile, seconds, Stat, usd, useAction, useDesk, useLoad, when } from "./ui";

const EVERY_S = 5;
const KIND_TONE: Record<string, "ok" | "warn" | "danger" | "accent" | "neutral"> = {
  answer: "neutral",
  confirmation_required: "accent",
  clarification: "neutral",
  refusal: "warn",
  error: "danger",
};

// --- обзор ----------------------------------------------------------------------------------------------------------
function PeriodStats({ data }: { data: Period }) {
  const desk = useDesk();
  return (
    <div className="adm-stats adm-stats--five">
      <Stat label={at("overview.turns")} value={num(data.turns)} onClick={() => desk.open("journal")} />
      <Stat label={at("overview.conversations")} value={num(data.conversations)} />
      <Stat label={at("overview.clients")} value={num(data.clients)} />
      <Stat label={at("overview.prepared")} value={num(data.prepared)} onClick={() => desk.open("journal", "outcome=confirmation_required")} />
      <Stat label={at("overview.signed")} value={num(data.signed)} />
      <Stat label={at("overview.understood")} value={percent(data.understood_pct)} />
      <Stat label={at("overview.time")} value={seconds(data.p50_ms)} note={at("overview.time_note", { p90: seconds(data.p90_ms) })} />
      <Stat label={at("overview.usd")} value={usd(data.usd, 2)} />
      <Stat label={at("overview.refusals")} value={num(data.refusals)} note={data.blocked_by_bank ? at("overview.blocked", { n: num(data.blocked_by_bank) }) : undefined} onClick={() => desk.open("journal", "outcome=refusal")} />
      <Stat label={at("overview.fraud")} value={num(data.fraud_stops)} tone={data.fraud_stops ? "warn" : undefined} />
    </div>
  );
}

/** Главное число защиты — крупно и первым. Считает банк по своим документам, за всё время: банк промолчал — числа нет. */
function Unsigned({ data }: { data: Overview["signatures"] }) {
  const note = !data ? at("overview.unsigned_unknown") : data.silent ? at("overview.unsigned_part") : at("overview.unsigned_note");
  return (
    <div className="adm-stats adm-stats--two">
      <Stat label={at("overview.unsigned")} value={num(data?.unsigned_out)} note={note} tone={data?.unsigned_out ? "danger" : data && !data.silent ? undefined : "warn"} />
      <Stat label={at("overview.by_hand")} value={num(data ? data.executed - data.unsigned_out : null)} note={note} />
    </div>
  );
}

/** Что ждёт человека: обращения и плохие оценки — строкой над числами, если есть. */
function Attention() {
  const desk = useDesk();
  const { me, waiting, bad_ratings } = desk.header;
  const rows = ([["queue", at("overview.queue"), waiting], ["ratings", at("overview.bad"), bad_ratings]] as const).filter(([section, , n]) => n > 0 && me.sections.includes(section));
  if (!rows.length) return null;
  return (
    <div className="adm-attention">
      {rows.map(([section, label, n]) => (
        <button key={section} type="button" onClick={() => desk.open(section)}>
          <span>{label}</span>
          <b className="num">{num(n)}</b>
          <Icon name="chevron-right" size={18} />
        </button>
      ))}
    </div>
  );
}

export function OverviewSection() {
  const desk = useDesk();
  const state = useLoad(() => desk.api.overview(), [], EVERY_S * 1000);
  const [week, setWeek] = useState(false);
  const data = state.data;
  if (!data) return <Loading state={state} />;
  return (
    <>
      <div className="adm-toolbar">
        <div className="adm-seg" role="group" aria-label={at("nav.overview")}>
          <button type="button" aria-pressed={!week} onClick={() => setWeek(false)}>
            {at("common.today")}
          </button>
          <button type="button" aria-pressed={week} onClick={() => setWeek(true)}>
            {at("common.week")}
          </button>
        </div>
        <p className="adm-muted">{at("overview.lead", { n: EVERY_S })}</p>
      </div>
      <Attention />
      <Unsigned data={data.signatures} />
      <PeriodStats data={week ? data.week : data.today} />
      <div className="adm-grid">
        <Panel title={week ? at("overview.days") : at("overview.hours")}>
          {week ? (
            <Columns
              every={2}
              rows={data.days.map((d) => ({ key: d.day, label: formatDate(d.day).slice(0, 5), full: formatDate(d.day), a: d.turns, b: d.prepared }))}
            />
          ) : (
            <Columns
              every={3}
              rows={data.hours.map((h) => ({ key: String(h.hour), label: `${h.hour}:00`, full: `${h.hour}:00–${h.hour}:59`, a: h.turns, b: h.prepared }))}
            />
          )}
        </Panel>
        <Panel title={at("overview.top")}>
          {data.top_operations.length ? (
            <ol className="adm-rank">
              {data.top_operations.map((o) => (
                <li key={o.operation}>
                  <button type="button" onClick={() => desk.open("journal", `operation=${o.operation}`)}>
                    <span>{o.title}</span>
                    <b className="num">{num(o.count)}</b>
                  </button>
                </li>
              ))}
            </ol>
          ) : (
            <Empty text={at("overview.no_data")} />
          )}
        </Panel>
      </div>
    </>
  );
}

// --- разговоры и журнал ------------------------------------------------------------------------------------------------
const OUTCOMES = ["answer", "confirmation_required", "clarification", "refusal", "error"];

export function JournalSection({ query }: { query: URLSearchParams }) {
  const desk = useDesk();
  const trace = query.get("trace");
  if (trace) return <TurnView id={trace} back={() => desk.open("journal")} />;
  return <TurnList key={query.toString()} query={query} />;
}

/** Чем кончился запрос: подписанный документ подписи уже не ждёт. */
function Outcome({ row }: { row: TurnRow }) {
  if (row.signed) return <Pill tone="ok">{at("journal.signed")}</Pill>;
  return <Pill tone={KIND_TONE[row.kind] ?? "neutral"}>{atOr(`journal.kinds.${row.kind || "none"}`, row.kind)}</Pill>;
}

function nextDay(day: string): string {
  const next = new Date(`${day}T12:00:00Z`);
  next.setUTCDate(next.getUTCDate() + 1);
  return next.toISOString().slice(0, 10);
}

function TurnList({ query }: { query: URLSearchParams }) {
  const desk = useDesk();
  const [text, setText] = useState(query.get("text") ?? "");
  const filters = {
    user: query.get("user") ?? "",
    operation: query.get("operation") ?? "",
    outcome: query.get("outcome") ?? "",
    since: query.get("since") ?? "",
    until: query.get("until") ?? "",
    text: query.get("text") ?? "",
  };
  const [before, setBefore] = useState<string | null>(null);
  const [older, setOlder] = useState<TurnRow[]>([]);
  const clean = Object.fromEntries(Object.entries(filters).filter(([, v]) => v));
  const key = JSON.stringify(clean);
  // «по дату» — вместе с этим днём: серверу уходит начало следующего
  const asked: Record<string, string> = clean.until ? { ...clean, until: nextDay(clean.until) } : clean;
  const state = useLoad(() => desk.api.turns(asked), [key], before ? 0 : 7000);
  const lists = useLoad(() => desk.api.filters(), []);
  useEffect(() => {
    setOlder([]);
    setBefore(null);
  }, [key]);
  const go = (patch: Record<string, string>) => {
    const next = new URLSearchParams(Object.entries({ ...clean, ...patch }).filter(([, v]) => v) as [string, string][]);
    desk.open("journal", next.toString());
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    go({ text: text.trim() });
  };
  const items = [...(state.data?.items ?? []), ...older];
  const next = before ?? state.data?.next ?? null;
  const more = async () => {
    if (!next) return;
    const page = await desk.api.turns({ ...asked, before: next });
    setOlder((list) => [...list, ...page.items]);
    setBefore(page.next ?? "");
  };
  return (
    <>
      <p className="adm-lead">{at("journal.lead")}</p>
      <form className="adm-filters" onSubmit={submit}>
        <Field label={at("journal.search")}>
          <input className="adm-input" value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
        <Field label={at("journal.client")}>
          <select className="adm-input" value={filters.user} onChange={(e) => go({ user: e.target.value })}>
            <option value="">{at("journal.all")}</option>
            {(lists.data?.clients ?? []).map((c) => (
              <option key={c.user} value={c.user}>
                {clientName(c)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={at("journal.outcome")}>
          <select className="adm-input" value={filters.outcome} onChange={(e) => go({ outcome: e.target.value })}>
            <option value="">{at("journal.all")}</option>
            {OUTCOMES.map((o) => (
              <option key={o} value={o}>
                {atOr(`journal.kinds.${o}`, o)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={at("journal.operation")}>
          <select className="adm-input" value={filters.operation} onChange={(e) => go({ operation: e.target.value })}>
            <option value="">{at("journal.all")}</option>
            {(lists.data?.operations ?? []).map((o) => (
              <option key={o.name} value={o.name}>
                {o.title}
              </option>
            ))}
          </select>
        </Field>
        <Field label={at("journal.since")}>
          <input className="adm-input" type="date" value={filters.since} max={filters.until || undefined} onChange={(e) => go({ since: e.target.value })} />
        </Field>
        <Field label={at("journal.until")}>
          <input className="adm-input" type="date" value={filters.until} min={filters.since || undefined} onChange={(e) => go({ until: e.target.value })} />
        </Field>
        <div className="adm-filters__actions">
          <Button type="submit" kind="main">
            {at("journal.find")}
          </Button>
          {Object.keys(clean).length ? (
            <Button kind="quiet" onClick={() => { setText(""); desk.open("journal"); }}>
              {at("journal.reset")}
            </Button>
          ) : null}
        </div>
      </form>
      {!state.data ? <Loading state={state} /> : null}
      {state.data && !items.length ? <Empty text={at("journal.found_none")} /> : null}
      {items.length ? (
        <ul className="adm-list">
          {items.map((r) => (
            <li key={r.trace_id}>
              <button type="button" className="adm-turn" onClick={() => desk.open("journal", `trace=${r.trace_id}`)}>
                <span className="adm-turn__main">
                  <span className="adm-turn__ask">
                    <Masked text={r.question || "—"} />
                  </span>
                  <span className="adm-turn__meta">
                    {[clientName(r), when(r.at), channelName(r.channel)].filter(Boolean).join(", ")}
                    {r.operations.length ? ` — ${r.operations.map((o) => o.title).join(", ")}` : ""}
                    {(r.numbers ?? []).map((n) => `, № ${n}`)}
                  </span>
                </span>
                <span className="adm-turn__side">
                  <Outcome row={r} />
                  <span className="adm-muted num">{seconds(r.duration_ms)}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {next ? (
        <Button kind="quiet" onClick={() => void more()}>
          {at("common.more")}
        </Button>
      ) : null}
    </>
  );
}

const MAIN_EVENTS = new Set(["user_message", "llm_call", "tool_call", "policy_check", "clarification", "refusal", "answer", "signature_requested", "signature_result", "document_status", "fraud_ack", "staff_action", "handoff", "rating", "error"]);

function StepRow({ step }: { step: Step }) {
  const brief = step.event === "answer" ? step.brief.replace(/^[a-z_]+: /, "") : step.brief;
  const title = step.event === "tool_call" || step.event === "policy_check" ? step.title || step.tool || "" : atOr(`journal.events.${step.event}`, step.event);
  return (
    <li className="adm-step" data-actor={step.actor} data-status={step.status}>
      <span className="adm-step__time num">{seconds(step.at_ms)}</span>
      <span className="adm-step__dot" aria-hidden="true" />
      <div className="adm-step__body">
        <p className="adm-step__head">
          <b>{atOr(`journal.actors.${step.actor}`, step.actor)}</b>
          <span>{title}</span>
          {step.model ? <span className="adm-muted">{step.model}</span> : null}
          {step.duration_ms ? <span className="adm-muted num">{seconds(step.duration_ms)}</span> : null}
        </p>
        {brief ? (
          <p className="adm-step__text">
            <Masked text={brief} />
          </p>
        ) : null}
        {step.seq ? <p className="adm-step__hash">{at("journal.record", { seq: step.seq, hash: step.hash })}</p> : null}
      </div>
    </li>
  );
}

/** Что с документом сейчас — словами банка. Банк не ответил — так и сказано: «ждёт подписи» об отменённом не пишем. */
export function docState(d: { status?: string; status_text?: string; status_at?: string | null }): string {
  if (!d.status) return at("journal.document_unknown");
  if (d.status === "DRAFT" || d.status === "AWAITING_SIGNATURE") return at("journal.document_waiting");
  return [d.status_text || d.status, d.status_at ? when(d.status_at) : ""].filter(Boolean).join(", ");
}

function TurnView({ id, back }: { id: string; back: () => void }) {
  const desk = useDesk();
  const state = useLoad(() => desk.api.turn(id), [id]);
  const action = useAction();
  const [all, setAll] = useState(false);
  const [shown, setShown] = useState<{ question: string; answer: string } | null>(null);
  useEffect(() => setShown(null), [id]);
  const data = state.data;
  if (!data) return <Loading state={state} />;
  // номера записей — по порядку цепочки, время — рядом (пробное жюри 01.12): сообщение клиента пишется в журнал после справочника меток
  const chain = [...data.steps].sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0));
  const steps = all ? chain : chain.filter((s) => MAIN_EVENTS.has(s.event) && !(s.event === "policy_check" && s.status === "ok") && !(s.actor === "system" && s.event === "tool_call"));
  return (
    <>
      <button type="button" className="adm-back" onClick={back}>
        <Icon name="chevron-right" size={18} />
        <span>{at("journal.back")}</span>
      </button>
      <Panel
        title={at("journal.asked")}
        actions={<Outcome row={data} />}
      >
        <p className="adm-quote">{shown ? shown.question : <Masked text={data.question} />}</p>
        <p className="adm-muted">{[clientName(data), when(data.at), channelName(data.channel)].filter(Boolean).join(", ")}</p>
        <h3 className="adm-sub">{at("journal.answered")}</h3>
        <p className="adm-quote">{shown ? shown.answer : <Masked text={data.answer || "—"} />}</p>
        {data.documents.map((d) => (
          <p key={d.number}>
            <b>{at("journal.document", { number: d.number })}</b> — {d.signed_at && (!d.status || d.status !== "CANCELLED") ? at("journal.document_signed", { name: clientName(data), at: when(d.signed_at) }) : docState(d)}
          </p>
        ))}
        <p className="adm-muted">{at("journal.calls", { model: data.calls_to_model, bank: data.calls_to_bank, usd: data.usd.replace(".", ",") })}</p>
        <Notes error={action.error} note={action.note} />
        {can(desk, "reveal") && data.can_reveal && !shown ? (
          <div className="adm-row">
            <Button
              icon="lock"
              disabled={action.busy}
              onClick={() =>
                void action.run(async () => {
                  setShown(await desk.api.reveal(id));
                }, at("journal.revealed"))
              }
            >
              {at("journal.reveal")}
            </Button>
            <span className="adm-muted">{at("journal.reveal_note")}</span>
          </div>
        ) : null}
      </Panel>
      <Panel
        title={at("journal.steps")}
        actions={
          <div className="adm-seg" role="group" aria-label={at("journal.steps")}>
            <button type="button" aria-pressed={!all} onClick={() => setAll(false)}>
              {at("journal.only_main")}
            </button>
            <button type="button" aria-pressed={all} onClick={() => setAll(true)}>
              {at("journal.all_steps", { count: data.steps.length })}
            </button>
          </div>
        }
      >
        <ol className="adm-steps">
          {steps.map((s) => (
            <StepRow key={s.event_id} step={s} />
          ))}
        </ol>
      </Panel>
      <Panel title={at("journal.model_saw")}>
        {data.seen_by_model.length ? (
          <ul className="adm-model">
            {data.seen_by_model.map((x) => (
              <li key={x.event_id}>
                <p className="adm-muted">{x.model}</p>
                {x.messages.slice(-1).map((m, i) => (
                  <p key={i} className="adm-quote">
                    <Masked text={m.text.slice(0, 900)} />
                  </p>
                ))}
                {x.response_tool_calls.length ? <p>{at("journal.model_calls", { names: x.response_tool_calls.map((c) => c.name).join(", ") })}</p> : null}
                {x.response_text ? (
                  <p>
                    <Masked text={at("journal.model_text", { text: x.response_text })} />
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <Empty text={at("journal.model_saw_none")} />
        )}
      </Panel>
      {data.neighbours.length > 1 ? (
        <Panel title={at("journal.dialog")}>
          <ol className="adm-rank">
            {data.neighbours.map((n) => (
              <li key={n.trace_id} aria-current={n.trace_id === id ? "true" : undefined}>
                <button type="button" onClick={() => desk.open("journal", `trace=${n.trace_id}`)}>
                  <span>
                    <Masked text={n.question || "—"} />
                  </span>
                  <span className="adm-muted">{when(n.at)}</span>
                </button>
              </li>
            ))}
          </ol>
        </Panel>
      ) : null}
    </>
  );
}

// --- обращения (оператор) ------------------------------------------------------------------------------------------------
const QUEUE_TONE = { waiting: "warn", active: "accent", closed: "neutral" } as const;

export function QueueSection({ query }: { query: URLSearchParams }) {
  const desk = useDesk();
  const state = useLoad(() => desk.api.handoffs(), [], 4000);
  const picked = query.get("id");
  const items = state.data?.items ?? [];
  const clients = byClient(items);
  return (
    <>
      <p className="adm-lead">{at("queue.lead")}</p>
      {!state.data ? <Loading state={state} /> : null}
      {state.data && !items.length ? <Empty text={at("queue.none")} /> : null}
      {items.length ? (
        <div className="adm-split" data-picked={picked ? "true" : undefined}>
          <ul className="adm-list">
            {clients.map(([h, ...rest]) => (
              <li key={h.id}>
                <button type="button" className="adm-turn" aria-current={[h, ...rest].some((x) => x.id === picked) ? "true" : undefined} onClick={() => desk.open("queue", `id=${h.id}`)}>
                  <span className="adm-turn__main">
                    <span className="adm-turn__ask">{clientName(h)}</span>
                    <span className="adm-turn__meta">
                      {[atOr(`queue.${h.reason}`, h.reason), when(h.at), channelName(h.channel), rest.length ? at("queue.talks", { n: num(rest.length + 1) }) : ""].filter(Boolean).join(", ")}
                    </span>
                  </span>
                  <Pill tone={QUEUE_TONE[h.status]}>{waits(h, desk.header.now) ?? atOr(`queue.${h.status}`, h.status)}</Pill>
                </button>
              </li>
            ))}
          </ul>
          {picked ? <HandoffView key={picked} id={picked} siblings={clients.find((list) => list.some((h) => h.id === picked)) ?? []} onChange={state.reload} /> : <Empty text={at("queue.choose")} />}
        </div>
      ) : null}
    </>
  );
}

/** Один клиент — одна строка очереди (круг 2, 49): самое срочное его обращение, остальные — внутри. Порядок — как у сервера. */
export function byClient(items: Handoff[]): [Handoff, ...Handoff[]][] {
  const groups = new Map<string, [Handoff, ...Handoff[]]>();
  for (const h of items) {
    const key = h.client_id || h.user || h.id;
    const list = groups.get(key);
    if (list) list.push(h);
    else groups.set(key, [h]);
  }
  return [...groups.values()];
}

const SHOWN_TALK = 6;

/** Сколько клиент уже ждёт: целыми минутами, начиная с первой. */
function waits(h: Handoff, now: string): string | null {
  const minutes = Math.floor((Date.parse(now) - Date.parse(h.at)) / 60_000);
  return h.status === "waiting" && minutes >= 1 ? at("queue.waits", { n: minutes }) : null;
}

const QUICK = ["hello", "look", "code"] as const;

/** Ответ помощника — тем, что было на экране у клиента: слова, под ними свёрнутое «Подробнее», карточка и кнопки. */
function Said({ turn, channel }: { turn: NonNullable<HandoffFull["talk"]>[number]; channel: string }) {
  if (!turn.shown) return turn.answer ? <p data-author="agent">{turn.answer}</p> : null;
  const s = shown(turn.shown, channel !== "web");
  return (
    <>
      {s.words ? <p data-author="agent">{s.words}</p> : null}
      {s.more ? (
        <details className="adm-talk__more">
          <summary>{at("queue.under_more")}</summary>
          <p>{s.more}</p>
        </details>
      ) : null}
      {s.inCard ? (
        <details className="adm-talk__more">
          <summary>{at("queue.in_card")}</summary>
          <p>{s.inCard}</p>
        </details>
      ) : null}
      {s.document ? <span className="adm-talk__who">{at("queue.document", { number: s.document })}</span> : null}
      {s.buttons.length ? <span className="adm-talk__who">{at("queue.buttons", { names: s.buttons.map((b) => `«${b}»`).join(", ") })}</span> : null}
    </>
  );
}

/** Весь разговор одной лентой: что клиент говорил с помощником и что — с сотрудником. */
function Thread({ data }: { data: HandoffFull }) {
  const talk = data.talk ?? [];
  const earlier = talk.slice(0, -SHOWN_TALK);
  const recent = talk.slice(-SHOWN_TALK);
  const turn = (t: (typeof talk)[number]) => (
    <li key={t.trace_id}>
      <p data-author="client">{t.question}</p>
      <div className="adm-talk__reply" data-author="agent">
        <span className="adm-talk__who">{at("queue.assistant")}</span>
        <Said turn={t} channel={data.channel} />
        {Boolean(t.steps?.length) && <details className="adm-details"><summary>Шаги помощника</summary>
          <ol>{t.steps?.map((step, index) => <li key={index}>{step}</li>)}</ol>
        </details>}
      </div>
      {t.rating ? (
        <p data-author="rating" data-value={t.rating.value}>
          {at(t.rating.value === "bad" ? "queue.rated_bad" : "queue.rated_good")}
          {t.rating.comment ? (
            <>
              : «<Masked text={t.rating.comment} />»
            </>
          ) : null}
        </p>
      ) : null}
    </li>
  );
  return (
    <>
      {earlier.length ? (
        <details className="adm-details">
          <summary>{at("queue.earlier", { count: earlier.length })}</summary>
          <ul className="adm-talk">{earlier.map(turn)}</ul>
        </details>
      ) : null}
      <ul className="adm-talk" aria-live="polite">
        {recent.map(turn)}
        {data.messages.map((m) => (
          <li key={m.n}>
            {m.author === "operator" ? (
              <div className="adm-talk__reply" data-author="operator">
                <span className="adm-talk__who">{m.name || data.operator}</span>
                <p data-author="operator">{m.text}</p>
              </div>
            ) : (
              <p data-author={m.author}>{m.text}</p>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

function HandoffView({ id, siblings, onChange }: { id: string; siblings: Handoff[]; onChange: () => void }) {
  const desk = useDesk();
  const state = useLoad(() => desk.api.handoff(id), [id], 3000);
  const action = useAction();
  const [text, setText] = useState("");
  const data = state.data;
  if (!data) return <Loading state={state} />;
  const answer = can(desk, "answer");
  const act = (run: () => Promise<HandoffFull>) =>
    action.run(async () => {
      await run();
      state.reload();
      onChange();
    });
  const send = (e: FormEvent) => {
    e.preventDefault();
    const value = text.trim();
    if (!value) return;
    // не ушло (например, просьба назвать код) — слова остаются в поле, их можно переписать
    void act(() => desk.api.reply(id, value)).then((ok) => {
      if (ok) setText("");
    });
  };
  return (
    <Panel
      title={clientName(data)}
      actions={
        <>
          {data.status === "waiting" && answer ? (
            <Button kind="main" disabled={action.busy} onClick={() => void act(() => desk.api.take(id))}>
              {at("queue.take")}
            </Button>
          ) : null}
          {data.status === "active" && answer && data.mine && !data.revealed && !data.reveal_asked ? (
            <Button disabled={action.busy} onClick={() => void act(() => desk.api.revealAsk(id))}>
              {at("queue.reveal_ask")}
            </Button>
          ) : null}
          {data.status === "active" && answer ? (
            <Button disabled={action.busy} onClick={() => void act(() => desk.api.giveBack(id))}>
              {at("queue.give_back")}
            </Button>
          ) : null}
        </>
      }
    >
      {siblings.length > 1 ? (
        <div className="adm-quick" role="group" aria-label={at("queue.more_talks")}>
          {siblings.map((h) => (
            <button key={h.id} type="button" aria-current={h.id === id ? "true" : undefined} onClick={() => desk.open("queue", `id=${h.id}`)}>
              {[when(h.at), atOr(`queue.${h.status}`, h.status)].join(", ")}
            </button>
          ))}
        </div>
      ) : null}
      <p className="adm-muted adm-iconline">
        <Icon name="lock" size={16} />
        <span>{at(data.revealed ? "queue.reveal_open" : data.reveal_asked ? "queue.reveal_waiting" : "queue.reveal_hidden")}</span>
      </p>
      <h3 className="adm-sub">{at("queue.summary")}</h3>
      <p className="adm-brief">{data.summary}</p>
      {data.documents?.map((d) => (
        <p key={d.number}>
          <b>{at("journal.document", { number: d.number })}</b> — {docState(d)}
        </p>
      ))}
      <div className="adm-row adm-row--apart">
        <h3 className="adm-sub">{at("queue.talk")}</h3>
        {data.talk?.length && desk.header.me.sections.includes("journal") ? (
          <Button kind="quiet" onClick={() => desk.open("journal", `trace=${data.talk?.[data.talk.length - 1]?.trace_id ?? ""}`)}>
            {at("queue.steps")}
          </Button>
        ) : null}
      </div>
      <Thread data={data} />
      <Notes error={action.error} note={null} />
      {data.status === "active" && data.mine ? (
        <div className="adm-quick" role="group" aria-label={at("queue.quick.title")}>
          {QUICK.map((q) => (
            <button key={q} type="button" onClick={() => setText((old) => (old.trim() ? `${old.trim()} ${at(`queue.quick.${q}`)}` : at(`queue.quick.${q}`)))}>
              {at(`queue.quick.${q}`)}
            </button>
          ))}
        </div>
      ) : null}
      {data.status === "active" && data.mine ? (
        <form className="adm-send" onSubmit={send}>
          <Field label={at("queue.reply")}>
            <textarea className="adm-input" rows={2} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
          <Button type="submit" kind="main" icon="send" disabled={!text.trim() || action.busy}>
            {at("queue.send")}
          </Button>
        </form>
      ) : null}
      {data.status === "active" ? <p className="adm-muted">{data.mine ? at("queue.mine") : at("queue.other", { name: data.operator })}</p> : null}
      <p className="adm-muted adm-iconline">
        <Icon name="lock" size={16} />
        <span>{at("queue.sign_note")}</span>
      </p>
    </Panel>
  );
}

// --- оценки ------------------------------------------------------------------------------------------------------------------
export function RatingsSection() {
  const desk = useDesk();
  const [value, setValue] = useState("bad");
  const [guests, setGuests] = useState(false);
  const [sure, setSure] = useState(false);
  const state = useLoad(() => desk.api.ratings(value, guests), [value, guests], 8000);
  const action = useAction();
  const data = state.data;
  if (!data) return <Loading state={state} />;
  const take = () =>
    void action.run(async () => saveFile(await desk.api.guestTalks(), `guests-${new Date().toISOString().slice(0, 10)}.jsonl`), at("ratings.exported"));
  return (
    <>
      <p className="adm-lead">{at("ratings.lead")}</p>
      <div className="adm-toolbar">
        <div className="adm-seg" role="group" aria-label={at("ratings.who")}>
          {[false, true].map((g) => (
            <button key={String(g)} type="button" aria-pressed={guests === g} onClick={() => setGuests(g)}>
              {at(g ? "ratings.guests" : "ratings.everyone")}
            </button>
          ))}
        </div>
        {can(desk, "guests") ? (
          <Button icon="download" disabled={action.busy} onClick={take}>
            {at("ratings.export")}
          </Button>
        ) : null}
        <p className="adm-muted">{at("ratings.guest_count", { n: num(data.guests) })}</p>
        {can(desk, "clear_ratings") ? (
          sure ? (
            <span className="adm-actions">
              <span className="adm-muted">{at("ratings.clear_sure")}</span>
              <Button
                kind="danger"
                disabled={action.busy}
                onClick={() =>
                  void action.run(
                    async () => {
                      const r = await desk.api.clearRatings();
                      setSure(false);
                      state.reload();
                      return r;
                    },
                    (r) => at("ratings.cleared", { n: num((r as { cleared: number }).cleared) }),
                  )
                }
              >
                {at("ratings.clear_yes")}
              </Button>
              <Button onClick={() => setSure(false)}>{at("ratings.clear_no")}</Button>
            </span>
          ) : (
            <Button kind="danger" onClick={() => setSure(true)}>
              {at("ratings.clear")}
            </Button>
          )
        ) : null}
      </div>
      <div className="adm-stats adm-stats--two">
        <Stat label={at("ratings.bad")} value={num(data.bad)} tone={data.bad ? "warn" : undefined} />
        <Stat label={at("ratings.good")} value={num(data.good)} />
      </div>
      <div className="adm-seg" role="group" aria-label={at("nav.ratings")}>
        {["bad", "good"].map((v) => (
          <button key={v} type="button" aria-pressed={value === v} onClick={() => setValue(v)}>
            {atOr(`ratings.${v}`, v)}
          </button>
        ))}
      </div>
      <Notes error={action.error} note={action.note} />
      {data.items.length ? (
        <ul className="adm-cards">
          {data.items.map((r) => (
            <li key={r.id}>
              <Panel
                actions={
                  <>
                    <Pill tone={r.status === "new" ? "warn" : "ok"}>{atOr(`ratings.status.${r.status}`, r.status)}</Pill>
                    <span className="adm-muted">
                      {clientName(r)}, {when(r.at)}
                    </span>
                  </>
                }
              >
                <dl className="adm-pairs">
                  <dt>{at("ratings.question")}</dt>
                  <dd>
                    <Masked text={r.question} />
                  </dd>
                  <dt>{at("ratings.answer")}</dt>
                  <dd>
                    <Masked text={r.answer} />
                  </dd>
                  <dt>{at("ratings.why")}</dt>
                  <dd>{r.comment ? <Masked text={r.comment} /> : at("ratings.no_comment")}</dd>
                </dl>
                <div className="adm-row">
                  <Button kind="quiet" onClick={() => desk.open("journal", `trace=${r.trace_id}`)}>
                    {at("journal.steps")}
                  </Button>
                  {can(desk, "rate")
                    ? (["seen", "fixed", "corpus"] as const).filter((s) => s !== r.status).map((s) => (
                        <Button key={s} disabled={action.busy} onClick={() => void action.run(async () => { await desk.api.decideRating(r.id, s); state.reload(); })}>
                          {at(`ratings.mark.${s}`)}
                        </Button>
                      ))
                    : null}
                </div>
              </Panel>
            </li>
          ))}
        </ul>
      ) : (
        <Empty text={at("ratings.none")} />
      )}
    </>
  );
}
