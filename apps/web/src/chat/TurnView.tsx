import { useState } from "react";
import type { Option } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { formatTime } from "../format/date";
import { SignatureCard } from "../sign/SignatureCard";
import { hasText, t } from "../texts";
import { Assumptions, ChecksList, Clarification, ErrorBlock, FactSource, RefusalBlock } from "./Answer";
import { isRichView, MoneyView } from "./MoneyView";
import { ReadView, SummaryText } from "./ReadView";
import { WhyDetails, WhyLine, type WhyLevel } from "./Why";
import { buildStops, ProcessLine, Route } from "./Route";
import type { ChatTurn } from "./useChat";

interface TurnViewProps {
  turn: ChatTurn;
  busy: boolean;
  /** Прошлая реплика (не последняя в разговоре). */
  past?: boolean;
  onChoose: (o: Option) => void;
  onAsk: (text: string) => void;
  onPrefill: (text: string) => void;
  onBankChanged: () => void;
  onRetry: (turn: ChatTurn) => void;
}

const SOURCE_ORDER = ["bank", "registry", "policy", "calc", "user"] as const;

/**
 * Одна реплика (docs/11, раздел 4, п. 4): сначала результат — ответ или карточка подписи, — потом ход работы
 * одной строкой («Выполнил 7 из 7: …»), которая раскрывается в шаги. Под ответом — тихие ссылки
 * «Почему так?», «Журнал запроса», «Что видела модель».
 */
export function TurnView({ turn, busy, past = false, onChoose, onAsk, onPrefill, onBankChanged, onRetry }: TurnViewProps) {
  const [activeFact, setActiveFact] = useState<string | null>(null);
  const [stepsOpen, setStepsOpen] = useState(false);
  const [why, setWhy] = useState<WhyLevel>("short");

  const answer = turn.answer;
  const stops = buildStops(turn.plan, turn.steps);
  const working = turn.phase === "streaming" || turn.phase === "recovering";
  const fact = activeFact ? answer?.facts?.find((f) => f.id === activeFact) : undefined;
  const pending = answer?.pending_action;
  const kind = answer?.kind ?? (turn.phase === "failed" ? "error" : undefined);

  // Подпись под итогом — только когда шаблон не норма (Р-47): число без источника или модель не ответила.
  const reason = answer?.summary_reason;
  const reasonKey = reason ? `route.summary_reasons.${reason}` : "";
  const reasonNote = reason && reason !== "no_model" && hasText(reasonKey) ? t(reasonKey) : null;

  const sources = SOURCE_ORDER.filter((s) => answer?.facts?.some((f) => (f.source ?? "bank") === s)).map((s) => t(`route.sources.${s}`));
  // Факт, на который нажали, подсвечивает свой шаг — тогда шаги раскрыты.
  const showSteps = stepsOpen || Boolean(fact?.source_step_id);
  const showSummary = answer && answer.kind !== "refusal" && answer.kind !== "error";

  return (
    <article className="turn" data-kind={kind} data-phase={turn.phase} data-past={past ? "true" : undefined} aria-busy={working}>
      <header className="turn__ask">
        <p className="visually-hidden">{t("route.you_asked", { time: formatTime(turn.askedAt) })}</p>
        <blockquote className="turn__text">
          <BankText value={turn.text} />
        </blockquote>
      </header>

      <div className="turn__reply">
        <span className="turn__avatar" aria-hidden="true">
          <Icon name="assistant" size={18} />
        </span>
        <div className="turn__body">
          {answer ? (
            <div className="answer">
              {isRichView(answer.view) ? (
                <>
                  <SummaryText answer={answer} activeFact={activeFact} onFact={setActiveFact} />
                  <MoneyView answer={answer} activeFact={activeFact} onFact={setActiveFact} onAsk={onAsk} disabled={busy || past} />
                </>
              ) : answer.view ? (
                <ReadView answer={answer} activeFact={activeFact} onFact={setActiveFact} />
              ) : showSummary ? (
                <SummaryText answer={answer} activeFact={activeFact} onFact={setActiveFact} />
              ) : null}
              {reasonNote ? <p className="answer__template">{reasonNote}</p> : null}
              {fact ? <FactSource fact={fact} facts={answer.facts ?? []} steps={turn.steps} id={`fact-${answer.trace_id}`} /> : null}
              <RefusalBlock answer={answer} />
              <ErrorBlock answer={answer} disabled={busy} onChoose={onChoose} />
              <Clarification answer={answer} disabled={busy || past} onChoose={onChoose} />
            </div>
          ) : working ? (
            <div className="answer answer--working" aria-hidden="true">
              <span className="skeleton skeleton--line" />
              <span className="skeleton skeleton--line skeleton--short" />
            </div>
          ) : null}

          {pending ? (
            <SignatureCard
              documentId={pending.document_id}
              documentNumber={pending.document_number}
              expectedFingerprint={pending.fingerprint}
              onBankChanged={onBankChanged}
              onAsk={onAsk}
              onPrefill={onPrefill}
              inChat
            />
          ) : null}

          {stops.length || working ? <ProcessLine stops={stops} working={working} open={showSteps} onToggle={() => setStepsOpen((v) => !v)} /> : null}
          {showSteps ? <Route stops={stops} highlight={fact?.source_step_id ?? null} /> : null}

          {answer ? (
            <>
              {!pending && !answer.view ? <ChecksList checks={(answer.checks ?? []).filter((c) => c.result !== "passed")} /> : null}
              <Assumptions answer={answer} />
              {turn.phase === "done" ? (
                <footer className="turn__foot">
                  {sources.length ? <p className="answer__sources">{t("route.sources_line", { sources: sources.join(", ") })}</p> : null}
                  <WhyLine answer={answer} level={why} onLevel={setWhy} />
                </footer>
              ) : null}
              {turn.phase === "done" && why === "steps" ? <WhyDetails answer={answer} onNotSo={onPrefill} /> : null}
            </>
          ) : null}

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
        </div>
      </div>
    </article>
  );
}
