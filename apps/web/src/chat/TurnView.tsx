import { useState } from "react";
import type { Option } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { formatTime } from "../format/date";
import { SignatureCard } from "../sign/SignatureCard";
import { t } from "../texts";
import { Assumptions, ChecksList, Clarification, ErrorBlock, FactSource, RefusalBlock, Summary } from "./Answer";
import { buildStops, Route, RouteLegend } from "./Route";
import type { ChatTurn } from "./useChat";

interface TurnViewProps {
  turn: ChatTurn;
  busy: boolean;
  showLegend: boolean;
  onChoose: (o: Option) => void;
  onAsk: (text: string) => void;
  onPrefill: (text: string) => void;
  onBankChanged: () => void;
  onRetry: (turn: ChatTurn) => void;
}

/**
 * Одна реплика: запрос цитатой → итог (цифры — ссылки на факты) → маршрут остановок → ворота подписи
 * с карточкой, если помощник подготовил черновик (work/DESIGN.md, 6.2).
 */
export function TurnView({ turn, busy, showLegend, onChoose, onAsk, onPrefill, onBankChanged, onRetry }: TurnViewProps) {
  const [activeFact, setActiveFact] = useState<string | null>(null);
  const answer = turn.answer;
  const stops = buildStops(turn.plan, turn.steps);
  const waitingForPlan = turn.phase === "streaming" && stops.length === 0;
  const fact = activeFact ? answer?.facts?.find((f) => f.id === activeFact) : undefined;
  const pending = answer?.pending_action;
  const kind = answer?.kind ?? (turn.phase === "failed" ? "error" : undefined);

  return (
    <article className="turn" data-kind={kind} data-phase={turn.phase} aria-busy={turn.phase === "streaming" || turn.phase === "recovering"}>
      <header className="turn__ask">
        <p className="turn__when">{t("route.you_asked", { time: formatTime(turn.askedAt) })}</p>
        <blockquote className="turn__text">
          <BankText value={turn.text} />
        </blockquote>
      </header>

      {answer ? (
        <div className="answer">
          {answer.kind !== "refusal" ? <Summary answer={answer} activeFact={activeFact} onFact={setActiveFact} /> : null}
          {answer.summary_source === "template" && answer.kind !== "refusal" ? <p className="answer__template">{t("route.summary_template")}</p> : null}
          {fact ? <FactSource fact={fact} steps={turn.steps} id={`fact-${answer.trace_id}`} /> : null}
        </div>
      ) : null}

      {waitingForPlan ? (
        <ol className="route" aria-label={t("chat.sections.plan")}>
          <li className="stop" data-stop="running">
            <span className="stop__dot" aria-hidden="true" />
            <div className="stop__body">
              <div className="stop__title">{t("route.understanding")}</div>
              <div className="stop__state">{t("route.running")}</div>
            </div>
          </li>
        </ol>
      ) : (
        <Route stops={stops} highlight={fact?.source_step_id ?? null} />
      )}

      {answer ? (
        <>
          <RefusalBlock answer={answer} />
          <ErrorBlock answer={answer} disabled={busy} onChoose={onChoose} />
          <Clarification answer={answer} disabled={busy} onChoose={onChoose} />
          {!pending ? <ChecksList checks={answer.checks ?? []} /> : null}
          <Assumptions answer={answer} />
        </>
      ) : null}

      {pending ? (
        <div className="gate" data-confirmation={pending.confirmation ?? "code"}>
          <p className="gate__title">{pending.confirmation === "button" ? t("route.gate_button") : t("route.gate")}</p>
          <SignatureCard
            documentId={pending.document_id}
            documentNumber={pending.document_number}
            expectedFingerprint={pending.fingerprint}
            onBankChanged={onBankChanged}
            onAsk={onAsk}
            onPrefill={onPrefill}
          />
        </div>
      ) : null}

      {showLegend && stops.length > 0 ? <RouteLegend /> : null}

      {turn.phase === "recovering" ? (
        <p className="notice notice--warn" role="status">
          {turn.recoverTries > 0 ? t("route.still_working") : t("route.stream_broken")}
        </p>
      ) : null}
      {turn.phase === "lost" ? (
        <p className="notice notice--warn" role="alert">
          {t("route.lost")}
        </p>
      ) : null}
      {turn.phase === "failed" ? (
        <div className="notice notice--danger" role="alert">
          <p>{turn.failure?.kind === "service" ? t("chat.errors.timeout") : t("chat.errors.send_failed")}</p>
          {turn.failure?.kind === "send" ? (
            <button type="button" className="button button--secondary" disabled={busy} onClick={() => onRetry(turn)}>
              {t("actions.retry")}
            </button>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}
