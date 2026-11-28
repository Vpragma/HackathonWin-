import { useCallback, useState } from "react";
import type { Option } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { useNarrow } from "../components/useNarrow";
import { formatDate, formatTime } from "../format/date";
import { gateState, signedAt, stopsAfterGate } from "../sign/DocumentPath";
import { SignatureCard } from "../sign/SignatureCard";
import { t, tAgent } from "../texts";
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
 * Одна реплика: запрос цитатой → итог (цифры — ссылки на факты) → маршрут одной линией: остановки помощника
 * пунктиром → ворота подписи с карточкой → «Принят банком» → «Исполнен» (work/DESIGN.md, 6.1–6.5).
 */
export function TurnView({ turn, busy, showLegend, onChoose, onAsk, onPrefill, onBankChanged, onRetry }: TurnViewProps) {
  const [activeFact, setActiveFact] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [doc, setDoc] = useState<Document | null>(null);
  const narrow = useNarrow();
  const onDocument = useCallback((d: Document | null) => setDoc(d), []);

  const answer = turn.answer;
  const stops = buildStops(turn.plan, turn.steps);
  const waitingForPlan = turn.phase === "streaming" && stops.length === 0;
  const fact = activeFact ? answer?.facts?.find((f) => f.id === activeFact) : undefined;
  const pending = answer?.pending_action;
  const kind = answer?.kind ?? (turn.phase === "failed" ? "error" : undefined);
  const gate = gateState(doc);
  // На 390 после ответа пройденные остановки помощника сворачиваются в одну; ворота и дальше — никогда.
  const collapse = narrow && !expanded && turn.phase === "done" && stops.length > 1 && stops.every((s) => s.state === "done");
  const shownStops = waitingForPlan
    ? [{ id: "understanding", title: t("route.understanding"), state: "running" as const }]
    : collapse
      ? []
      : stops;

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

      <Route stops={shownStops} highlight={fact?.source_step_id ?? null}>
        {collapse ? (
          <li className="stop" data-stop="done" data-by="agent">
            <span className="stop__dot" aria-hidden="true" />
            <div className="stop__body">
              <button type="button" className="stop__collapsed" aria-expanded={false} onClick={() => setExpanded(true)}>
                <span className="stop__title">{t("route.collapsed", { count: String(stops.length) })}</span>
                <span className="stop__brief">{stops.map((s) => s.title).join(", ")}</span>
                <span className="visually-hidden">{t("route.collapsed_hint")}</span>
              </button>
            </div>
          </li>
        ) : null}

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
          {!pending ? <ChecksList checks={answer.checks ?? []} /> : null}
          <Assumptions answer={answer} />
        </>
      ) : null}

      {showLegend && (stops.length > 0 || pending) ? <RouteLegend /> : null}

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
