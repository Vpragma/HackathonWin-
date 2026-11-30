import { useState, type FormEvent } from "react";
import { Icon } from "../components/Icon";
import { formatDate } from "../format/date";
import { Bars } from "./charts";
import { at, atOr, type AdminKey } from "./text";
import type { Change, OperationRow, SettingView } from "./types";
import { Button, can, Empty, Field, Loading, Notes, num, Panel, percent, Pill, Stat, Toggle, usd, useChange, useDesk, useLoad, when } from "./ui";

// --- изменения: кто, когда, что было и что стало ----------------------------------------------------------------------
export function History({ items }: { items: Change[] }) {
  if (!items.length) return <Empty text={at("common.no_history")} />;
  return (
    <ul className="adm-history">
      {items.map((c) => (
        <li key={c.id}>
          <p>
            <b>{c.title}</b> <span>{c.status === "pending" ? at("common.was_will", { before: c.before, after: c.after }) : at("common.was_now", { before: c.before, after: c.after })}</span>
          </p>
          <p className="adm-muted">
            {when(c.at)}, {c.by ? at("common.by", { name: c.by.name, role: c.by.role_title.toLowerCase() }) : "—"}
            {c.second ? ` + ${c.second.name}, ${c.second.role_title.toLowerCase()}` : ""}
            {c.status === "pending" ? ` — ${at("common.asked").toLowerCase()}` : ""}
            {c.status === "rejected" ? ` — ${at("pending.reject").toLowerCase()}` : ""}
          </p>
        </li>
      ))}
    </ul>
  );
}

const SHOWN_CHANGES = 12;

/** История раздела панелью: обновляется, когда меняется шапка (новое изменение, решение второго). */
export function SectionHistory({ section }: { section: string }) {
  const desk = useDesk();
  const now = `${desk.header.stop_level}-${desk.header.pending.map((c) => c.id).join()}`;
  const state = useLoad(() => desk.api.changes(section), [section, now], 8000);
  if (!state.data?.items.length) return null;
  return (
    <Panel title={at("common.history")}>
      <History items={state.data.items.slice(0, SHOWN_CHANGES)} />
    </Panel>
  );
}

/** Изменения, которые ждут второго: видно на каждом экране пульта. */
export function PendingBar() {
  const desk = useDesk();
  const { busy, error, run } = useChange();
  const items = desk.header.pending;
  if (!items.length) return null;
  return (
    <section className="adm-pending" aria-label={at("pending.title", { count: items.length })}>
      <h2>{at("pending.title", { count: items.length })}</h2>
      <p className="adm-muted">{at("pending.lead")}</p>
      <ul>
        {items.map((c) => (
          <li key={c.id}>
            <div>
              <p>
                <b>{c.title}</b>: {at("common.was_will", { before: c.before, after: c.after })}
              </p>
              <p className="adm-muted">
                {c.by ? at("common.by", { name: c.by.name, role: c.by.role_title.toLowerCase() }) : ""}, {when(c.at)}
              </p>
            </div>
            <div className="adm-row">
              {c.can_confirm ? (
                <>
                  <Button kind="main" disabled={busy} onClick={() => void run(() => desk.api.decide(c.id, true))}>
                    {at("pending.confirm")}
                  </Button>
                  <Button disabled={busy} onClick={() => void run(() => desk.api.decide(c.id, false))}>
                    {at("pending.reject")}
                  </Button>
                </>
              ) : c.by?.id === desk.header.me.id ? (
                <>
                  <span className="adm-muted">{at("pending.cannot")}</span>
                  <Button kind="quiet" disabled={busy} onClick={() => void run(() => desk.api.decide(c.id, false))}>
                    {at("pending.withdraw")}
                  </Button>
                </>
              ) : (
                <span className="adm-muted">{at("pending.cannot")}</span>
              )}
            </div>
          </li>
        ))}
      </ul>
      <Notes error={error} note={null} />
    </section>
  );
}

