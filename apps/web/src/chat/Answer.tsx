import type { AgentResponse, Check, Fact, Option, StepRecord } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { t, tAgent } from "../texts";

/** Итог ответа: текст кусками, каждая цифра — ссылка на факт (summary_parts, Р-18). */
export function Summary({ answer, activeFact, onFact }: { answer: AgentResponse; activeFact: string | null; onFact: (id: string | null) => void }) {
  const facts = new Map((answer.facts ?? []).map((f) => [f.id, f]));
  const parts = answer.summary_parts?.length ? answer.summary_parts : [{ text: answer.summary }];
  return (
    <p className="answer__summary">
      {parts.map((p, i) => {
        const fact = p.fact_id ? facts.get(p.fact_id) : undefined;
        if (!fact) return <span key={i}>{p.text}</span>;
        const label = p.text || `${fact.value}${fact.unit ? ` ${fact.unit}` : ""}`;
        return (
          <button
            key={i}
            type="button"
            className="fact-link num"
            data-source={fact.source ?? "bank"}
            aria-expanded={activeFact === fact.id}
            aria-controls={`fact-${answer.trace_id}`}
            onClick={() => onFact(activeFact === fact.id ? null : fact.id)}
          >
            {label}
          </button>
        );
      })}
    </p>
  );
}

/** Откуда цифра: подпись факта, источник, шаг и формула для расчёта. */
export function FactSource({ fact, steps, id }: { fact: Fact; steps: StepRecord[]; id: string }) {
  const step = steps.find((s) => s.id === fact.source_step_id);
  return (
    <div className="fact-source" id={id} data-source={fact.source ?? "bank"} role="note">
      <div className="fact-source__label">
        <BankText value={fact.label} />
        {": "}
        <span className="num">
          {fact.value}
          {fact.unit ? ` ${fact.unit}` : ""}
        </span>
      </div>
      <div className="fact-source__from">{t("chat.fact_source", { source: t(`route.sources.${fact.source ?? "bank"}`) })}</div>
      {step ? <div className="fact-source__step">{t("route.fact_step", { step: step.title || step.operation })}</div> : null}
      {fact.formula ? <div className="fact-source__formula num">{t("route.fact_formula", { formula: fact.formula })}</div> : null}
    </div>
  );
}

export function ChecksList({ checks, title = t("chat.sections.checks") }: { checks: Check[]; title?: string }) {
  if (!checks.length) return null;
  return (
    <section className="checks" aria-label={title}>
      <h4 className="answer__section-title">{title}</h4>
      <ul className="checks__list">
        {checks.map((c) => (
          <li key={c.code} className="check" data-check={c.result}>
            <span className="check__result">{t(`chat.check_result.${c.result === "not_checked" ? "unknown" : c.result}`)}</span>
            <span className="check__text">
              <BankText value={c.text} />
              {c.note ? (
                <>
                  {" "}
                  <BankText className="check__note" value={c.note} />
                </>
              ) : null}
            </span>
            {c.registry ? (
              <span className="check__light" data-light={c.registry.level}>
                {t(`sign.recipient_check_levels.${c.registry.level}`)}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function Assumptions({ answer }: { answer: AgentResponse }) {
  const items = answer.assumptions ?? [];
  if (!items.length) return null;
  return (
    <section className="assumptions">
      <h4 className="answer__section-title">{t("chat.sections.assumptions")}</h4>
      <ul>
        {items.map((a, i) => (
          <li key={i}>
            <BankText value={a.text} />
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Вопрос с вариантами: варианты строит код, человек выбирает кнопкой. */
export function Clarification({ answer, disabled, onChoose }: { answer: AgentResponse; disabled: boolean; onChoose: (o: Option) => void }) {
  const options = answer.options ?? [];
  if (!options.length) return null;
  return (
    <section className="clarification" aria-label={t("chat.clarify_choose")}>
      {answer.clarification_reason ? <p className="clarification__reason">{answer.clarification_reason}</p> : null}
      <p className="answer__section-title">{t("chat.clarify_choose")}</p>
      <ul className="clarification__options">
        {options.map((o) => (
          <li key={o.id}>
            <button type="button" className="option-button" disabled={disabled} onClick={() => onChoose(o)}>
              <BankText className="option-button__label" value={o.label} />
              {o.hint ? <BankText className="option-button__hint" value={o.hint} /> : null}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Разбор ошибки по четырём пунктам: что, почему, что уже сделано, что можно сделать. Код человеку не показываем. */
export function ErrorBlock({ answer, disabled, onChoose }: { answer: AgentResponse; disabled: boolean; onChoose: (o: Option) => void }) {
  const e = answer.error;
  if (!e) return null;
  const warn = ["BANK_UNAVAILABLE", "STATUS_UNKNOWN", "LLM_UNAVAILABLE", "LLM_BUDGET_EXCEEDED", "STEP_LIMIT", "TIMEOUT"].includes(e.code);
  return (
    <section className="error-block" data-tone={warn ? "warn" : "danger"} aria-label={t("chat.sections.error")}>
      <p className="error-block__what">
        <BankText value={e.what} />
      </p>
      <p className="error-block__why">
        <span className="visually-hidden">{tAgent("error_parts.why")}: </span>
        <BankText value={e.why} />
      </p>
      {e.done?.length ? (
        <div className="error-block__done">
          <h4 className="answer__section-title">{tAgent("error_parts.done")}</h4>
          <ul>
            {e.done.map((d, i) => (
              <li key={i}>
                <BankText value={d} />
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {e.next?.length || e.next_text ? (
        <div className="error-block__next">
          <h4 className="answer__section-title">{tAgent("error_parts.next")}</h4>
          {e.next_text ? <BankText value={e.next_text} /> : null}
          <ul className="clarification__options">
            {(e.next ?? []).map((o) => (
              <li key={o.id}>
                <button type="button" className="option-button" disabled={disabled} onClick={() => onChoose(o)}>
                  <BankText className="option-button__label" value={o.label} />
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

/** Отказ — не авария, а граница: упор маршрута и спокойный текст. */
export function RefusalBlock({ answer }: { answer: AgentResponse }) {
  const r = answer.refusal;
  if (!r) return null;
  return (
    <section className="refusal" data-refusal={r.code} data-tone={r.code === "injection_detected" ? "warn" : "neutral"}>
      <p className="refusal__stop">{t("route.refused")}</p>
      <p className="refusal__text">
        <BankText value={r.text} />
      </p>
    </section>
  );
}
