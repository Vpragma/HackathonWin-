import type { AgentResponse } from "../contracts/agent_response";
import { t } from "../texts";
import { PLAIN_ERRORS, refusalLead } from "./Answer";
import { askedOf } from "./asked";
import { isRichView } from "./MoneyView";
import { firstRows, firstSentence, LONG, opening, spoken, type Part } from "./ReadView";

// Что из ответа помощника клиент видит сразу, что — под «Подробнее», что — в карточке и какие кнопки у него есть (круг 2
// проверяющих, 48): на пульте сотрудник читал слова, которых у клиента на экране не было. Правила — экрана телефона, самого
// строгого: что видно на нём, видно везде. Сверка с настоящим экраном — shown.test.tsx.

export type ShownAnswer = Pick<AgentResponse, "kind" | "summary"> &
  Partial<Pick<AgentResponse, "summary_parts" | "clarification_reason">> & {
    options?: { id: string; label: string }[];
    refusal?: { code: string; text: string } | null;
    error?: { code: string; what: string; why?: string; done?: string[]; next_text?: string | null; next?: { id: string; label: string }[] } | null;
    view?: { headline_label?: string; chart?: unknown; items?: unknown[]; files?: { file_label: string }[]; link_url?: string | null; link_label?: string | null; more_text?: string[] } | null;
    pending_action?: { document_number: string } | null;
    fraud?: { level?: number } | null;
  };

export interface Shown {
  /** Слова на экране. */
  words: string;
  /** Под «Подробнее». */
  more: string;
  /** Слова, которых у клиента на экране нет вовсе: вместо них — карточка с теми же данными. */
  inCard: string;
  /** Карточка документа на подпись. */
  document: string | null;
  buttons: string[];
}

const plain = (line: Part[]): string => line.map((p) => p.text ?? "").join("").trim();
const join = (lines: Part[][]): string => lines.map(plain).filter(Boolean).join("\n");

function linesOf(a: ShownAnswer): Part[][] {
  const lines: Part[][] = [[]];
  for (const p of a.summary_parts?.length ? a.summary_parts : [{ text: a.summary }]) {
    if (p.fact_id) {
      lines[lines.length - 1].push(p);
      continue;
    }
    (p.text ?? "").split(/\r?\n/).forEach((piece, i) => {
      if (i > 0) lines.push([]);
      if (piece) lines[lines.length - 1].push({ text: piece });
    });
  }
  return lines.filter((l) => l.length);
}

/** Мессенджер показывает ответ целиком: «Подробнее» там нет. */
export function shown(a: ShownAnswer, whole = false): Shown {
  const out: Shown = { words: "", more: "", inCard: "", document: a.pending_action?.document_number ?? null, buttons: [] };
  out.buttons = [...(a.view?.files ?? []).map((f) => f.file_label), ...(a.view?.link_label ? [a.view.link_label] : []), ...(a.options ?? []).map((o) => o.label), ...(a.error?.next ?? []).map((o) => o.label)];
  if (a.refusal) {
    const lead = whole ? a.refusal.text.trim() : refusalLead(a.refusal.text);
    return { ...out, words: lead, more: a.refusal.text.trim().slice(lead.length).trim() };
  }
  if (a.error) {
    const e = a.error;
    if (PLAIN_ERRORS.has(e.code)) return { ...out, words: [e.what, e.next_text || e.why].filter(Boolean).join("\n") };
    const details = [e.why, e.next_text].filter(Boolean).join("\n");
    const words = [e.what, e.done?.[0]].filter(Boolean).join("\n");
    return whole ? { ...out, words: [words, details].filter(Boolean).join("\n") } : { ...out, words, more: details };
  }
  const lines = linesOf(a);
  const tail = a.view?.more_text ?? [];
  if (whole) return { ...out, words: [join(lines), ...tail].filter(Boolean).join("\n") };
  const rich = isRichView(a.view as AgentResponse["view"]);
  if (a.view && !rich) {
    const said = join(spoken(lines));
    const all = join(lines);
    return { ...out, words: said, inCard: all.startsWith(said) ? all.slice(said.length).trim() : all === said ? "" : all };
  }
  const stopped = a.fraud?.level === 2 && a.pending_action && !a.view;
  if (a.pending_action && lines.length) {
    const first = firstSentence(lines[0]);
    const cut = first.cut || lines.length > 1 || tail.length > 0;
    if (stopped) return { ...out, words: plain(firstSentence([{ text: t("v6.fraud_lead", { doc_number: a.pending_action.document_number }) }]).line), more: join(lines) };
    return { ...out, words: plain(first.line), more: cut ? [join(lines), ...tail].join("\n") : "" };
  }
  const asked = a.view ? null : askedOf(a);
  if (asked) return { ...out, words: [asked.question, asked.before].filter(Boolean).join("\n"), inCard: asked.onSheet };
  const list = firstRows([...lines, ...tail.map((text): Part[] => [{ text }])]);
  if (list) {
    const words = join(list.lines);
    return { ...out, words, more: list.cut ? [join(lines), ...tail].filter(Boolean).join("\n").slice(words.length).trim() : "" };
  }
  const size = lines.reduce((sum, l) => sum + l.reduce((n, p) => n + (p.text ?? "").length, 0), 0);
  const start = size > LONG ? opening(lines) : { lines, cut: false };
  const left = start.cut ? join(lines).slice(join(start.lines).length).trim() : "";
  return { ...out, words: join(start.lines), more: [left, ...tail].filter(Boolean).join("\n") };
}
