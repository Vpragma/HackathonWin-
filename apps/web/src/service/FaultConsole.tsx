import { useCallback, useEffect, useId, useState, type FormEvent } from "react";
import type { AssistantState, Fault, FaultsState, ServiceState } from "../api/service";
import { formatMoney } from "../format/money";
import { useSession } from "../session/SessionProvider";
import { useSite } from "../site/useSite";
import { hasText, t } from "../texts";

const ORDER = ["insufficient_funds", "invalid_requisites", "account_blocked", "limit_exceeded", "compliance_hold", "delay", "unavailable", "status_unknown"];
const DELAYS = ["3000", "8000", "15000"];

function typeLabel(type: string): string {
  const key = `faults.types.${type}.label`;
  return hasText(key) ? t(key) : type;
}

function atLabel(at: string): string {
  const key = `faults.at.${at}`;
  return hasText(key) ? t(key) : t("faults.operation_all");
}

/** Сколько сбоев включено — для слова «Сбоев: N» в шапке; null — пульт закрыт у банка. */
export function useFaultCount(refreshKey: number): number | null {
  const { api } = useSession();
  const site = useSite();
  const [count, setCount] = useState<number | null>(null);
  useEffect(() => {
    if (site.public || !site.ready) return; // на сайте по ссылке пульта сбоев у клиента нет: и спрашивать незачем
    let alive = true;
    api.service.faults().then(
      (f) => alive && setCount(f ? f.items.length : null),
      () => alive && setCount(null),
    );
    return () => {
      alive = false;
    };
  }, [api, refreshKey, site.public, site.ready]);
  return count;
}

/**
 * Пульт сбоев демо (work/DESIGN.md, 6.13): что включено, добавить сбой, подменить черновик мимо помощника,
 * задержанные на проверке, сброс демо. Жюри само выбирает, что сломать в банке.
 */
