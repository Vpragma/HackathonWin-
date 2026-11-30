import { useState } from "react";
import { AssistantMark } from "../v4/Brand";
import { config } from "../config";
import type { Option } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { formatTime } from "../format/date";
import { SignatureCard } from "../sign/SignatureCard";
import { t } from "../texts";
import { Rate } from "./Feedback";
import { Assumptions, ChecksList, Clarification, ErrorBlock, FactSource, RefusalBlock } from "./Answer";
import { AttachmentChip } from "./Attachment";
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
  /** Позвать сотрудника банка в этот же разговор; нет — звать некого. */
  onCallHuman?: () => void;
}

const SOURCE_ORDER = ["bank", "registry", "policy", "calc", "user"] as const;

/**
 * Одна реплика (docs/11, раздел 4, п. 4): сначала результат — ответ или карточка подписи, — потом ход работы
 * одной строкой («Выполнил 7 из 7: …»), которая раскрывается в шаги. Под ответом — тихие ссылки
 * «Почему так?», «Журнал запроса», «Что видела модель».
 */
export function TurnView({ turn, busy, past = false, onChoose, onAsk, onPrefill, onBankChanged, onRetry, onCallHuman }: TurnViewProps) {
  const [activeFact, setActiveFact] = useState<string | null>(null);
  const [stepsOpen, setStepsOpen] = useState(false);
  const [why, setWhy] = useState<WhyLevel>("short");

  const answer = turn.answer;
  const stops = buildStops(turn.plan, turn.steps);
  const working = turn.phase === "streaming" || turn.phase === "recovering";
  const fact = activeFact ? answer?.facts?.find((f) => f.id === activeFact) : undefined;
  const pending = answer?.pending_action;
  const kind = answer?.kind ?? (turn.phase === "failed" ? "error" : undefined);

  // Почему итог собран по шаблону (число без источника, модель не ответила) — служебное: оно показано в
  // «Почему так?» и в журнале, а под ответом его нет (замечание человека 29.11.2026).

  // под ответом — коротко («банк, расчёт, ваши слова»); подробно — в «Почему так?»
  const sources = SOURCE_ORDER.filter((s) => answer?.facts?.some((f) => (f.source ?? "bank") === s)).map((s) => t(`route.sources_short.${s}`));
  // Факт, на который нажали, подсвечивает свой шаг — тогда шаги раскрыты.
  const showSteps = stepsOpen || Boolean(fact?.source_step_id);
  const showSummary = answer && answer.kind !== "refusal" && answer.kind !== "error";

  return (
    <article className="turn" data-kind={kind} data-phase={turn.phase} data-past={past ? "true" : undefined} aria-busy={working}>
      <header className="turn__ask">
        <p className="visually-hidden">{t("route.you_asked", { time: formatTime(turn.askedAt) })}</p>
        {turn.text ? (
          <blockquote className="turn__text">
            <BankText value={turn.text} />
          </blockquote>
        ) : null}
        {turn.file ? <AttachmentChip file={turn.file} /> : null}
      </header>

      <div className="turn__reply">
        <span className="turn__avatar" aria-hidden="true">
          <AssistantMark size={28} />
          <span className="turn__who">{config.productName}</span>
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
                <SummaryText answer={answer} activeFact={activeFact} onFact={setActiveFact} lead={Boolean(pending)} />
              ) : null}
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

          {(stops.length || working) && turn.phase !== "done" ? (
            <ProcessLine stops={stops} working={working} open={showSteps} onToggle={() => setStepsOpen((v) => !v)} />
          ) : null}
          {showSteps && turn.phase !== "done" ? <Route stops={stops} highlight={fact?.source_step_id ?? null} /> : null}

          {answer ? (
            <>
              {!pending && !answer.view ? <ChecksList checks={(answer.checks ?? []).filter((c) => c.result !== "passed")} /> : null}
              <Assumptions answer={answer} />
              {turn.phase === "done" ? (
                <footer className="turn__foot">
                  {stops.length ? <ProcessLine stops={stops} working={false} open={showSteps} onToggle={() => setStepsOpen((v) => !v)} short /> : null}
                  {sources.length ? (
                    <p className="answer__sources" title={t("route.sources_line", { sources: sources.join(", ") })}>
                      {t("route.sources_line", { sources: sources.join(", ") })}
                    </p>
                  ) : null}
                  <WhyLine answer={answer} level={why} onLevel={setWhy} />
                </footer>
              ) : null}
              {turn.phase === "done" && showSteps ? <Route stops={stops} highlight={fact?.source_step_id ?? null} /> : null}
              {turn.phase === "done" && why === "steps" ? <WhyDetails answer={answer} onNotSo={onPrefill} /> : null}
              {turn.phase === "done" ? <Rate answer={answer} onCallHuman={onCallHuman} /> : null}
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
              <p>
                {turn.failure?.kind === "refused" ? (
                  <BankText value={turn.failure.text ?? ""} />
                ) : turn.failure?.kind === "service" ? (
                  t("chat.errors.timeout")
                ) : (
                  t("chat.errors.send_failed")
                )}
              </p>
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