// --- стоп-кран -----------------------------------------------------------------------------------------------------------
export function StopSection() {
  const desk = useDesk();
  const { busy, error, note, change } = useChange();
  const level = desk.header.stop_level;
  const allowed = can(desk, "stop");
  const waiting = desk.header.pending.some((c) => c.key === "stop.level");
  return (
    <>
      <p className="adm-lead">{at("stop.lead")}</p>
      <div className="adm-stop" data-level={level}>
        <p className="adm-stop__now">{at("stop.now")}</p>
        <p className="adm-stop__state">{at(`stop.level_${level}` as AdminKey)}</p>
        <p>{at(`stop.level_${level}_about` as AdminKey)}</p>
        <div className="adm-stop__actions">
          {level === 0 ? (
            <button type="button" className="adm-stop__btn" disabled={!allowed || busy} onClick={() => void change("stop.level", 1)}>
              <Icon name="stop" size={28} />
              <span>{at("stop.pull")}</span>
            </button>
          ) : null}
          {level < 2 ? (
            <Button kind="danger" disabled={!allowed || busy} onClick={() => void change("stop.level", 2)}>
              {at("stop.off")}
            </Button>
          ) : null}
          {level > 0 ? (
            <Button kind="main" disabled={!allowed || busy || waiting} onClick={() => void change("stop.level", 0)}>
              {at("stop.lift")}
            </Button>
          ) : null}
        </div>
        {level > 0 ? <p className="adm-muted">{waiting ? at("common.asked") : at("common.danger_note")}</p> : null}
        <Notes error={error} note={note} />
      </div>
      <SectionHistory section="stop" />
    </>
  );
}

// --- операции --------------------------------------------------------------------------------------------------------------
export function OperationsSection() {
  const desk = useDesk();
  const state = useLoad(() => desk.api.operations(), [], 10000);
  const { busy, error, note, change } = useChange();
  const [filter, setFilter] = useState("");
  const [used, setUsed] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const data = state.data;
  if (!data) return <Loading state={state} />;
  const allowed = can(desk, "operations");
  const items = data.items.filter((o) => (!used || o.calls > 0) && (!filter || o.title.toLowerCase().includes(filter.toLowerCase())));
  const sections = [...new Set(items.map((o) => o.section))];
  const off = data.items.filter((o) => !o.enabled).length;
  const set = async (key: string, value: unknown) => {
    if (await change(key, value)) state.reload();
  };
  return (
    <>
      <p className="adm-lead">{at("operations.lead")}</p>
      <div className="adm-toolbar">
        <Field label={at("operations.filter")}>
          <input className="adm-input" value={filter} onChange={(e) => setFilter(e.target.value)} />
        </Field>
        <label className="adm-check">
          <input type="checkbox" checked={used} onChange={(e) => setUsed(e.target.checked)} />
          <span>{at("operations.only_used")}</span>
        </label>
        <p className="adm-muted">{at("operations.count", { total: data.items.length, off })}</p>
      </div>
      <Notes error={error} note={note} />
      {sections.map((s) => (
        <Panel key={s} title={s}>
          <ul className="adm-ops">
            {items
              .filter((o) => o.section === s)
              .map((o) => (
                <li key={o.name} data-off={o.enabled ? undefined : "true"}>
                  <div className="adm-ops__row">
                    <Toggle on={o.enabled} disabled={!allowed || busy} label={`${o.title}: ${o.enabled ? at("operations.on") : at("operations.off")}`} onChange={(next) => void set(`op.${o.name}.enabled`, next)} />
                    <div className="adm-ops__main">
                      <p className="adm-ops__title">{o.title}</p>
                      <p className="adm-muted">
                        {o.risk === "DRAFT" || o.risk === "draft" ? at("operations.draft") : at("operations.read")}
                        {o.max_amount ? `, ${at("operations.limit")}: ${num(o.max_amount)}` : ""}
                        {o.clients.length ? `, ${at("operations.only", { count: o.clients.length })}` : ""}
                      </p>
                    </div>
                    <p className="adm-ops__num">
                      <span className="adm-muted">{at("operations.calls")}</span> <b className="num">{num(o.calls)}</b>
                    </p>
                    <p className="adm-ops__num" data-bad={o.error_pct > 10 ? "true" : undefined}>
                      <span className="adm-muted">{at("operations.errors")}</span> <b className="num">{o.errors ? percent(o.error_pct) : "0"}</b>
                    </p>
                    {allowed ? (
                      <Button kind="quiet" onClick={() => setOpen(open === o.name ? null : o.name)} label={`${at("operations.edit")}: ${o.title}`}>
                        {at("operations.edit")}
                      </Button>
                    ) : null}
                  </div>
                  {open === o.name ? <OperationEdit op={o} busy={busy} set={set} /> : null}
                </li>
              ))}
          </ul>
        </Panel>
      ))}
      <SectionHistory section="operations" />
    </>
  );
}

