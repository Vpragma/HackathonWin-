import type { AgentResponse } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { useNarrow } from "../components/useNarrow";
import { humanFormula } from "../format/formula";
import { usePanel } from "../service/ServicePanel";
import { hasText, t } from "../texts";
import { assistantName, useFace } from "../v4/face";
import { ChecksList } from "./Answer";

export type WhyLevel = "short" | "steps";

const NUMERIC = new Set(["money", "date", "count", "rate", "percent"]);

/**
 * Под ответом — чем помощник отвечает за свои слова: «Почему так?» (шаги и проверки здесь же), «Журнал запроса» и «Что
 * видела модель» (служебная панель справа). Одной полосой со значками, а не мелкими серыми ссылками (12.16).
 */
export function WhyLine({ answer, level, onLevel }: { answer: AgentResponse; level: WhyLevel; onLevel: (l: WhyLevel) => void }) {
  const { panel, open, close } = usePanel();
  const seen = t("v6.seen_by", { name: assistantName(useFace().id) });
  const modelOpen = panel?.kind === "model" && panel.traceId === answer.trace_id;
  const narrow = useNarrow();
  return (
    <div className="why" role="group" aria-label={t("why.title")}>
      <button type="button" className="why__link" aria-label={t("why.title")} aria-expanded={level === "steps"} onClick={() => onLevel(level === "steps" ? "short" : "steps")}>
        <Icon name="info" size={18} />
        <WhyLabel full={t("why.title")} short={t("why.title")} />
      </button>
      <button type="button" className="why__link" aria-label={t("journal.title")} onClick={() => open({ kind: "journal", traceId: answer.trace_id })}>
        <Icon name="table" size={18} />
        <WhyLabel full={t("journal.title")} short={t("why.short.journal")} />
      </button>
      {narrow ? null : (
        <button type="button" className="why__link" aria-label={seen} aria-pressed={modelOpen} onClick={() => (modelOpen ? close() : open({ kind: "model", traceId: answer.trace_id }))}>
          <Icon name="shield" size={18} />
          <WhyLabel full={seen} short={seen} />
        </button>
      )}
    </div>
  );
}

/** Строка «Что видел Писарь» в листе «Почему так?» на телефоне: под ответом ей тесно, а по смыслу она — часть объяснения. */
export function SeenLink({ answer, onGo }: { answer: AgentResponse; onGo: () => void }) {
  const { open } = usePanel();
  const seen = t("v6.seen_by", { name: assistantName(useFace().id) });
  return (
    <button
      type="button"
      className="sheet__go"
      onClick={() => {
        onGo();
        open({ kind: "model", traceId: answer.trace_id });
      }}
    >
      {seen}
      <Icon name="chevron-right" size={18} />
    </button>
  );
}

/** Подпись кнопки: полная на компьютере, короткая на телефоне (в одну строку); имя кнопки всегда полное. */
function WhyLabel({ full, short }: { full: string; short: string }) {
  return (
    <>
      <span className="why__label why__label--full">{full}</span>
      <span className="why__label why__label--short" aria-hidden="true">
        {short}
      </span>
    </>
  );
}

const SOURCE_WORDS = { bank: "route.sources.bank", policy: "route.sources.policy", calc: "route.sources.calc", registry: "route.sources.registry", user: "route.sources.user" } as const;

/** «Шаги и проверки»: что я понял (допущения с «Не так»), что проверил, откуда цифры. Шаги — маршрут выше. */
export function WhyDetails({ answer, onNotSo }: { answer: AgentResponse; onNotSo: (text: string) => void }) {
  const narrow = useNarrow();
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
                <button type="button" className="button--link why-details__not-so" onClick={() => onNotSo(t("why.not_so_prefill", { text: a.text }))}>
                  {narrow && a.kind === "account" ? t("v6.other_account") : t("why.not_so")}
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
                  <td className="why-details__source" data-formula={f.formula ? "true" : undefined}>
                    {t(SOURCE_WORDS[f.source ?? "bank"])}
                    {f.formula ? `: ${humanFormula(f.formula, facts)}` : ""}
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
