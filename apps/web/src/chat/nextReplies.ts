import type { AgentResponse } from "../contracts/agent_response";
import { plainSpaces } from "../format/typo";
import { t, tList } from "../texts";
import type { ChatTurn } from "./useChat";

/** Сколько подсказок под ответом. */
const SHOWN = 2;

/**
 * «Подготовить налог на 325,00 BYN до 07.12.2026» — под ответом из календаря обязательных платежей (круг 2 проверяющих, 26):
 * сумма и срок — из фактов ответа, ближайший платёж стоит первым. Понимает эту фразу код (apps/agent/core/next_step.py).
 */
function taxReply(answer: AgentResponse): string | null {
  const step = answer.steps?.find((s) => s.operation === "list_obligations" && s.status === "ok");
  if (!step) return null;
  const facts = (answer.facts ?? []).filter((f) => f.source_step_id === step.id);
  const at = facts.findIndex((f, i) => f.kind === "money" && facts[i + 1]?.kind === "date");
  if (at < 0) return null;
  const [tax, due] = [facts[at], facts[at + 1]];
  const title = tax.label.toLowerCase();
  const what = title.includes("фсзн") ? "fszn" : title.includes("налог") ? "tax" : "other";
  return plainSpaces(t("v6.replies.tax", { what: t(`v6.replies.tax_what.${what}`), amount: `${tax.value} ${tax.unit ?? ""}`.trim(), date: due.value }));
}

/** Вопросы к теме ответа: операция без своего списка — null. */
function afterOp(op: string | null | undefined): string[] | null {
  try {
    return op ? tList(`v6.replies.after.${op}` as Parameters<typeof tList>[0]) : null;
  } catch {
    return null; // для этой операции своих подсказок нет
  }
}

/** Что спросить дальше — по ответу: дело из него самого, потом вопрос к этой теме, потом общие. */
export function nextReplies(turn: ChatTurn): string[] {
  const answer = turn.answer;
  if (turn.phase !== "done" || !answer || answer.error || answer.options?.length) return [];
  const pick = (list: string[]) => [...new Set(list)].filter((x) => x !== turn.text).slice(0, SHOWN);
  if (answer.fraud?.level === 2) return pick(tList("v6.replies.fraud"));
  if (answer.pending_action) return pick(tList("v6.replies.pay"));
  const tax = taxReply(answer);
  const about = [...(answer.steps ?? [])].reverse().map((s) => (s.status === "ok" ? afterOp(s.operation) : null)).find(Boolean) ?? [];
  return pick([...(tax ? [tax] : []), ...about, ...tList("v6.replies.read")]);
}
