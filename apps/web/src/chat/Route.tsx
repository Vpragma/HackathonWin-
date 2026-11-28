import type { ReactNode } from "react";
import type { PlanStep, StepRecord } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { formatTime } from "../format/date";
import { t } from "../texts";

/** Состояние остановки (work/DESIGN.md, 6.1): из плана и записей шагов. */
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

/** Остановки: по плану, с результатом шага; шаги без плана — отдельными остановками. Без события остановок не выдумываем. */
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

/** Одна остановка помощника: название слева, данные справа (work/DESIGN.md, 6.1–6.2). */
export function StopItem({ stop, highlight }: { stop: Stop; highlight?: boolean }) {
  return (
    <li className="stop" data-stop={stop.state} data-by="agent" data-highlight={highlight ? "true" : undefined}>
      <span className="stop__dot" aria-hidden="true" />
      <div className="stop__body">
        <div className="stop__title">
          <BankText value={stop.title} />
          <span className="visually-hidden">: {t(`chat.step_status.${stop.state === "clarification" ? "pending" : stop.state}`)}</span>
        </div>
        <div className="stop__data">
          {stateLine(stop) ? <div className="stop__state">{stateLine(stop)}</div> : null}
          {stop.brief ? <BankText className="stop__brief" value={stop.brief} /> : null}
          {stop.time && stop.state !== "pending" ? (
            <time className="stop__time num" dateTime={stop.time}>
              {formatTime(stop.time)}
            </time>
          ) : null}
        </div>
      </div>
    </li>
  );
}

/** Маршрут запроса: остановки помощника пунктиром; дальше по той же линии — ворота и путь документа. */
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

/** Подсказка о линиях — один раз под первым маршрутом. */
export function RouteLegend() {
  return (
    <p className="route-legend">
      <span className="route-legend__prepared">{t("route.legend_prepared")}</span>
      <span className="route-legend__done">{t("route.legend_done")}</span>
    </p>
  );
}