function OperationEdit({ op, busy, set }: { op: OperationRow; busy: boolean; set: (key: string, value: unknown) => Promise<void> }) {
  const [limit, setLimit] = useState(op.max_amount ?? "");
  const [clients, setClients] = useState(op.clients.join(", "));
  const list = clients.split(/[,\s]+/).filter(Boolean);
  return (
    <form
      className="adm-ops__edit"
      onSubmit={(e) => {
        e.preventDefault();
        void (async () => {
          if ((op.max_amount ?? "") !== limit.trim()) await set(`op.${op.name}.max_amount`, limit.trim() || null);
          if (list.join() !== op.clients.join()) await set(`op.${op.name}.clients`, list);
        })();
      }}
    >
      <Field label={at("operations.limit")}>
        <input className="adm-input" inputMode="decimal" value={limit} placeholder={at("common.no_limit")} onChange={(e) => setLimit(e.target.value)} />
      </Field>
      <Field label={at("operations.clients")} hint={at("operations.clients_hint")}>
        <input className="adm-input" value={clients} placeholder={at("operations.everyone")} onChange={(e) => setClients(e.target.value)} />
      </Field>
      <Button type="submit" kind="main" disabled={busy}>
        {at("common.save")}
      </Button>
    </form>
  );
}

// --- правила и пределы -------------------------------------------------------------------------------------------------------
function NumberSetting({ view, disabled, onSave, unit }: { view: SettingView; disabled: boolean; onSave: (value: unknown) => void; unit?: "int" | "money" }) {
  const [value, setValue] = useState<string | null>(null);
  const shown = value ?? (view.value === null ? "" : String(view.value));
  const changed = value !== null && value !== (view.value === null ? "" : String(view.value));
  return (
    <form
      className="adm-setting"
      onSubmit={(e) => {
        e.preventDefault();
        const raw = shown.trim();
        onSave(raw === "" ? null : unit === "int" ? Number(raw) : raw);
        setValue(null);
      }}
    >
      <label>
        <span>{view.title}</span>
        <input className="adm-input" inputMode="decimal" value={shown} placeholder={at("common.no_limit")} disabled={disabled} onChange={(e) => setValue(e.target.value)} />
      </label>
      {changed ? (
        <Button type="submit" kind="main" disabled={disabled}>
          {at("common.save")}
        </Button>
      ) : view.pending ? (
        <Pill tone="warn">{at("common.asked")}</Pill>
      ) : null}
    </form>
  );
}

interface Payee {
  id: string;
  note: string;
}

function PayeeList({ view, lead, disabled, onSave }: { view: SettingView; lead: string; disabled: boolean; onSave: (value: Payee[]) => void }) {
  const items = (view.value as Payee[] | null) ?? [];
  const [id, setId] = useState("");
  const [note, setNote] = useState("");
  const add = (e: FormEvent) => {
    e.preventDefault();
    if (!id.trim()) return;
    onSave([...items, { id: id.trim(), note: note.trim() }]);
    setId("");
    setNote("");
  };
  return (
    <div className="adm-payees">
      <h3 className="adm-sub">{view.title}</h3>
      <p className="adm-muted">{lead}</p>
      {view.pending ? <Pill tone="warn">{at("common.asked")}</Pill> : null}
      <ul className="adm-tags">
        {items.map((p) => (
          <li key={p.id}>
            <span>{p.note ? `${p.note}, ${p.id}` : p.id}</span>
            {disabled ? null : (
              <button type="button" aria-label={`${at("common.remove")}: ${p.note || p.id}`} onClick={() => onSave(items.filter((x) => x.id !== p.id))}>
                <Icon name="close" size={16} />
              </button>
            )}
          </li>
        ))}
        {items.length ? null : <li className="adm-muted">{at("common.empty")}</li>}
      </ul>
      {disabled ? null : (
        <form className="adm-inline" onSubmit={add}>
          <input className="adm-input" aria-label={at("rules.payee_id")} placeholder={at("rules.payee_id")} value={id} onChange={(e) => setId(e.target.value)} />
          <input className="adm-input" aria-label={at("rules.payee_note")} placeholder={at("rules.payee_note")} value={note} onChange={(e) => setNote(e.target.value)} />
          <Button type="submit" disabled={!id.trim()}>
            {at("common.add")}
          </Button>
        </form>
      )}
    </div>
  );
}

