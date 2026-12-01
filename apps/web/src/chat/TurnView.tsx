import { useRef, useState } from "react";
import { AssistantMark } from "../v4/Brand";
import { assistantName, useFace } from "../v4/face";
import type { Option } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { formatTime } from "../format/date";
import { SignatureCard } from "../sign/SignatureCard";
import { useNarrow } from "../components/useNarrow";
import { t } from "../texts";
import { Sheet } from "../v4/Sheet";
import { Rate } from "./Feedback";
import { Assumptions, ChecksList, Clarification, ErrorBlock, FactSource, RefusalBlock } from "./Answer";
import { AttachmentChip } from "./Attachment";
import { isRichView, MoneyView } from "./MoneyView";
import { nextReplies } from "./nextReplies";
import { ReadView, SummaryText } from "./ReadView";
import { SeenLink, WhyDetails, WhyLine, type WhyLevel } from "./Why";
import { buildStops, ProcessLine, Route } from "./Route";
import type { ChatTurn } from "./useChat";
import { askedOf } from "./asked";
import { PastPaper } from "./PastPaper";
import { Replies } from "./Replies";
import { useFitLines } from "./useFitLines";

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
  /** Последняя реплика разговора: под ней — что спросить дальше. */
  withReplies?: boolean;
}

export { nextReplies };

/** Короткая фраза без чисел — её можно набрать рукой Писаря: до двух строк на телефоне. */
export function isBrief(text: string): boolean {
  return text.length <= 56 && !text.includes("\n") && !/\d/.test(text);
}

/** Когда помощник ответил: последний его шаг, а без шагов — время просьбы. */
function answeredAt(turn: ChatTurn): string {
  const steps = turn.answer?.steps?.length ? turn.answer.steps : turn.steps;
  return steps.length ? (steps[steps.length - 1].started_at ?? turn.askedAt) : turn.askedAt;
}

const SOURCE_ORDER = ["bank", "registry", "policy", "calc", "user"] as const;

/**
 * Одна реплика. Кто говорит — знак и имя помощника, рядом «Сделал: 4 шага»: ход работы виден сразу и раскрывается в шаги
 * (12.16: признаки работы ИИ были самым мелким серым текстом экрана). Дальше слова помощника, карточка подписи, а под
 * ними — «Почему так?», «Журнал запроса», «Что видела модель» и оценка ответа.
 */
