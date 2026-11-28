import { useCallback, useState } from "react";
import type { Option } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { formatDate, formatTime } from "../format/date";
import { gateState, signedAt, stopsAfterGate } from "../sign/DocumentPath";
import { SignatureCard } from "../sign/SignatureCard";
import { hasText, t, tAgent } from "../texts";
import { Assumptions, ChecksList, Clarification, ErrorBlock, FactSource, RefusalBlock } from "./Answer";
import { ReadView, SummaryText } from "./ReadView";
import { WhyDetails, WhyLine, type WhyLevel } from "./Why";
import { buildStops, Route, RouteLegend } from "./Route";
import type { ChatTurn } from "./useChat";

interface TurnViewProps {
  turn: ChatTurn;
  busy: boolean;
  /** Прошлая реплика: приглушена, кроме ждущей подписи (6.28). */
  past?: boolean;
  showLegend: boolean;
  onChoose: (o: Option) => void;
  onAsk: (text: string) => void;
  onPrefill: (text: string) => void;
  onBankChanged: () => void;
  onRetry: (turn: ChatTurn) => void;
}

const SOURCE_ORDER = ["bank", "registry", "policy", "calc", "user"] as const;

/**
 * Одна реплика (work/DESIGN.md, 6.2, 6.28–6.29): запрос → итог или ответ-чтение (главное число и таблица) →
 * маршрут. Маршрут с воротами подписи — целиком, одной линией до «Исполнен»; без ворот — свёрнут в строку.
 */
export function TurnView({ turn, busy, past = false, showLegend, onChoose, onAsk, onPrefill, onBankChanged, onRetry }: TurnViewProps) {
  const [activeFact, setActiveFact] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [why, setWhy] = useState<WhyLevel>("short");
  const [doc, setDoc] = useState<Document | null>(null);
  const onDocument = useCallback((d: Document | null) => setDoc(d), []);

  const answer = turn.answer;
  const stops = buildStops(turn.plan, turn.steps);
  const waitingForPlan = turn.phase === "streaming" && stops.length === 0;
  const fact = activeFact ? answer?.facts?.find((f) => f.id === activeFact) : undefined;
  const pending = answer?.pending_action;
  const kind = answer?.kind ?? (turn.phase === "failed" ? "error" : undefined);
  const gate = gateState(doc);
  const waitingHuman = Boolean(pending) && gate === "waiting";

  // Без ворот подписи пройденный маршрут — одна строка «Пройдено шагов: N … Показать» (6.29).
  const collapse = !pending && !expanded && turn.phase === "done" && stops.length > 0 && stops.every((s) => s.state === "done" || s.state === "skipped");
  const shownStops = waitingForPlan ? [{ id: "understanding", title: t("route.understanding"), state: "running" as const }] : collapse ? [] : stops;

  // Подпись под итогом — только когда шаблон не норма (Р-47): число без источника или модель не ответила.
  const reason = answer?.summary_reason;
  const reasonKey = reason ? `route.summary_reasons.${reason}` : "";
  const reasonNote = reason && reason !== "no_model" && hasText(reasonKey) ? t(reasonKey) : null;

  const sources = SOURCE_ORDER.filter((s) => answer?.facts?.some((f) => (f.source ?? "bank") === s)).map((s) => t(`route.sources.${s}`));

  return (
    <article
      className="turn"
      data-kind={kind}
      data-phase={turn.phase}
      data-past={past && !waitingHuman ? "true" : undefined}
      aria-busy={turn.phase === "streaming" || turn.phase === "recovering"}
    >
      <header className="turn__ask">
        <p className="turn__when">{t("route.you_asked", { time: formatTime(turn.askedAt) })}</p>
        <blockquote className="turn__text">
          <BankText value={turn.text} />
        </blockquote>
      </header>

      {answer ? (
        <div className="answer">
          {answer.view ? (
            <ReadView answer={answer} activeFact={activeFact} onFact={setActiveFact} />
          ) : answer.kind !== "refusal" ? (
            <SummaryText answer={answer} activeFact={activeFact} onFact={setActiveFact} />
          ) : null}
          {reasonNote ? <p className="answer__template">{reasonNote}</p> : null}
          {fact ? <FactSource fact={fact} steps={turn.steps} id={`fact-${answer.trace_id}`} /> : null}
        </div>
      ) : null}

      {collapse ? (
        <p className="route-line">
          <span className="route-line__mark" aria-hidden="true" />
          <span className="route-line__text">
            {t("route.collapsed", { count: String(stops.length) })}: {stops.map((s) => s.title).join(", ")}
          </span>
          <button type="button" className="button--link" aria-expanded={false} onClick={() => setExpanded(true)}>
            {t("route.show")}
          </button>
        </p>
      ) : null}

      <Route stops={shownStops} highlight={fact?.source_step_id ?? null}>
        {pending ? (
          <li className="stop stop--gate" data-gate={gate} data-by={gate === "signed" ? "human" : undefined}>
            <span className="stop__gate" aria-hidden="true" />
            <div className="stop__body">
              <div className="stop__title gate__title">
                {gate === "waiting"
                  ? pending.confirmation === "button"
                    ? t("route.gate_button")
                    : t("route.gate")
                  : gate === "signed"
                    ? tAgent("doc_status.SIGNED.path_label")
                    : tAgent(`doc_status.${doc!.status}.path_label`)}
              </div>
              {gate === "signed" && signedAt(doc) ? (
                <time className="stop__time num" dateTime={signedAt(doc)}>
                  {t("sign.path_time", { date: formatDate(signedAt(doc)!), time: formatTime(signedAt(doc)!) })}
                </time>
              ) : null}
              <SignatureCard
                documentId={pending.document_id}
                documentNumber={pending.document_number}
                expectedFingerprint={pending.fingerprint}
                onBankChanged={onBankChanged}
                onAsk={onAsk}
                onPrefill={onPrefill}
                onDocument={onDocument}
                embedded
              />
            </div>
          </li>
        ) : null}

        {pending
          ? stopsAfterGate(doc).map((s) => (
              <li key={s.status} className="stop" data-path={s.state} data-status={s.state === "pending" ? undefined : s.status}>
                <span className="stop__dot" aria-hidden="true" />
                <div className="stop__body">
                  <div className="stop__title">{tAgent(`doc_status.${s.status}.path_label`)}</div>
                  {s.state === "current" ? <div className="stop__state">{t("sign.path.bank_processing")}</div> : null}
                  {s.at ? (
                    <time className="stop__time num" dateTime={s.at}>
                      {t("sign.path_time", { date: formatDate(s.at), time: formatTime(s.at) })}
                    </time>
                  ) : null}
                </div>
              </li>
            ))
          : null}
      </Route>

      {answer ? (
        <>
          <RefusalBlock answer={answer} />
          <ErrorBlock answer={answer} disabled={busy} onChoose={onChoose} />
          <Clarification answer={answer} disabled={busy} onChoose={onChoose} />
          {!pending && !answer.view ? <ChecksList checks={answer.checks ?? []} /> : null}
          {!answer.view ? <Assumptions answer={answer} /> : null}
          {sources.length && turn.phase === "done" ? <p className="answer__sources">{t("route.sources_line", { sources: sources.join(", ") })}</p> : null}
          {turn.phase === "done" ? <WhyLine answer={answer} level={why} onLevel={setWhy} /> : null}
          {turn.phase === "done" && why === "steps" ? <WhyDetails answer={answer} onNotSo={onPrefill} /> : null}
        </>
      ) : null}

      {showLegend ? <RouteLegend /> : null}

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
