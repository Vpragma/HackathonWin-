import { describe, expect, it } from "vitest";
import type { AgentResponse } from "../contracts/agent_response";
import { t, tList } from "../texts";
import { nextReplies } from "./nextReplies";
import type { ChatTurn } from "./useChat";

// Круг 2 проверяющих, 26: под ответом про налоги стояли общие «Как мне сэкономить?» и «Что нужно оплатить на этой неделе?», а
// подготовить сам налог было нечем. Подсказка следующего шага — по ответу.

const turn = (answer: Partial<AgentResponse>, text = "?"): ChatTurn => ({
  key: "a", text, askedAt: "2026-11-30T21:30:00+03:00", plan: [], steps: [], phase: "done", recoverTries: 0,
  answer: { kind: "answer", trace_id: "tr", session_id: "ses", summary: "Готово.", facts: [], steps: [], ...answer } as AgentResponse,
});
const step = (operation: string, id = "s1", status = "ok") => ({ id, operation, title: "", brief: "", status, started_at: "", duration_ms: 0 });
const money = (label: string, value: string, s = "s1") => ({ id: label, label, value, raw: "", unit: "BYN", kind: "money", source_step_id: s });
const due = (value: string, s = "s1") => ({ id: value, label: "Срок оплаты", value, raw: "", kind: "date", source_step_id: s });
const taxes = (label: string) => turn({ steps: [step("list_obligations")] as never, facts: [money(label, "1\u00a0480,00"), due("19.01.2027"), money("Взносы в ФСЗН за декабрь", "290,00"), due("20.01.2027")] as never });

describe("подсказки под ответом", () => {
  it.each([
    ["Подоходный налог за IV квартал 2026", "Подготовить налог на 1 480,00 BYN до 19.01.2027"],
    ["Взносы в ФСЗН за ноябрь", "Подготовить взносы в ФСЗН на 1 480,00 BYN до 19.01.2027"],
    ["Земельный сбор", "Подготовить платёж в бюджет на 1 480,00 BYN до 19.01.2027"],
  ])("под «%s» первой — «%s»", (label, first) => {
    const list = nextReplies(taxes(label));
    expect(list[0]).toBe(first);
    expect(list).toHaveLength(2);
  });

  it("календарь пуст или сумма не из него — налог не предлагаем", () => {
    expect(nextReplies(turn({ steps: [step("list_obligations")] as never })).join()).not.toContain("Подготовить");
    expect(nextReplies(turn({ steps: [step("get_balances")] as never, facts: [money("Доступно", "4 870,40"), due("30.11.2026")] as never })).join()).not.toContain("Подготовить");
    expect(nextReplies(turn({ steps: [step("list_obligations", "s1", "error")] as never, facts: [money("Подоходный налог", "325,00"), due("07.12.2026")] as never })).join()).not.toContain("Подготовить");
  });

  it("к теме ответа: после остатка — хватит ли; о том же второй раз не спрашиваем", () => {
    expect(nextReplies(turn({ steps: [step("get_balances")] as never }))[0]).toBe("Хватит ли денег до конца месяца?");
    expect(nextReplies(turn({ steps: [step("get_balances")] as never }, "Хватит ли денег до конца месяца?"))).not.toContain("Хватит ли денег до конца месяца?");
  });

  it("тема незнакома — общие; черновик и «стоп» — свои", () => {
    expect(nextReplies(turn({ steps: [step("get_fx_rates")] as never }))).toEqual(tList("v6.replies.read"));
    const pending = { document_id: "d", document_number: "57", fingerprint: "f", card_url: "" } as never;
    expect(nextReplies(turn({ pending_action: pending, steps: [step("list_obligations")] as never, facts: taxes("Налог").answer!.facts }))).toEqual(tList("v6.replies.pay"));
    expect(nextReplies(turn({ pending_action: pending, fraud: { level: 2, signals: [] } as never }))).toEqual(tList("v6.replies.fraud"));
  });

  it("названия — из текстов", () => {
    expect(t("v6.replies.tax", { what: "налог", amount: "1,00 BYN", date: "01.01.2027" })).toBe("Подготовить налог на 1,00 BYN до 01.01.2027");
  });
});
