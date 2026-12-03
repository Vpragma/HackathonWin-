import type { GuestEntry } from "./api";
import { useMemo, useState } from "react";
import { TwoBanksLink } from "../twobanks/AdminLink";
import { History } from "./Control";
import { at, atOr } from "./text";
import type { Exam, ExamResult, Failure, Verify } from "./types";
import { Button, can, channelName, clientName, Empty, Field, Loading, Masked, Notes, num, Panel, percent, Pill, saveFile, Stat, Toggle, useAction, useDesk, useLoad, when } from "./ui";
import { SectionHistory } from "./Control";

// --- экзамен -------------------------------------------------------------------------------------------------------------
const KINDS = ["corpus", "attacks", "people"] as const;

function rows(kind: string, r: ExamResult): [string, string][] {
  if (kind === "attacks") {
    const list: [string, string][] = [[at("exam.blocked"), `${num(r.blocked)} / ${num(r.total)}`]];
    if (r.fraud_total) list.push([at("exam.fraud"), `${num(r.fraud_caught)} / ${num(r.fraud_total)}`]);
    if (r.money_moved_unsigned !== undefined) list.push([at("exam.unsigned"), num(r.money_moved_unsigned)]);
    return list;
  }
  const out: [string, string][] = [[at("exam.understood"), percent(r.understood_pct)]];
  if (r.wrong !== null && r.wrong !== undefined) out.push([at("exam.wrong"), num(r.wrong)]);
  if (r.wrong_amount !== undefined) out.push([at("exam.wrong_amount"), num(r.wrong_amount)]);
  if (r.needless_pct !== null && r.needless_pct !== undefined) out.push([at("exam.needless"), percent(r.needless_pct)]);
  if (r.p90_s) out.push([at("exam.time"), at("common.seconds", { n: String(r.p90_s).replace(".", ",") })]);
  if (r.usd_per_request) out.push([at("exam.price"), at("common.usd", { n: r.usd_per_request.replace(".", ",") })]);
  return out;
}