export function FaultConsole({ onChanged }: { onChanged: () => void }) {
  const { api } = useSession();
  const [faults, setFaults] = useState<FaultsState | null>(null);
  const [svc, setSvc] = useState<ServiceState | null>(null);
  const [assistant, setAssistant] = useState<AssistantState | null>(null);
  const [journalNote, setJournalNote] = useState<string | null>(null);
  const note = (r: { seq: number | null }) => (r.seq ? t("faults.journal.done", { seq: String(r.seq) }) : t("faults.journal.too_short"));
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [type, setType] = useState(ORDER[0]);
  const [at, setAt] = useState("");
  const [mode, setMode] = useState<"once" | "always">("once");
  const [client, setClient] = useState<"main" | "second">("main");
  const [delay, setDelay] = useState(DELAYS[1]);
  const [doc, setDoc] = useState("");
  const [amount, setAmount] = useState("");
  const [iban, setIban] = useState("");
  const [confirmReset, setConfirmReset] = useState(false);
  const [fresh, setFresh] = useState<string | null>(null);
  const formId = useId();

  const reload = useCallback(async () => {
    try {
      const [f, s, a] = await Promise.all([api.service.faults(), api.service.state().catch(() => null), api.service.assistant().catch(() => null)]);
      setFaults(f);
      setSvc(s);
      setAssistant(a);
      setError(false);
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, [api]);

  useEffect(() => {
    void reload();
  }, [reload]);

  const places = faults?.types[type] ?? [];
  const where = at && places.includes(at) ? at : places[0] ?? "";

  async function act(fn: () => Promise<unknown>) {
    setError(false);
    try {
      await fn();
      await reload();
      onChanged();
    } catch {
      setError(true);
    }
  }

  function addFault(e: FormEvent) {
    e.preventDefault();
    void act(async () => {
      const f = await api.service.addFault({ type, mode, at: where, client, params: type === "delay" ? { delay_ms: Number(delay) } : {} });
      setFresh(f.id);
    });
  }

  function tamper(e: FormEvent) {
    e.preventDefault();
    if (!doc || (!amount && !iban)) return;
    const value = amount.trim().replace(",", ".").replace(/\s/g, "");
    void act(() => api.service.tamper(doc, { ...(value ? { amount: value } : {}), ...(iban ? { payee_iban: iban.replace(/\s/g, "") } : {}) }));
  }

  if (loading) return <p role="status">{t("faults.loading")}</p>;

  const items: Fault[] = faults?.items ?? [];
  const awaiting = svc?.awaiting_signature ?? [];
  const held = svc?.on_hold ?? [];

  return (
    <div className="faults">
      <p className="faults__hint">{t("faults.hint")}</p>

      <section className="faults__section" aria-labelledby={`${formId}-active`}>
        <h3 id={`${formId}-active`} className="faults__title">
          {t("faults.active_title")}
        </h3>
        {items.length === 0 ? (
          <p className="empty">{t("faults.empty")}</p>
        ) : (
          <ul className="faults__list">
            {items.map((f) => (
              <li key={f.id} className="faults__item" data-fresh={fresh === f.id ? "true" : undefined}>
                <span className="faults__name">{typeLabel(f.type)}</span>
                <span className="faults__meta">
                  {atLabel(f.at)}, {t(`faults.modes.${f.mode}`)}, {f.client ? t(`faults.client.${f.client}`) : t("faults.client.all")}
                  {f.fired ? `, ${t("faults.fired", { count: String(f.fired) })}` : ""}
                </span>
                <button type="button" className="button button--text" onClick={() => void act(() => api.service.removeFault(f.id))}>
                  {t("faults.disable")}
                </button>
              </li>
            ))}
          </ul>
        )}
        {items.length > 1 ? (
          <button type="button" className="button button--text" onClick={() => void act(() => api.service.clearFaults())}>
            {t("faults.disable_all")}
          </button>
        ) : null}
      </section>

      <form className="faults__section" onSubmit={addFault} aria-labelledby={`${formId}-add`}>
        <h3 id={`${formId}-add`} className="faults__title">
          {t("faults.add_title")}
        </h3>
        <fieldset className="faults__types">
          <legend className="visually-hidden">{t("faults.add_title")}</legend>
          {ORDER.filter((k) => !faults || k in faults.types).map((k) => (
            <label key={k} className="faults__type">
              <input type="radio" name={`${formId}-type`} value={k} checked={type === k} onChange={() => setType(k)} />
              <span className="faults__type-text">
                <span className="faults__name">{typeLabel(k)}</span>
                {hasText(`faults.types.${k}.hint`) ? <span className="faults__meta">{t(`faults.types.${k}.hint` as Parameters<typeof t>[0])}</span> : null}
              </span>
            </label>
          ))}
        </fieldset>
        <div className="faults__params">
          {places.length > 1 ? (
            <label>
              {t("faults.where")}{" "}
              <select value={where} onChange={(e) => setAt(e.target.value)}>
                {places.map((p) => (
                  <option key={p} value={p}>
                    {atLabel(p)}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <label>
            {t("faults.times")}{" "}
            <select value={mode} onChange={(e) => setMode(e.target.value as "once" | "always")}>
              <option value="once">{t("faults.modes.once")}</option>
              <option value="always">{t("faults.modes.always")}</option>
            </select>
          </label>
          <label>
            {t("faults.whom")}{" "}
            <select value={client} onChange={(e) => setClient(e.target.value as "main" | "second")}>
              <option value="main">{t("faults.client.main")}</option>
              <option value="second">{t("faults.client.second")}</option>
            </select>
          </label>
          {type === "delay" ? (
            <label>
              {t("faults.delay_label")}{" "}
              <select value={delay} onChange={(e) => setDelay(e.target.value)}>
                {DELAYS.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
        </div>
        <button type="submit" className="button button--primary">
          {t("faults.enable")}
        </button>
      </form>

      <form className="faults__section" onSubmit={tamper} aria-labelledby={`${formId}-tamper`}>
        <h3 id={`${formId}-tamper`} className="faults__title">
          {t("faults.tamper_draft.label")}
        </h3>
        <p className="faults__meta">{t("faults.tamper_note")}</p>
        {awaiting.length === 0 ? (
          <p className="empty">{t("faults.no_awaiting")}</p>
        ) : (
          <div className="faults__params">
            <label>
              {t("faults.tamper_doc")}{" "}
              <select value={doc} onChange={(e) => setDoc(e.target.value)}>
                <option value="">—</option>
                {awaiting.map((d) => (
                  <option key={d.id} value={d.id}>
                    № {d.number}, {formatMoney(d.amount, "BYN")}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("faults.tamper_amount")} <input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
            </label>
            <label>
              {t("faults.tamper_iban")} <input value={iban} onChange={(e) => setIban(e.target.value)} />
            </label>
            <button type="submit" className="button button--secondary" disabled={!doc || (!amount && !iban)}>
              {t("faults.tamper_draft.label")}
            </button>
          </div>
        )}
      </form>

      {held.length ? (
        <section className="faults__section">
          <h3 className="faults__title">{t("faults.held_title")}</h3>
          <ul className="faults__list">
            {held.map((d) => (
              <li key={d.id} className="faults__item">
                <span className="faults__name">
                  № {d.number}, {formatMoney(d.amount, "BYN")}
                </span>
                <button type="button" className="button button--text" onClick={() => void act(() => api.service.hold(d.id, "release"))}>
                  {t("faults.hold_release")}
                </button>
                <button type="button" className="button button--text" onClick={() => void act(() => api.service.hold(d.id, "reject"))}>
                  {t("faults.hold_reject")}
                </button>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="faults__section" aria-labelledby={`${formId}-journal`}>
        <h3 id={`${formId}-journal`} className="faults__title">
          {t("faults.journal.title")}
        </h3>
        <p className="faults__meta">{journalNote ?? t("faults.journal.hint")}</p>
        <div className="faults__row">
          <button type="button" className="button button--secondary" onClick={() => void act(async () => setJournalNote(note(await api.service.tamperJournal("edit"))))}>
            {t("faults.journal.edit")}
          </button>
          <button type="button" className="button button--secondary" onClick={() => void act(async () => setJournalNote(note(await api.service.tamperJournal("delete"))))}>
            {t("faults.journal.delete")}
          </button>
          <button
            type="button"
            className="button button--text"
            onClick={() =>
              void act(async () => {
                await api.service.restoreJournal();
                setJournalNote(t("faults.journal.restored"));
              })
            }
          >
            {t("faults.journal.restore")}
          </button>
        </div>
      </section>

      {assistant ? (
        <section className="faults__section" aria-labelledby={`${formId}-assistant`}>
          <h3 id={`${formId}-assistant`} className="faults__title">
            {t("faults.assistant.title")}
          </h3>
          <p className="faults__meta" role="status" data-assistant={assistant.enabled ? "on" : "off"}>
            {assistant.enabled ? t("faults.assistant.on") : t("faults.assistant.off")}
          </p>
          <button type="button" className="button button--secondary" onClick={() => void act(() => api.service.setAssistant(!assistant.enabled))}>
            {assistant.enabled ? t("faults.assistant.disable") : t("faults.assistant.enable")}
          </button>
        </section>
      ) : null}

      <section className="faults__section">
        {confirmReset ? (
          <p className="faults__confirm">
            {t("faults.reset_confirm")}{" "}
            <button
              type="button"
              className="button button--secondary"
              onClick={() =>
                void act(async () => {
                  await api.service.reset();
                  setConfirmReset(false);
                })
              }
            >
              {t("faults.reset_demo")}
            </button>{" "}
            <button type="button" className="button button--text" onClick={() => setConfirmReset(false)}>
              {t("actions.cancel")}
            </button>
          </p>
        ) : (
          <button type="button" className="button button--secondary" onClick={() => setConfirmReset(true)}>
            {t("faults.reset_demo")}
          </button>
        )}
      </section>

      {error ? (
        <p className="notice notice--danger" role="alert">
          {t("faults.error")}
        </p>
      ) : null}
    </div>
  );
}