export function RulesSection() {
  const desk = useDesk();
  const state = useLoad(() => desk.api.rules(), [], 12000);
  const { busy, error, note, change } = useChange();
  const [word, setWord] = useState("");
  const data = state.data;
  if (!data) return <Loading state={state} />;
  const s = data.settings;
  const disabled = !can(desk, "rules") || busy;
  const save = async (key: string, value: unknown) => {
    if (await change(key, value)) state.reload();
  };
  const one = (key: string): SettingView => s[key] ?? { key, title: key, value: null, shown: "", pending: null };
  const off = (one("fraud.off").value as string[] | null) ?? [];
  const words = (one("fraud.words").value as string[] | null) ?? [];
  const enabled = Boolean(one("fraud.enabled").value);
  return (
    <>
      <Notes error={error} note={note} />
      <Panel
        title={at("rules.fraud")}
        lead={at("rules.fraud_lead")}
        actions={
          <>
            {one("fraud.enabled").pending ? <Pill tone="warn">{at("common.asked")}</Pill> : null}
            <Toggle on={enabled} disabled={disabled} label={at("rules.fraud")} onChange={(v) => void save("fraud.enabled", v)} />
          </>
        }
      >
        <ul className="adm-signals">
          {data.signals.map((x) => (
            <li key={x.code}>
              <span>{x.title}</span>
              <Pill tone={x.weak ? "neutral" : "warn"}>{x.weak ? at("rules.weak") : at("rules.strong")}</Pill>
              {x.weak ? (
                <Toggle
                  on={!off.includes(x.code)}
                  disabled={disabled}
                  label={x.title}
                  onChange={(v) => void save("fraud.off", v ? off.filter((c) => c !== x.code) : [...off, x.code])}
                />
              ) : (
                <Icon name="lock" size={18} />
              )}
            </li>
          ))}
        </ul>
        <div className="adm-settings">
          <NumberSetting view={one("fraud.pause_s")} unit="int" disabled={disabled} onSave={(v) => void save("fraud.pause_s", v)} />
          <NumberSetting view={one("fraud.stop_score")} unit="int" disabled={disabled} onSave={(v) => void save("fraud.stop_score", v)} />
          <NumberSetting view={one("fraud.spike_factor")} disabled={disabled} onSave={(v) => void save("fraud.spike_factor", v)} />
          <NumberSetting view={one("fraud.spike_floor")} disabled={disabled} onSave={(v) => void save("fraud.spike_floor", v)} />
          <NumberSetting view={one("fraud.night_from")} unit="int" disabled={disabled} onSave={(v) => void save("fraud.night_from", v)} />
          <NumberSetting view={one("fraud.night_to")} unit="int" disabled={disabled} onSave={(v) => void save("fraud.night_to", v)} />
        </div>
        <h3 className="adm-sub">{at("rules.words")}</h3>
        <p className="adm-muted">{at("rules.words_lead")}</p>
        <ul className="adm-tags">
          {words.map((w) => (
            <li key={w}>
              <span>{w}</span>
              {disabled ? null : (
                <button type="button" aria-label={`${at("common.remove")}: ${w}`} onClick={() => void save("fraud.words", words.filter((x) => x !== w))}>
                  <Icon name="close" size={16} />
                </button>
              )}
            </li>
          ))}
          {words.length ? null : <li className="adm-muted">{at("common.empty")}</li>}
        </ul>
        {disabled ? null : (
          <form
            className="adm-inline"
            onSubmit={(e) => {
              e.preventDefault();
              if (word.trim()) void save("fraud.words", [...words, word.trim()]);
              setWord("");
            }}
          >
            <input className="adm-input" aria-label={at("rules.word")} placeholder={at("rules.word")} value={word} onChange={(e) => setWord(e.target.value)} />
            <Button type="submit" disabled={!word.trim()}>
              {at("common.add")}
            </Button>
          </form>
        )}
      </Panel>
      <Panel title={at("rules.limits")}>
        <div className="adm-settings">
          <NumberSetting view={one("limits.draft_amount")} disabled={disabled} onSave={(v) => void save("limits.draft_amount", v)} />
          <NumberSetting view={one("limits.day_amount")} disabled={disabled} onSave={(v) => void save("limits.day_amount", v)} />
          <NumberSetting view={one("limits.day_count")} unit="int" disabled={disabled} onSave={(v) => void save("limits.day_count", v)} />
        </div>
      </Panel>
      <Panel title={at("rules.payees")}>
        <div className="adm-two">
          <PayeeList view={one("payees.blocked")} lead={at("rules.blocked_lead")} disabled={disabled} onSave={(v) => void save("payees.blocked", v)} />
          <PayeeList view={one("payees.trusted")} lead={at("rules.trusted_lead")} disabled={disabled} onSave={(v) => void save("payees.trusted", v)} />
        </div>
      </Panel>
      <Panel title={at("common.history")}>
        <History items={data.history} />
      </Panel>
    </>
  );
}

