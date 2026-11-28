import type { AgentResponse } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { usePanel } from "../service/ServicePanel";
import { hasText, t } from "../texts";
import { ChecksList } from "./Answer";

export type WhyLevel = "short" | "steps";

const NUMERIC = new Set(["money", "date", "count", "rate", "percent"]);

/**
 * Строка «Почему так?» под ответом (work/DESIGN.md, 6.14): «Коротко» / «Шаги и проверки» / «Полный след»,
 * переключатель «Что видела модель» и «Журнал запроса». Полный след и взгляд модели — в служебной панели слева.
 */
export function WhyLine({ answer, level, onLevel }: { answer: AgentResponse; level: WhyLevel; onLevel: (l: WhyLevel) => void }) {
  const { panel, open, close } = usePanel();
  const modelOpen = panel?.kind === "model" && panel.traceId === answer.trace_id;
  return (
    <div className="why">
      <span className="why__title">{t("why.title")}</span>
      <div className="segments" role="group" aria-label={t("why.title")}>
        <button type="button" className="segments__item" aria-pressed={level === "short"} onClick={() => onLevel("short")}>
          {t("why.levels.short.label")}
        </button>
        <button type="button" className="segments__item" aria-pressed={level === "steps"} onClick={() => onLevel("steps")}>
          {t("why.levels.steps.label")}
        </button>
        <button type="button" className="segments__item" onClick={() => open({ kind: "journal", traceId: answer.trace_id })}>
          {t("why.levels.trace.label")}
        </button>
      </div>
      <button
        type="button"
        className="button--link"
        aria-pressed={modelOpen}
        onClick={() => (modelOpen ? close() : open({ kind: "model", traceId: answer.trace_id }))}
      >
        {t("why.model_toggle")}
      </button>
      <button type="button" className="button--link" onClick={() => open({ kind: "journal", traceId: answer.trace_id })}>
        {t("journal.title")}
      </button>
    </div>
  );
}

const SOURCE_WORDS = { bank: "route.sources.bank", policy: "route.sources.policy", calc: "route.sources.calc", registry: "route.sources.registry", user: "route.sources.user" } as const;

/** «Шаги и проверки»: что я понял (допущения с «Не так»), что проверил, откуда цифры. Шаги — маршрут выше. */
export function WhyDetails({ answer, onNotSo }: { answer: AgentResponse; onNotSo: (text: string) => void }) {
  const assumptions = answer.assumptions ?? [];
  const facts = answer.facts ?? [];
  const reasonKey = answer.summary_reason && answer.summary_reason !== "no_model" ? `why.summary_reasons.${answer.summary_reason}` : "";
  const origin = reasonKey && hasText(reasonKey) ? t(reasonKey) : answer.summary_source === "model" ? t("why.summary_from_model") : t("why.summary_from_template");
  return (
    <div className="why-details">
      <p className="why-details__origin">{origin}</p>

      <section className="why-details__section">
        <h4 className="answer__section-title">{t("chat.sections.assumptions")}</h4>
        {assumptions.length === 0 ? (
          <p className="empty">{t("why.no_assumptions")}</p>
        ) : (
          <ul className="why-details__list">
            {assumptions.map((a, i) => (
              <li key={i}>
                <BankText value={a.text} />{" "}
                <button type="button" className="button--link" onClick={() => onNotSo(t("why.not_so_prefill", { text: a.text }))}>
                  {t("why.not_so")}
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="why-details__section">
        {(answer.checks ?? []).length ? <ChecksList checks={answer.checks ?? []} /> : <p className="empty">{t("why.no_checks")}</p>}
      </section>

      {facts.length ? (
        <section className="why-details__section">
          <h4 className="answer__section-title">{t("chat.sections.facts")}</h4>
          <table className="why-details__facts">
            <tbody>
              {facts.map((f) => (
                <tr key={f.id}>
                  <th scope="row">
                    <BankText value={f.label} />
                  </th>
                  {/* Суммы и даты не рвём; имена, назначения и счета переносятся, иначе на 390 таблица раздвигает страницу. */}
                  <td className={NUMERIC.has(f.kind ?? "text") ? "amount-col num" : "why-details__value"}>
                    {f.value}
                    {f.unit ? ` ${f.unit}` : ""}
                  </td>
                  <td className="why-details__source">
                    {t(SOURCE_WORDS[f.source ?? "bank"])}
                    {f.formula ? `: ${f.formula}` : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}
    </div>
  );
}
