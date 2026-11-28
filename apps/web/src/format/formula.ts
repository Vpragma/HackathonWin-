import type { Fact } from "../contracts/agent_response";

/**
 * Формула расчёта для человека: служебные имена фактов («f9 − f8») заменяются их подписями
 * («Доступно» − «К списанию»). Имя без факта не показывается вовсе: служебных следов на экране нет (docs/11, п. 13).
 */
export function humanFormula(formula: string, facts: Pick<Fact, "id" | "label">[]): string {
  const byId = new Map(facts.map((f) => [f.id, f.label]));
  return formula
    .replace(/\bf\d+\b/g, (id) => {
      const label = byId.get(id);
      return label ? `«${label}»` : "…";
    })
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * Есть ли в показанном тексте служебные следы: незаполненная подстановка «{phrase}» или имя факта «f9».
 * Имя факта — строчная f и до трёх цифр отдельным словом; отпечаток «F599-B4A9» и «f-12a» следами не считаются.
 */
export const SERVICE_TRACE_PATTERNS = [/\{[a-z_][a-z0-9_]*\}/i, /(?<![\wа-яёА-ЯЁ-])f\d{1,3}(?![\wа-яёА-ЯЁ-])/] as const;

export function hasServiceTraces(text: string): boolean {
  return SERVICE_TRACE_PATTERNS.some((rx) => rx.test(text));
}