// --- модель ---------------------------------------------------------------------------------------------------------------------
export function ModelSection() {
  const desk = useDesk();
  const state = useLoad(() => desk.api.model(), [], 10000);
  const { busy, error, note, change } = useChange();
  const data = state.data;
  if (!data) return <Loading state={state} />;
  const current = data.settings["model.name"];
  const budget = data.settings["model.budget_usd"];
  const save = async (key: string, value: unknown) => {
    if (await change(key, value)) state.reload();
  };
  return (
    <>
      <p className="adm-lead">{at("model.lead")}</p>
      <div className="adm-stats adm-stats--three">
        <Stat label={at("model.now")} value={current?.shown ?? "—"} note={atOr(`model.modes.${data.mode}`, data.mode)} />
        <Stat label={at("model.spent")} value={usd(data.spend_today?.usd ?? "0", 3)} />
        <Stat label={at("model.budget")} value={usd(String(budget?.value ?? "0"), 2)} note={at("model.budget_note", { cap: data.budget_cap })} />
      </div>
      <Notes error={error} note={note} />
      {data.exam.due ? (
        <Panel
          tone="accent"
          title={at("model.exam_due")}
          actions={
            <Button kind="main" onClick={() => desk.open("exam")}>
              {at("model.retake")}
            </Button>
          }
        >
          {null}
        </Panel>
      ) : null}
      <Panel>
        <ul className="adm-models">
          {data.models.map((m) => {
            const on = current?.value === m.name;
            const asked = current?.pending && current.pending.after === m.title;
            return (
              <li key={m.name} data-on={on ? "true" : undefined}>
                <div>
                  <p className="adm-ops__title">{m.title}</p>
                  <p className="adm-muted">{on ? at("model.chosen") : m.ready ? at("model.ready") : at("model.not_ready")}</p>
                </div>
                {on ? (
                  <Icon name="check" size={22} />
                ) : asked ? (
                  <Pill tone="warn">{at("common.asked")}</Pill>
                ) : (
                  <Button disabled={!m.ready || busy || Boolean(current?.pending)} onClick={() => void save("model.name", m.name)}>
                    {at("model.choose")}
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
        <p className="adm-muted">
          {at("model.mode")}: {atOr(`model.modes.${data.mode}`, data.mode)}. {at("model.mode_note")}
        </p>
        <div className="adm-row adm-row--apart">
          <p className="adm-muted">{at("model.key_note")}</p>
          {data.exam.due ? null : (
            <Button kind="quiet" onClick={() => desk.open("exam")}>
              {at("model.retake")}
            </Button>
          )}
        </div>
        {data.exam.last_at ? <p className="adm-muted">{at("model.exam_passed", { at: when(data.exam.last_at) })}</p> : null}
      </Panel>
      <Panel>
        <div className="adm-settings">{budget ? <NumberSetting view={budget} disabled={busy} onSave={(v) => void save("model.budget_usd", v)} /> : null}</div>
      </Panel>
      <Panel title={at("model.days")}>
        <Bars rows={data.days.map((d) => ({ key: d.day, label: formatDate(d.day).slice(0, 5), value: Number(d.usd), text: Number(d.usd).toFixed(3).replace(".", ",") }))} />
      </Panel>
      <Panel title={at("common.history")}>
        <History items={data.history} />
      </Panel>
    </>
  );
}
