import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { chooseBank, type BankId } from "../bankChoice";
import { orderTitle, rememberDocumentNames } from "../bankb/orderTitle";
import type { AgentResponse, Option } from "../contracts/agent_response";
import { HomeSheet } from "../v7/HomeSheet";
import { Assumptions, Clarification } from "./Answer";
import { SummaryText } from "./ReadView";

// Итоговые снимки, 01.12.2026, 05:45: точка после числа на новой строке, «.·» между допущениями, чужое название бланка.
const plain = (el: Element | null) => (el?.textContent ?? "").replace(/\s+/g, " ").trim();
const nothing = () => undefined;

beforeEach(() => vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener: nothing, removeEventListener: nothing })));
afterEach(() => {
  cleanup();
  chooseBank("a");
  vi.unstubAllGlobals();
});

describe("знак за числом не отрывается от числа", () => {
  const fact = (id: string, value: string) => ({ id, label: "Сумма", value, unit: "BYN", kind: "money", source: "bank" });
  const show = (parts: { text: string; fact_id?: string }[]) => {
    const answer = { kind: "answer", trace_id: "t", session_id: "s", summary: parts.map((p) => p.text).join(""), summary_parts: parts, facts: [fact("f1", "800,00"), fact("f2", "0,30")] } as unknown as AgentResponse;
    return render(
      <MemoryRouter>
        <SummaryText answer={answer} activeFact={null} onFact={nothing} />
      </MemoryRouter>,
    ).container;
  };

  it("точка, запятая и скобка стоят в одной обёртке с числом; слова ответа прежние", () => {
    const box = show([{ text: "Подготовил платёж: ИП Гурко, " }, { text: "800,00 BYN", fact_id: "f1" }, { text: ". Осталось подписать (комиссия " }, { text: "0,30 BYN", fact_id: "f2" }, { text: "), проверьте." }]);
    expect(Array.from(box.querySelectorAll(".fact-hold")).map(plain)).toEqual(["800,00 BYN.", "0,30 BYN),"]);
    expect(plain(box)).toContain("ИП Гурко, 800,00 BYN. Осталось подписать (комиссия 0,30 BYN), проверьте.");
  });

  it("за числом слово, другое число или конец строки — обёртки нет", () => {
    const box = show([{ text: "Было " }, { text: "800,00 BYN", fact_id: "f1" }, { text: " и " }, { text: "0,30 BYN", fact_id: "f2" }]);
    expect(box.querySelectorAll(".fact-hold")).toHaveLength(0);
    expect(box.querySelectorAll(".fact-link")).toHaveLength(2);
  });
});

describe("допущения одной строкой", () => {
  it("точки перед «·» нет, у последнего она остаётся, слова прежние", () => {
    const items = ["Получатель ИП Гурко — так я понял «за аренду».", "Код назначения — 2305, «Аренда».", "Счёт списания — единственный в BYN."];
    const { container } = render(<Assumptions answer={{ kind: "answer", trace_id: "t", session_id: "s", summary: "", assumptions: items.map((text) => ({ kind: "other", text })) } as unknown as AgentResponse} />);
    expect(Array.from(container.querySelectorAll("li")).map(plain)).toEqual(["Получатель ИП Гурко — так я понял «за аренду»", "Код назначения — 2305, «Аренда»", "Счёт списания — единственный в BYN."]);
  });
});

describe("бланк озаглавлен так, как этот банк называет документ", () => {
  const options: Option[] = [1, 2].map((n) => ({ id: `cp${n}`, label: `ИП Вымышленный ${n}`, hint: `УНП 99100000${n}`, payload: { counterparty_id: `c${n}` } }));
  const blank = (bank: BankId) => {
    chooseBank(bank);
    const home = render(
      <MemoryRouter>
        <HomeSheet accounts={[]} waiting={[]} due={{ id: "due", sum: "875.00", currency: "BYN", payee: "ФСЗН", date: "25.11.2026", what: "Взносы", full: "Взносы в ФСЗН", ask: "Заплати взносы" } as never} today="2026-11-25" onAsk={nothing} onDraft={nothing} />
      </MemoryRouter>,
    );
    const question = render(<Clarification answer={{ kind: "clarification", trace_id: "t", session_id: "s", summary: "Кому платим?", options } as AgentResponse} disabled={false} onChoose={nothing} />);
    return [home.container, question.container].map((c) => plain(c.querySelector(".p7-head__t, .p7-head")));
  };

  it("«Вежа» — платёжное поручение", () => {
    for (const head of blank("a")) expect(head).toContain("Платёжное поручение");
  });

  it("«Брама» — как она назвала сама; пока не назвала — «Документ», но не чужим именем", () => {
    for (const head of blank("b")) {
      expect(head).toContain("Документ");
      expect(head).not.toContain("Платёжное поручение");
    }
    cleanup();
    act(() => rememberDocumentNames({ payment_order: "Платёжная инструкция" }, "b"));
    for (const head of blank("b")) expect(head).toContain("Платёжная инструкция");
    expect([orderTitle("a"), orderTitle("b")]).toEqual(["Платёжное поручение", "Платёжная инструкция"]);
  });
});
