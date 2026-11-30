import type { ReactNode } from "react";
import type { PlanStep, StepRecord } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { formatTime } from "../format/date";
import { t } from "../texts";

/** Состояние шага: из плана и записей шагов. */
export type StopState = "pending" | "running" | "done" | "clarification" | "failed" | "skipped";

export interface Stop {
  id: string;
  title: string;
  state: StopState;
  brief?: string;
  time?: string;
  stepId?: string;
}

const FROM_STEP: Record<NonNullable<StepRecord["status"]>, StopState> = {
  running: "running",
  ok: "done",
  error: "failed",
  clarification: "clarification",
  skipped: "skipped",
};

const FROM_PLAN: Record<NonNullable<PlanStep["status"]>, StopState> = {
  pending: "pending",
  running: "running",
  done: "done",
  failed: "failed",
  skipped: "skipped",
};

/** Шаги: по плану, с результатом шага; шаги без плана — отдельными строками. Без события шагов не выдумываем. */
export function buildStops(plan: PlanStep[], steps: StepRecord[]): Stop[] {
  const used = new Set<string>();
  const stops: Stop[] = plan.map((p) => {
    const s = [...steps].reverse().find((x) => x.plan_step_id === p.id);
    if (s) used.add(s.id);
    return {
      id: p.id,
      title: p.title,
      state: s ? FROM_STEP[s.status ?? "ok"] : FROM_PLAN[p.status ?? "pending"],
      brief: s && s.status !== "running" ? s.brief : undefined,
      time: s?.started_at,
      stepId: s?.id,
    };
  });
  for (const s of steps) {
    if (used.has(s.id)) continue;
    stops.push({ id: s.id, title: s.title || s.operation, state: FROM_STEP[s.status ?? "ok"], brief: s.status !== "running" ? s.brief : undefined, time: s.started_at, stepId: s.id });
  }
  return stops;
}

function stateLine(stop: Stop): string | null {
  if (stop.state === "running") return t("route.running");
  if (stop.state === "clarification") return t("route.waiting_choice");
  if (stop.state === "skipped") return t("route.skipped");
  return null;
}

/** Первая буква — строчная, если слово не аббревиатура: «Остаток и комиссия» → «остаток и комиссия», «ФСЗН» — как есть. */
function lowerFirst(text: string): string {
  const first = text.split(/\s/, 1)[0] ?? "";
  if (first.length > 1 && first === first.toUpperCase()) return text;
  return text.charAt(0).toLowerCase() + text.slice(1);
}

/**
 * Ход работы одной строкой (docs/11, раздел 4, п. 4): «Выполнил 7 из 7: контрагент, реквизиты, остаток…».
 * Пока помощник работает — «Работаю: Остаток и комиссия». По нажатию раскрывается в шаги.
 */
/** «4 шага», «1 шаг», «5 шагов». */
export function stepsCount(n: number): string {
  const tail = n % 100 >= 11 && n % 100 <= 14 ? "many" : n % 10 === 1 ? "one" : n % 10 >= 2 && n % 10 <= 4 ? "few" : "many";
  return t(`route.steps_${tail}`, { count: String(n) });
}

export function ProcessLine({
  stops,
  working,
  open,
  onToggle,
  short = false,
  halted = false,
}: {
  stops: Stop[];
  working: boolean;
  open: boolean;
  onToggle: () => void;
  /** Под готовым ответом — коротко: «Сделал: 4 шага»; перечень — по нажатию и в «Почему так?». */
  short?: boolean;
  /** Антимошенник остановил готовый черновик: тон предупреждения, а не галочка «Сделал». */
  halted?: boolean;
}) {
  const total = stops.length;
  const failed = stops.some((s) => s.state === "failed");
  const current = stops.find((s) => s.state === "running");
  const state = working ? "running" : failed || halted ? "failed" : "done";
  // Одной строкой — только то, что сделано: «Сделал: контрагент, реквизиты». Счёт «2 из 4» читался как
  // «половину не сделал», хотя непройденные пункты — это план модели, а не несделанная работа.
  const titles = (wanted: Stop["state"][]) => [...new Set(stops.filter((s) => wanted.includes(s.state)).map((s) => lowerFirst(s.title)))];
  // шаг, который закончился вопросом к человеку, ещё не сделан: «черновик» в «Сделал» появится только с черновиком
  const doneTitles = titles(["done"]);
  const failedTitles = titles(["failed"]);
  const parts = [
    doneTitles.length ? t("route.process_done", { list: doneTitles.join(", ") }) : "",
    failedTitles.length ? t("route.process_failed", { list: failedTitles.join(", ") }) : "",
  ].filter(Boolean);
  const text = working
    ? t("route.process_running", { step: current?.title ?? t("route.understanding") })
    : short && halted
      ? t("v6.halted")
      : short && failedTitles.length
      ? t("v6.stopped", { list: failedTitles.join(", ") })
      : short && doneTitles.length
        ? t("route.process_done", { list: stepsCount(stops.filter((x) => x.state === "done").length) })
        : parts.join("; ") || t("route.process_none");
  return (
    <button type="button" className="proc" data-state={state} aria-expanded={open} disabled={total === 0} onClick={onToggle} title={open ? t("route.process_hide") : t("route.process_show")}>
      <span className="proc__mark" aria-hidden="true">
        {working ? <span className="spinner" /> : <Icon name={failed || halted ? "alert" : "check"} size={14} />}
      </span>
      <span className="proc__text" role={working ? "status" : undefined}>
        <BankText value={text} />
      </span>
      {total > 0 ? <Icon name="chevron-down" size={16} className="proc__chev" /> : null}
    </button>
  );
}

/** Один шаг помощника: название, краткий результат, время. */
export function StopItem({ stop, highlight }: { stop: Stop; highlight?: boolean }) {
  return (
    <li className="stop" data-stop={stop.state} data-by="agent" data-highlight={highlight ? "true" : undefined}>
      <span className="stop__dot" aria-hidden="true" />
      <div className="stop__body">
        <div className="stop__title">
          <BankText value={stop.title} />
          <span className="visually-hidden">: {t(`chat.step_status.${stop.state === "clarification" ? "pending" : stop.state}`)}</span>
          {stop.time && stop.state !== "pending" ? (
            <time className="stop__time num" dateTime={stop.time}>
              {formatTime(stop.time)}
            </time>
          ) : null}
        </div>
        <div className="stop__data">
          {stateLine(stop) ? <div className="stop__state">{stateLine(stop)}</div> : null}
          {stop.brief ? <BankText className="stop__brief" value={stop.brief} /> : null}
        </div>
      </div>
    </li>
  );
}

/** Шаги помощника списком: пунктирная линия — «подготовил помощник, деньги не двигались». */
export function Route({ stops, highlight, children }: { stops: Stop[]; highlight?: string | null; children?: ReactNode }) {
  if (!stops.length && !children) return null;
  return (
    <ol className="route" aria-label={t("chat.sections.plan")}>
      {stops.map((stop) => (
        <StopItem key={stop.id} stop={stop} highlight={Boolean(highlight && stop.stepId === highlight)} />
      ))}
      {children}
    </ol>
  );
}
