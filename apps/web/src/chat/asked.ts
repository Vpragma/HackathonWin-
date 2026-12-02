import type { AgentResponse } from "../contracts/agent_response";

export interface Asked {
  /** Сам вопрос — последнее предложение с «?»: крупно. */
  question: string;
  /** Что сказано до вопроса: мелко под ним. Пусто — говорить нечего или это уже стоит на листе. */
  before: string;
  /** Первая фраза, которой на экране нет: ту же причину называет лист. */
  onSheet: string;
}

type Source = Pick<AgentResponse, "summary"> & Partial<Pick<AgentResponse, "summary_parts" | "clarification_reason">> & { options?: unknown[] | null };

/**
 * «Получателя вы не назвали. Кому платим?» → вопрос крупно; «Получателя вы не назвали» не повторяется, если причину называет лист.
 * Встречный ответ («Сегодня вторник. Вернёмся к делу. Кому платим?») — слова по делу: они видны всегда. Числа-ссылки не режутся.
 */
export function askedOf(a: Source): Asked | null {
  const text = a.summary.trim();
  if (!a.options?.length || text.includes("\n") || a.summary_parts?.some((p) => p.fact_id)) return null;
  const m = /^(.*[.!?…])\s+([^.!?…]+\?)$/su.exec(text);
  if (!m) return null;
  const before = m[1].trim();
  const phrases = before.match(/[^.!?…]+[.!?…]+/gu) ?? [before];
  const reason = a.clarification_reason?.toLocaleLowerCase().trim() ?? "";
  const said = phrases.length === 1 && reason.startsWith(before.slice(0, -1).toLocaleLowerCase()) && !/\d/.test(before);
  return { question: m[2].trim(), before: said ? "" : before, onSheet: said ? before : "" };
}

/** «ИП Ковалёв Сергей Михайлович, УНП 993000023» → имя крупно, УНП — мелко под ним вместе с подсказкой. */
export function nameAndUnp(label: string, hint?: string | null): { name: string; hint: string | null } {
  const m = /^(.*\S),\s+(УНП\s+\d{9})$/su.exec(label.trim());
  if (!m) return { name: label, hint: hint || null };
  return { name: m[1], hint: [m[2].replace(/\s+/, " "), (hint ?? "").replace(/^(последний платёж)\s+—\s+/i, "$1 ")].filter(Boolean).join(" · ") };
}