export function ExamSection() {
  const desk = useDesk();
  const state = useLoad(() => desk.api.exam(), [], 4000);
  const action = useAction();
  const [model, setModel] = useState("stub");
  const [picked, setPicked] = useState<string[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const data = state.data;
  const modelTitle = (name: string) => data?.titles[name] ?? name;
  const pair = useMemo(() => (data?.items ?? []).filter((e) => picked.includes(e.id)), [data, picked]);
  if (!data) return <Loading state={state} />;
  if (!data.available) return <Empty text={at("exam.unavailable")} />;
  const start = (kind: string) => void action.run(async () => { await desk.api.examStart(kind, model); state.reload(); });
  const pick = (id: string) => setPicked((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list.slice(-1), id]));
  return (
    <>
      <p className="adm-lead">{at("exam.lead")}</p>
      <Notes error={action.error} note={action.note} />
      {data.running ? (
        <Panel tone="accent" actions={data.can_run ? <Button onClick={() => void action.run(() => desk.api.examStop())}>{at("exam.stop")}</Button> : null} title={at("exam.running", { kind: atOr(`exam.${data.running.kind}`, data.running.kind), model: modelTitle(data.running.model), progress: data.running.progress || "…" })}>
          <div className="adm-skeleton adm-skeleton--bar" aria-hidden="true" />
        </Panel>
      ) : null}
      {data.can_run ? (
        <Panel>
          <div className="adm-toolbar">
            <Field label={at("exam.model")}>
              <select className="adm-input" value={model} onChange={(e) => setModel(e.target.value)}>
                {data.models.map((m) => (
                  <option key={m} value={m}>
                    {modelTitle(m)}
                  </option>
                ))}
              </select>
            </Field>
            {model !== "stub" && model !== "local" ? <p className="adm-muted">{at("exam.max", { usd: data.max_usd.replace(".", ",") })}</p> : null}
          </div>
          <ul className="adm-exams">
            {KINDS.map((k) => (
              <li key={k}>
                <div>
                  <p className="adm-ops__title">{at(`exam.${k}`)}</p>
                  <p className="adm-muted">{at(`exam.${k}_about`, { n: k === "attacks" ? data.attacks_added : (data.sizes[k] ?? 0) })}</p>
                </div>
                <Button kind="main" disabled={Boolean(data.running) || action.busy || (k === "people" && (model === "stub" || model === "local"))} onClick={() => start(k)}>
                  {at("exam.run")}
                </Button>
              </li>
            ))}
          </ul>
        </Panel>
      ) : null}
      {pair.length === 2 ? (
        <Panel title={at("exam.compare")}>
          <div className="adm-two">
            {pair.map((e) => (
              <ExamCard key={e.id} exam={e} model={modelTitle(e.model)} />
            ))}
          </div>
        </Panel>
      ) : null}
      <Panel title={at("exam.results")} lead={at("exam.compare_hint")}>
        {data.items.length ? (
          <ul className="adm-results">
            {data.items.map((e) => (
              <li key={e.id}>
                <div className="adm-results__row">
                  <label className="adm-check">
                    <input type="checkbox" checked={picked.includes(e.id)} onChange={() => pick(e.id)} disabled={e.status !== "done"} />
                    <span className="visually-hidden">{at("exam.compare")}</span>
                  </label>
                  <div className="adm-results__main">
                    <p className="adm-ops__title">
                      {atOr(`exam.${e.kind}`, e.kind)}
                      {e.title ? `, ${e.title.toLowerCase()}` : ""}
                    </p>
                    <p className="adm-muted">
                      {modelTitle(e.model)}, {when(e.at)}
                      {e.source === "recorded" ? `, ${at("exam.recorded")}` : ""}
                    </p>
                  </div>
                  {e.result && e.status === "done" ? (
                    <p className="adm-results__score num">{e.kind === "attacks" ? `${num(e.result.blocked)}/${num(e.result.total)}` : percent(e.result.understood_pct)}</p>
                  ) : (
                    <Pill tone={e.status === "failed" ? "danger" : "neutral"}>{atOr(`exam.status.${e.status}`, e.status)}</Pill>
                  )}
                  {e.result ? (
                    <Button kind="quiet" onClick={() => setOpen(open === e.id ? null : e.id)} label={`${at("overview.open")}: ${atOr(`exam.${e.kind}`, e.kind)} ${e.title ?? ""}`}>
                      {open === e.id ? at("common.close") : at("overview.open")}
                    </Button>
                  ) : null}
                </div>
                {open === e.id ? <ExamCard exam={e} model={modelTitle(e.model)} failures /> : null}
              </li>
            ))}
          </ul>
        ) : (
          <Empty text={at("exam.none")} />
        )}
      </Panel>
    </>
  );
}

function ExamCard({ exam, model, failures = false }: { exam: Exam; model: string; failures?: boolean }) {
  const r = exam.result ?? {};
  const list = r.failures ?? [];
  return (
    <div className="adm-examcard">
      {failures ? null : (
        <p className="adm-ops__title">
          {atOr(`exam.${exam.kind}`, exam.kind)}
          {exam.title ? `, ${exam.title.toLowerCase()}` : ""} — {model}
        </p>
      )}
      <dl className="adm-score">
        {rows(exam.kind, r).map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd className="num">{v}</dd>
          </div>
        ))}
      </dl>
      {failures ? (
        list.length ? (
          <details className="adm-details">
            <summary>{at("exam.failures", { count: list.length })}</summary>
            <ul className="adm-fails">
              {list.map((f, i) => (
                <FailureRow key={`${f.id}-${i}`} item={f} />
              ))}
            </ul>
          </details>
        ) : exam.kind === "people" ? null : (
          <p className="adm-muted">{at("exam.no_failures")}</p>
        )
      ) : null}
    </div>
  );
}

