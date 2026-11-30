import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError } from "../api/errors";
import { Icon, type IconName } from "../components/Icon";
import { formatDate, formatTime } from "../format/date";
import type { AdminApi } from "./api";
import type { Header } from "./types";
import { at, atOr } from "./text";

/** Общее для всех разделов пульта: запросы, шапка и что делать, когда пропуск истёк. */
export interface Desk {
  api: AdminApi;
  header: Header;
  reload: () => void;
  setHeader: (h: Header) => void;
  expire: () => void;
  open: (section: string, query?: string) => void;
}

const DeskContext = createContext<Desk | null>(null);
export const DeskProvider = DeskContext.Provider;

export function useDesk(): Desk {
  const desk = useContext(DeskContext);
  if (!desk) throw new Error("useDesk вне пульта");
  return desk;
}

export function can(desk: Desk, right: string): boolean {
  return desk.header.me.rights.includes(right);
}

export function errorText(err: unknown): string {
  if (err instanceof ApiError && err.status === 0) return at("common.offline");
  return err instanceof Error && err.message ? err.message : at("common.offline");
}

export interface Loaded<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
  set: (value: T) => void;
}

/** Данные раздела: загрузка, ошибка словами, обновление по кругу, пока раздел открыт. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[], everyMs = 0): Loaded<T> {
  const desk = useDesk();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const loader = useRef(load);
  loader.current = load;
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((n) => n + 1), []);
  useEffect(() => {
    let alive = true;
    setLoading(true);
    loader
      .current()
      .then((value) => {
        if (!alive) return;
        setData(value);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        if (err instanceof ApiError && err.status === 401) desk.expire();
        else setError(errorText(err));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tick, ...deps]);
  useEffect(() => {
    if (!everyMs) return undefined;
    const timer = window.setInterval(reload, everyMs);
    return () => window.clearInterval(timer);
  }, [everyMs, reload]);
  return { data, error, loading, reload, set: setData };
}

/** Действие сотрудника: занято, ошибка словами, обновление шапки после. */
export function useAction() {
  const desk = useDesk();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const run = useCallback(
    async (action: () => Promise<unknown>, done?: string | ((result: unknown) => string | null)) => {
      setBusy(true);
      setError(null);
      setNote(null);
      try {
        const result = await action();
        setNote(typeof done === "function" ? done(result) : (done ?? null));
        desk.reload();
        return true;
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) desk.expire();
        else setError(errorText(err));
        return false;
      } finally {
        setBusy(false);
      }
    },
    [desk],
  );
  return { busy, error, note, run };
}

/** Изменить настройку: действует сразу или ждёт второго — так и говорим. */
export function useChange() {
  const desk = useDesk();
  const action = useAction();
  const change = useCallback(
    (key: string, value: unknown) =>
      action.run(
        () => desk.api.change(key, value),
        (result) => {
          const applied = (result as { applied?: boolean }).applied;
          return applied ? at("common.saved") : at("common.asked");
        },
      ),
    [action, desk.api],
  );
  return { ...action, change };
}

export function Notes({ error, note }: { error: string | null; note: string | null }) {
  if (!error && !note) return null;
  return (
    <p className="adm-note" role="status" data-tone={error ? "error" : "ok"}>
      <Icon name={error ? "alert" : "check"} size={18} />
      <span>{error ?? note}</span>
    </p>
  );
}

export function Panel({ title, lead, actions, children, tone }: { title?: string; lead?: string; actions?: ReactNode; children: ReactNode; tone?: string }) {
  return (
    <section className="adm-panel" data-tone={tone}>
      {title || actions ? (
        <header className="adm-panel__head">
          {title ? <h2 className="adm-panel__title">{title}</h2> : <span />}
          {actions ? <div className="adm-panel__actions">{actions}</div> : null}
        </header>
      ) : null}
      {lead ? <p className="adm-panel__lead">{lead}</p> : null}
      {children}
    </section>
  );
}

export function Loading({ state }: { state: Pick<Loaded<unknown>, "data" | "error" | "reload"> }) {
  if (state.error) {
    return (
      <div className="adm-empty" role="alert">
        <p>{at("common.load_failed", { what: state.error })}</p>
        <button type="button" className="adm-btn" onClick={state.reload}>
          {at("common.retry")}
        </button>
      </div>
    );
  }
  return state.data === null ? <div className="adm-skeleton" aria-hidden="true" /> : null;
}