export function TurnView({ turn, busy, past = false, onChoose, onAsk, onPrefill, onBankChanged, onRetry, onCallHuman, withReplies = false }: TurnViewProps) {
  const [activeFact, setActiveFact] = useState<string | null>(null);
  const [stepsOpen, setStepsOpen] = useState(false);
  const [why, setWhy] = useState<WhyLevel>("short");
  const face = useFace();
  const narrow = useNarrow();
  const bubble = useRef<HTMLQuoteElement>(null);
  useFitLines(bubble, turn.text);

  const answer = turn.answer;
  const stops = buildStops(turn.plan, turn.steps);
  const working = turn.phase === "streaming" || turn.phase === "recovering";
  const fact = activeFact ? answer?.facts?.find((f) => f.id === activeFact) : undefined;
  const pending = answer?.pending_action;
  // документов в ответе может быть несколько («50 Савицкому и 100 Стройдреву»): карточка — у каждого, а не у первого
  const cards = answer?.pending_actions?.length ? answer.pending_actions : pending ? [pending] : [];
  const paper = (card: (typeof cards)[number], i: number) => (
    <PastPaper key={card.document_id} past={past} pending={card}>
      <SignatureCard
        documentId={card.document_id}
        documentNumber={card.document_number}
        expectedFingerprint={card.fingerprint}
        onBankChanged={onBankChanged}
        onAsk={onAsk}
        onPrefill={onPrefill}
        inChat
        dense={i > 0}
      />
    </PastPaper>
  );
  const kind = answer?.kind ?? (turn.phase === "failed" ? "error" : undefined);

  // Почему итог собран по шаблону (число без источника, модель не ответила) — служебное: оно показано в
  // «Почему так?» и в журнале, а под ответом его нет (замечание человека 29.11.2026).

  // откуда цифры: банк, расчёт, ваши слова — строкой в «Почему так?»
  const sources = SOURCE_ORDER.filter((s) => answer?.facts?.some((f) => (f.source ?? "bank") === s)).map((s) => t(`route.sources_short.${s}`));
  // Факт, на который нажали, подсвечивает свой шаг — тогда шаги раскрыты.
  const showSteps = stepsOpen || Boolean(fact?.source_step_id);
  const replies = withReplies && !busy ? nextReplies(turn) : [];
  const showSummary = answer && answer.kind !== "refusal" && answer.kind !== "error";
  // вопрос из двух фраз: крупно — только сам вопрос
  const asked = answer && !pending && !answer.view ? askedOf(answer) : null;
  // лист в этой реплике: документ, выписка или пустая графа вопроса; без листа слова стоят на столе во всю ширину
  const sheet = pending ? "document" : answer?.options?.length ? "question" : answer?.view ? "table" : answer?.error ? "error" : undefined;
  // рука Писаря (курсив) — одна короткая фраза на экране: последняя реплика, без чисел; остальное — прямым шрифтом
  // несколько документов — это уже список, а не одна фраза: крупной рукой только короткое
  const hand = Boolean(showSummary && !past && ((pending && cards.length < 2) || isBrief(asked?.question ?? answer.summary)));

  return (
    <article className="turn p7-turn" data-sheet={sheet} id={`turn-${turn.key}`} data-kind={kind} data-phase={turn.phase} data-past={past ? "true" : undefined} aria-busy={working}>
      <header className="turn__ask">
        <p className="visually-hidden">{t("route.you_asked", { time: formatTime(turn.askedAt) })}</p>
        <p className="turn__by" aria-hidden="true">
          <span>{t("v7.feed.you")}</span>
          <time className="num">{formatTime(turn.askedAt)}</time>
        </p>
        {turn.text ? (
          <blockquote className="turn__text" ref={bubble}>
            <BankText value={turn.label ?? turn.text} />
          </blockquote>
        ) : null}
        {turn.file ? <AttachmentChip file={turn.file} /> : null}
      </header>

      <div className="turn__reply">
        <div className="turn__who">
          <AssistantMark size={18} />
          <span className="turn__name">{assistantName(face.id)}</span>
          <time className="turn__time num" aria-hidden="true">
            {formatTime(answeredAt(turn))}
          </time>
          {stops.length || working ? (
            <ProcessLine stops={stops} working={working} open={narrow ? stepsOpen : showSteps} onToggle={() => setStepsOpen((v) => !v)} short={turn.phase === "done"} halted={answer?.fraud?.level === 2} />
          ) : null}
        </div>
        <div className="turn__body">
          {showSteps && !narrow ? <Route stops={stops} highlight={fact?.source_step_id ?? null} /> : null}
          {stepsOpen && narrow ? (
            <Sheet title={t("v6.steps_title")} onClose={() => setStepsOpen(false)}>
              <Route stops={stops} highlight={null} />
            </Sheet>
          ) : null}

          {answer ? (
            <div className="answer" data-hand={hand ? "true" : undefined}>
              {isRichView(answer.view) ? (
                <>
                  <SummaryText answer={answer} activeFact={activeFact} onFact={setActiveFact} lead={narrow && Boolean(pending)} rest={answer.view.more_text ?? undefined} />
                  <MoneyView answer={answer} activeFact={activeFact} onFact={setActiveFact} onAsk={onAsk} disabled={busy} />
                </>
              ) : answer.view ? (
                <>
                  <SummaryText answer={answer} activeFact={activeFact} onFact={setActiveFact} phrase />
                  <ReadView answer={answer} activeFact={activeFact} onFact={setActiveFact} />
                </>
              ) : showSummary && asked ? (
                <div className="answer__summary">
                  <p>
                    <BankText value={asked.question} />
                  </p>
                  {asked.before ? (
                    <p className="answer__before">
                      <BankText value={asked.before} />
                    </p>
                  ) : null}
                </div>
              ) : showSummary ? (
                <SummaryText
                  answer={answer}
                  activeFact={activeFact}
                  onFact={setActiveFact}
                  lead={Boolean(pending)}
                  instead={answer.fraud?.level === 2 && pending ? t("v6.fraud_lead", { doc_number: pending.document_number }) : undefined}
                />
              ) : null}
              {fact && !narrow ? <FactSource fact={fact} facts={answer.facts ?? []} steps={turn.steps} id={`fact-${answer.trace_id}`} /> : null}
              {fact && narrow ? (
                <Sheet title={fact.label} onClose={() => setActiveFact(null)}>
                  <FactSource fact={fact} facts={answer.facts ?? []} steps={turn.steps} id={`fact-${answer.trace_id}`} />
                </Sheet>
              ) : null}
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

          {cards.length > 1 ? <div className="papers">{cards.map(paper)}</div> : cards.map(paper)}

          {answer ? (
            <>
              {/* разбор ошибки уже назвал непройденную проверку: второй раз — только в «Почему так?» */}
              {!pending && !answer.view && !answer.error ? <ChecksList checks={(answer.checks ?? []).filter((c) => c.result !== "passed")} /> : null}
              <Assumptions answer={answer} />
              {turn.phase === "done" ? (
                <footer className="turn__foot">
                  <WhyLine answer={answer} level={why} onLevel={setWhy} />
                  <Rate answer={answer} onCallHuman={onCallHuman} />
                </footer>
              ) : null}
              {turn.phase === "done" && why === "steps" && narrow ? (
                <Sheet title={t("why.title")} onClose={() => setWhy("short")}>
                  <WhyDetails
                    answer={answer}
                    onNotSo={(text) => {
                      setWhy("short"); // лист закрыт — начатую фразу в поле видно
                      onPrefill(text);
                    }}
                  />
                  {sources.length ? <p className="answer__sources">{t("route.sources_line", { sources: sources.join(", ") })}</p> : null}
                  {answer.fraud?.note ? <p className="answer__sources">{answer.fraud.note}</p> : null}
                  <SeenLink answer={answer} onGo={() => setWhy("short")} />
                </Sheet>
              ) : null}
              {turn.phase === "done" && why === "steps" && !narrow ? (
                <>
                  <WhyDetails answer={answer} onNotSo={onPrefill} />
                  {sources.length ? <p className="answer__sources">{t("route.sources_line", { sources: sources.join(", ") })}</p> : null}
                </>
              ) : null}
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
                {turn.failure?.text && turn.failure.kind !== "service" ? (
                  <BankText value={turn.failure.text ?? ""} />
                ) : turn.failure?.kind === "service" ? (
                  t("chat.errors.timeout")
                ) : (
                  t("chat.errors.send_failed")
                )}
              </p>
              {turn.failure?.kind === "long" ? (
                <button type="button" className="button button--secondary" onClick={() => onPrefill(turn.text)}>
                  {t("chat.errors.back_to_field")}
                </button>
              ) : null}
              {turn.failure?.kind === "send" ? (
                <button type="button" className="button button--secondary" disabled={busy} onClick={() => onRetry(turn)}>
                  {t("actions.retry")}
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>

      {replies.length ? (
        <Replies items={replies} onAsk={onAsk} />
      ) : null}
    </article>
  );
}