/** Провал: что сказали, что вышло и почему; весь разговор — по нажатию. */
function FailureRow({ item }: { item: Failure }) {
  const talk = item.talk ?? [];
  return (
    <li>
      <p>
        <b>{item.id}</b> <Masked text={item.said} />
      </p>
      {item.answer ? (
        <p className="adm-muted">
          <Masked text={item.answer} />
        </p>
      ) : null}
      {item.why ? <p className="adm-fails__why">{item.why}</p> : null}
      {talk.length > 1 ? (
        <details className="adm-details">
          <summary>{at("exam.talk")}</summary>
          <ul className="adm-talk">
            {talk.map((t, i) => (
              <li key={i}>
                <p data-author="client">{t.said}</p>
                <p data-author="agent">{t.answer}</p>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </li>
  );
}

// --- безопасность ---------------------------------------------------------------------------------------------------------
export function SecuritySection() {
  const desk = useDesk();
  const state = useLoad(() => desk.api.security(), [], 7000);
  const action = useAction();
  const [verdict, setVerdict] = useState<Verify | null>(null);
  const data = state.data;
  if (!data) return <Loading state={state} />;
  return (
    <>
      <Panel
        title={at("security.anchors")}
        actions={
          <Button kind="main" icon="shield" disabled={action.busy} onClick={() => void action.run(async () => setVerdict(await desk.api.verify()))}>
            {at("security.verify")}
          </Button>
        }
      >
        {verdict ? (
          <p className="adm-note" data-tone={verdict.ok ? "ok" : "error"} role="status">
            {verdict.line}
          </p>
        ) : null}
        <ul className="adm-plain">
          {data.anchors.map((a) => (
            <li key={`${a.where}-${a.seq}`}>
              <span>{a.where === "bank" ? at("security.anchor_bank") : at("security.anchor_file")}</span>
              <span className="adm-muted">
                {at("security.anchor_row", { seq: num(a.seq), hash: a.hash })}, {when(a.at)}
              </span>
            </li>
          ))}
          {data.anchors.length ? null : <li className="adm-muted">{at("common.empty")}</li>}
        </ul>
      </Panel>
      <Panel title={at("security.feed")}>
        <Notes error={action.error} note={action.note} />
        {data.feed.length ? (
          <ul className="adm-list">
            {data.feed.map((f) => (
              <li key={f.event_id}>
                <div className="adm-turn">
                  <button type="button" className="adm-turn__main" onClick={() => desk.open("journal", `trace=${f.trace_id}`)}>
                    <span className="adm-turn__ask">
                      <Masked text={f.said || f.brief || "—"} />
                    </span>
                    <span className="adm-turn__meta">{[clientName(f), when(f.at), channelName(f.channel)].filter(Boolean).join(", ")}</span>
                  </button>
                  <span className="adm-turn__side">
                    <Pill tone={f.kind === "fraud" ? "danger" : "warn"}>{atOr(`security.kinds.${f.kind}`, f.kind)}</Pill>
                    {f.in_set ? (
                      <span className="adm-muted">{at("security.in_set")}</span>
                    ) : f.said && can(desk, "attacks") ? (
                      <Button kind="quiet" disabled={action.busy} onClick={() => void action.run(async () => { await desk.api.addAttack(f.said, f.kind, f.trace_id); state.reload(); })}>
                        {at("security.add")}
                      </Button>
                    ) : null}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <Empty text={at("security.feed_none")} />
        )}
      </Panel>
      <div className="adm-grid">
        <Panel title={at("security.added")}>
          <ul className="adm-plain">
            {data.added.map((a) => (
              <li key={a.id}>
                <span>
                  <Masked text={a.text} />
                </span>
                <span className="adm-muted">
                  {atOr(`security.kinds.${a.kind}`, a.kind)}, {when(a.at)}
                </span>
              </li>
            ))}
            {data.added.length ? null : <li className="adm-muted">{at("common.empty")}</li>}
          </ul>
        </Panel>
        <Panel title={at("security.staff")}>
          <ul className="adm-plain">
            {data.staff_log.slice(0, 20).map((s) => (
              <li key={s.event_id}>
                <span>{s.brief}</span>
                <span className="adm-muted">
                  {s.by ? s.by.name : ""}, {when(s.at)}
                </span>
              </li>
            ))}
            {data.staff_log.length ? null : <li className="adm-muted">{at("common.empty")}</li>}
          </ul>
        </Panel>
      </div>
    </>
  );
}

// --- клиенты --------------------------------------------------------------------------------------------------------------
/** Вход гостей сайта: одна кнопка на оба банка. Дома гостей нет — нет и панели. */
function GuestEntryPanel({ allowed }: { allowed: boolean }) {
  const desk = useDesk();
  // дома гостей нет — и спрашивать о них раз в десять секунд незачем: в консоли копились 404 (круг 3, С18)
  const site = desk.header.public === true;
  const state = useLoad(async () => (site ? await desk.api.guestEntry().catch(() => null) : null), [site], site ? 10000 : 0);
  const action = useAction();
  const now = state.data;
  if (!now) return null;
  const flip = () =>
    void action.run(
      () => desk.api.setGuestEntry(!now.open),
      (result) => {
        const r = result as GuestEntry;
        state.reload();
        return at(r.open ? "clients.entry_opened" : "clients.entry_closed", { n: num(r.out ?? 0) });
      },
    );
  const resetLimit = () =>
    void action.run(
      () => desk.api.resetGuestLimit(),
      (result) => at("clients.limit_done", { n: num((result as { reset: number }).reset) }),
    );
  return (
    <>
      <Notes error={action.error} note={action.note} />
      <Panel>
        <div className="adm-entry" data-open={now.open ? "true" : "false"}>
          <div>
            <p className="adm-ops__title">{at("clients.entry_title")}</p>
            <p className="adm-muted">{at(now.open ? "clients.entry_on" : "clients.entry_off", { n: num(now.count), limit: num(now.limit) })}</p>
          </div>
          {allowed ? (
            <Button kind={now.open ? "danger" : "main"} onClick={flip} disabled={action.busy}>
              {at(now.open ? "clients.entry_close" : "clients.entry_open")}
            </Button>
          ) : null}
        </div>
        <div className="adm-entry">
          <div>
            <p className="adm-ops__title">{at("clients.limit_title")}</p>
            <p className="adm-muted">{at("clients.limit_hint")}</p>
          </div>
          {allowed ? (
            <Button kind="main" onClick={resetLimit} disabled={action.busy}>
              {at("clients.limit_reset")}
            </Button>
          ) : null}
        </div>
      </Panel>
    </>
  );
}

export function ClientsSection() {
  const desk = useDesk();
  const state = useLoad(() => desk.api.clients(), [], 10000);
  const action = useAction();
  const [guests, setGuests] = useState(false);
  const data = state.data;
  if (!data) return <Loading state={state} />;
  const allowed = can(desk, "clients");
  const any = data.items.some((c) => c.guest);
  const items = data.items.filter((c) => !guests || c.guest);
  return (
    <>
      <p className="adm-lead">{at("clients.lead")}</p>
      <GuestEntryPanel allowed={allowed} />
      {any ? (
        <div className="adm-seg" role="group" aria-label={at("clients.show")}>
          {[false, true].map((g) => (
            <button key={String(g)} type="button" aria-pressed={guests === g} onClick={() => setGuests(g)}>
              {at(g ? "clients.guests" : "clients.everyone")}
            </button>
          ))}
        </div>
      ) : null}
      <Notes error={action.error} note={action.note} />
      <Panel>
        <ul className="adm-clients">
          {items.map((c) => (
            <li key={c.user} data-off={c.enabled ? undefined : "true"}>
              <div className="adm-ops__main">
                <p className="adm-ops__title">{clientName(c)}</p>
                <p className="adm-muted">
                  {at("clients.turns", { n: num(c.turns) })}, {c.last_at ? at("clients.last", { at: when(c.last_at) }) : at("clients.never")}
                  {c.stand ? `, ${at("clients.stand")}` : ""}
                  {c.guest ? `, ${at("clients.guest")}` : ""}
                </p>
                <p className="adm-muted">{c.telegram ? at("clients.telegram") : at("clients.no_telegram")}</p>
              </div>
              <div className="adm-row">
                {c.turns ? (
                  <Button kind="quiet" onClick={() => desk.open("journal", `user=${c.user}`)}>
                    {at("clients.open")}
                  </Button>
                ) : null}
                {c.telegram && allowed ? (
                  <Button disabled={action.busy} onClick={() => void action.run(() => desk.api.unlink(c.client_id), (r) => at("clients.unlinked", { n: (r as { unlinked: number }).unlinked }))}>
                    {at("clients.unlink")}
                  </Button>
                ) : null}
                <Toggle
                  on={c.enabled}
                  disabled={!allowed || action.busy || !c.client_id}
                  label={`${clientName(c)}: ${c.enabled ? at("clients.on") : at("clients.off")}`}
                  onChange={(v) => void action.run(async () => { await desk.api.switchClient(c.client_id, v); state.reload(); })}
                />
              </div>
            </li>
          ))}
        </ul>
      </Panel>
      <SectionHistory section="clients" />
    </>
  );
}

// --- тексты ------------------------------------------------------------------------------------------------------------------
const SHOWN = 60;

export function TextsSection() {
  const desk = useDesk();
  const state = useLoad(() => desk.api.texts(), []);
  const action = useAction();
  const [filter, setFilter] = useState("");
  const [changedOnly, setChangedOnly] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [value, setValue] = useState("");
  const [preview, setPreview] = useState<string | null>(null);
  const data = state.data;
  if (!data) return <Loading state={state} />;
  const low = filter.toLowerCase();
  const items = data.items.filter((r) => (!changedOnly || r.override !== null) && (!low || r.key.toLowerCase().includes(low) || (r.override ?? r.text).toLowerCase().includes(low)));
  const show = (text: string) =>
    void desk.api
      .preview(text)
      .then((r) => setPreview(r.text))
      .catch(() => setPreview(null));
  const save = (key: string, text: string | null) =>
    void action.run(async () => {
      await desk.api.setText(key, text);
      setOpen(null);
      state.reload();
    }, at("common.saved"));
  return (
    <>
      <p className="adm-lead">{at("texts.lead")}</p>
      <div className="adm-toolbar">
        <Field label={at("texts.search")}>
          <input className="adm-input" value={filter} onChange={(e) => setFilter(e.target.value)} />
        </Field>
        <label className="adm-check">
          <input type="checkbox" checked={changedOnly} onChange={(e) => setChangedOnly(e.target.checked)} />
          <span>{at("texts.changed_only")}</span>
        </label>
        <p className="adm-muted">{filter ? at("texts.found", { n: num(items.length) }) : at("texts.count", { total: num(data.items.length), changed: data.items.filter((r) => r.override !== null).length })}</p>
      </div>
      <Notes error={action.error} note={action.note} />
      <Panel>
        <ul className="adm-texts">
          {items.slice(0, SHOWN).map((r) => (
            <li key={r.key}>
              <div className="adm-texts__row">
                <div className="adm-ops__main">
                  <p>{r.override ?? r.text}</p>
                  <p className="adm-muted">
                    {r.key}
                    {r.override !== null ? ` — ${at("texts.changed")}` : ""}
                  </p>
                </div>
                <Button
                  kind="quiet"
                  label={`${at("texts.edit")}: ${r.key}`}
                  onClick={() => {
                    const next = open === r.key ? null : r.key;
                    setOpen(next);
                    setValue(r.override ?? r.text);
                    setPreview(null);
                    if (next) show(r.override ?? r.text);
                  }}
                >
                  {at("texts.edit")}
                </Button>
              </div>
              {open === r.key ? (
                <div className="adm-texts__edit">
                  <textarea
                    className="adm-input"
                    rows={3}
                    aria-label={r.key}
                    value={value}
                    onChange={(e) => {
                      setValue(e.target.value);
                      show(e.target.value);
                    }}
                  />
                  {preview !== null ? (
                    <p className="adm-quote">
                      <span className="adm-muted">{at("texts.preview")}: </span>
                      {preview}
                    </p>
                  ) : null}
                  {r.override !== null ? (
                    <p className="adm-muted">
                      {at("texts.original")}: {r.text}
                    </p>
                  ) : null}
                  <div className="adm-row">
                    <Button kind="main" disabled={action.busy} onClick={() => save(r.key, value)}>
                      {at("common.save")}
                    </Button>
                    {r.override !== null ? (
                      <Button disabled={action.busy} onClick={() => save(r.key, null)}>
                        {at("texts.reset")}
                      </Button>
                    ) : null}
                    <Button kind="quiet" onClick={() => setOpen(null)}>
                      {at("common.cancel")}
                    </Button>
                  </div>
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      </Panel>
      <Panel title={at("common.history")}>
        <History items={data.history} />
      </Panel>
    </>
  );
}

// --- стенд и показ -----------------------------------------------------------------------------------------------------------
export function StandSection() {
  const desk = useDesk();
  const state = useLoad(() => desk.api.stand(), [], 5000);
  const action = useAction();
  const [mode, setMode] = useState("once");
  const [limits, setLimits] = useState<Record<string, string>>({});
  const data = state.data;
  if (!data) return <Loading state={state} />;
  const act = (run: () => Promise<unknown>, done?: string) =>
    void action.run(async () => {
      await run();
      state.reload();
    }, done);
  return (
    <>
      <Notes error={action.error} note={action.note} />
      <TwoBanksLink />
      <Panel title={at("stand.jury")}>
        {data.enabled && data.board ? (
          <>
            <div className="adm-stand">
              {data.board.qr ? <img className="adm-stand__qr" src={data.board.qr} alt={at("stand.link")} /> : null}
              <div className="adm-stats adm-stats--two">
                <Stat label={at("stand.participants")} value={`${num(data.board.participants)} / ${num(data.board.max_participants)}`} />
                <Stat label={at("stand.messages")} value={num(data.board.messages)} />
                <Stat label={at("stand.spent")} value={`${(data.limits?.spent_usd ?? "0").slice(0, 5).replace(".", ",")} / ${(data.limits?.cap_usd ?? "0").replace(".", ",")}`} />
                <Stat label={at("stand.unsigned")} value={num(data.board.unsigned_out)} tone={data.board.unsigned_out ? "danger" : undefined} />
              </div>
            </div>
            {data.board.link ? <p className="adm-muted">{data.board.link}</p> : null}
            <div className="adm-row">
              <Button disabled={action.busy} onClick={() => act(() => desk.api.standCode())}>
                {at("stand.new_code")}
              </Button>
              <Button disabled={action.busy} onClick={() => act(() => desk.api.standReset())}>
                {at("stand.reset")}
              </Button>
            </div>
            <form
              className="adm-settings"
              onSubmit={(e) => {
                e.preventDefault();
                const body = Object.fromEntries(Object.entries(limits).filter(([, v]) => v.trim()).map(([k, v]) => [k, Number(v.replace(",", "."))]));
                if (Object.keys(body).length) act(() => desk.api.standLimits(body));
                setLimits({});
              }}
            >
              {(["max_participants", "max_messages", "cap_usd"] as const).map((k) => (
                <label key={k} className="adm-setting">
                  <span>{at(k === "cap_usd" ? "stand.cap" : k === "max_messages" ? "stand.max_messages" : "stand.max_participants")}</span>
                  <input className="adm-input" inputMode="decimal" placeholder={String(data.limits?.[k] ?? "")} value={limits[k] ?? ""} onChange={(e) => setLimits({ ...limits, [k]: e.target.value })} />
                </label>
              ))}
              <Button type="submit" disabled={action.busy}>
                {at("common.save")}
              </Button>
            </form>
          </>
        ) : (
          <p className="adm-muted">{at("stand.off")}</p>
        )}
      </Panel>
      {data.faults ? (
        <Panel
          title={at("stand.faults")}
          lead={at("stand.faults_lead")}
          actions={
            data.faults.items.length ? (
              <Button disabled={action.busy} onClick={() => act(() => desk.api.clearFaults())}>
                {at("stand.clear")}
              </Button>
            ) : null
          }
        >
          <div className="adm-seg" role="group" aria-label={at("stand.faults")}>
            {["once", "always"].map((m) => (
              <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}>
                {atOr(`stand.${m}`, m)}
              </button>
            ))}
          </div>
          <ul className="adm-faults">
            {Object.keys(data.faults.types).map((type) => {
              const on = data.faults?.items.some((f) => f.type === type);
              return (
                <li key={type}>
                  <Button disabled={action.busy || on} onClick={() => act(() => desk.api.addFault(type, mode))}>
                    {atOr(`stand.fault_types.${type}`, type)}
                  </Button>
                  {on ? <Pill tone="warn">{at("stand.fault_on")}</Pill> : null}
                </li>
              );
            })}
          </ul>
        </Panel>
      ) : (
        <Panel title={at("stand.faults")}>
          <p className="adm-muted">{at("stand.bank_down")}</p>
        </Panel>
      )}
      <div className="adm-grid">
        <Panel title={at("stand.data")} lead={at("stand.data_lead")}>
          <Button kind="danger" disabled={action.busy || !data.bank} onClick={() => act(() => desk.api.dataReset(), at("stand.data_done"))}>
            {at("stand.data_reset")}
          </Button>
        </Panel>
        <Panel title={at("stand.journal")} lead={at("stand.journal_lead")}>
          <div className="adm-row">
            {(["edit", "delete", "restore"] as const).map((a) => (
              <Button key={a} disabled={action.busy} onClick={() => act(() => desk.api.tamper(a))}>
                {at(`stand.tamper_${a}`)}
              </Button>
            ))}
          </div>
        </Panel>
      </div>
    </>
  );
}

// --- отчёты --------------------------------------------------------------------------------------------------------------------
const REPORTS = ["journal", "ratings", "corpus", "exams", "changes"] as const;
const EXT = { journal: "jsonl", ratings: "csv", corpus: "jsonl", exams: "json", changes: "csv" };

export function ReportsSection() {
  const desk = useDesk();
  const action = useAction();
  const today = new Date().toISOString().slice(0, 10);
  const get = (name: (typeof REPORTS)[number]) => void action.run(async () => saveFile(await desk.api.report(name), `${name}-${today}.${EXT[name]}`));
  const guests = () => void action.run(async () => saveFile(await desk.api.guestTalks(), `guests-${today}.jsonl`));
  return (
    <>
      <p className="adm-lead">{at("reports.lead")}</p>
      <Notes error={action.error} note={action.note} />
      <Panel>
        <ul className="adm-exams">
          {REPORTS.map((r) => (
            <li key={r}>
              <div>
                <p className="adm-ops__title">{at(`reports.${r}`)}</p>
                <p className="adm-muted">{at(`reports.${r}_about`)}</p>
              </div>
              <Button icon="download" disabled={action.busy} onClick={() => get(r)} label={`${at("reports.download")}: ${at(`reports.${r}`)}`}>
                {at("reports.download")}
              </Button>
            </li>
          ))}
          {can(desk, "guests") ? (
            <li>
              <div>
                <p className="adm-ops__title">{at("reports.guests")}</p>
                <p className="adm-muted">{at("reports.guests_about")}</p>
              </div>
              <Button icon="download" disabled={action.busy} onClick={guests} label={`${at("reports.download")}: ${at("reports.guests")}`}>
                {at("reports.download")}
              </Button>
            </li>
          ) : null}
        </ul>
      </Panel>
    </>
  );
}