export function Empty({ text }: { text?: string }) {
  return <p className="adm-empty">{text ?? at("common.empty")}</p>;
}

export function Pill({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "ok" | "warn" | "danger" | "accent" }) {
  return (
    <span className="adm-pill" data-tone={tone}>
      {children}
    </span>
  );
}

export function Button({
  children,
  onClick,
  kind = "plain",
  disabled,
  icon,
  type = "button",
  label,
}: {
  children: ReactNode;
  onClick?: () => void;
  kind?: "plain" | "main" | "danger" | "quiet";
  disabled?: boolean;
  icon?: IconName;
  type?: "button" | "submit";
  label?: string;
}) {
  return (
    <button type={type} className="adm-btn" data-kind={kind} disabled={disabled} onClick={onClick} aria-label={label}>
      {icon ? <Icon name={icon} size={18} /> : null}
      <span>{children}</span>
    </button>
  );
}

export function Toggle({ on, onChange, label, disabled }: { on: boolean; onChange: (next: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} className="adm-switch" disabled={disabled} onClick={() => onChange(!on)}>
      <span className="adm-switch__dot" aria-hidden="true" />
    </button>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="adm-field">
      <span className="adm-field__label">{label}</span>
      {children}
      {hint ? <span className="adm-field__hint">{hint}</span> : null}
    </label>
  );
}

/** Число раздела: подпись и значение; значение — крупно. */
export function Stat({ label, value, note, tone, onClick }: { label: string; value: ReactNode; note?: string; tone?: string; onClick?: () => void }) {
  const body = (
    <>
      <span className="adm-stat__label">{label}</span>
      <span className="adm-stat__value num">{value}</span>
      {note ? <span className="adm-stat__note">{note}</span> : null}
    </>
  );
  return onClick ? (
    <button type="button" className="adm-stat" data-tone={tone} onClick={onClick}>
      {body}
    </button>
  ) : (
    <div className="adm-stat" data-tone={tone}>
      {body}
    </div>
  );
}

const NBSP = " ";

export function num(value: number | string | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const [whole = "0", frac] = String(value).split(".");
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g, NBSP) + (frac ? `,${frac}` : "");
}

export function percent(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${String(value).replace(".", ",")}${NBSP}%`;
}

export function usd(value: string | null | undefined, digits = 2): string {
  if (value === null || value === undefined) return "—";
  return `${Number(value).toFixed(digits).replace(".", ",")}${NBSP}USD`;
}

export function seconds(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  return ms < 1000 ? at("common.ms", { n: ms }) : at("common.seconds", { n: (ms / 1000).toFixed(1).replace(".", ",") });
}

export function when(iso: string | null | undefined): string {
  if (!iso) return "—";
  // день — по часам сотрудника: после полуночи по Минску по UTC ещё вчера
  const today = new Date().toLocaleDateString("sv-SE");
  return iso.slice(0, 10) === today ? formatTime(iso) : `${formatDate(iso)}, ${formatTime(iso)}`;
}

/** Текст с метками обезличивания: метка видна как метка, а не как слово. */
export function Masked({ text }: { text: string }) {
  const parts = text.split(/(\[[A-ZА-ЯЁ]+(?:_\d+)?\])/g);
  return (
    <>
      {parts.map((p, i) =>
        /^\[[A-ZА-ЯЁ]+(_\d+)?\]$/.test(p) ? (
          <span key={i} className="adm-mask">
            {p.slice(1, -1).replace("_", NBSP).toLowerCase()}
          </span>
        ) : (
          p
        ),
      )}
    </>
  );
}

/** Файл из пульта — сохранить на компьютер. */
export function saveFile(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/** Откуда пришла реплика; обычный случай — интернет-банк — не подписываем. */
export function channelName(channel: string): string | null {
  return channel === "web" ? null : atOr(`journal.channels.${channel}`, channel);
}

export function clientName(row: { name: string; user: string }): string {
  return row.name || at("common.unknown_client", { user: row.user.replace("user_", "") });
}
