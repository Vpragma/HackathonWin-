import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import type { AgentResponse } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { ChatPanel } from "./ChatPanel";
import type { ChatTurn } from "./useChat";

// Список в ответе на телефоне (живой проверяющий, 30.11, п. 24 и 29): «Подробнее» стояло посередине списка и прятало одну
// строку — самый дорогой счёт, а хвост оставался на виду. Из середины ничего не прячется: начало, под ним одна кнопка, в
// листе — список целиком и по порядку.
const row = (n: number, sum: string) => `№ ${n} от 24.11.2026 на ${sum} BYN, срок 04.12.2026 — ООО «Поставщик ${n}»`;
const turn = (answer: Partial<AgentResponse>): ChatTurn => ({
  key: "a", text: "что оплатить на этой неделе", askedAt: "2026-11-30T21:30:00+03:00", plan: [], steps: [], phase: "done", recoverTries: 0,
  answer: { kind: "answer", trace_id: "tr_1", session_id: "ses_1", facts: [], ...answer } as AgentResponse,
});

function panel(narrow: boolean, answer: Partial<AgentResponse>) {
  vi.stubGlobal("matchMedia", () => ({ matches: narrow, addEventListener: () => undefined, removeEventListener: () => undefined }));
  render(
    <SessionProvider api={createApi("mock")}>
      <MemoryRouter>
        <ChatPanel turns={[turn(answer)]} busy={false} send={vi.fn()} onBankChanged={() => undefined} />
      </MemoryRouter>
    </SessionProvider>,
  );
}

const invoices: Partial<AgentResponse> = {
  summary: ["Нашёл неоплаченные счета: 6, всего на 4 124,90 BYN. Ближайший срок — 03.12.2026.", row(64, "410,00"), row(2051, "1 840,00")].join("\n"),
  view: { headline_label: "", table_fact_ids: [], more_text: [row(315, "920,00"), row(2611, "64,90"), row(2612, "250,00"), row(1183, "640,00")] } as AgentResponse["view"],
};

beforeEach(() => sessionStorage.clear());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("длинный список в ответе", () => {
  it("телефон: одна кнопка «Показать все 6» после строк, ниже неё строк нет", () => {
    panel(true, invoices);
    const answer = document.querySelector(".answer") as HTMLElement;
    const button = screen.getByRole("button", { name: t("v6.all_rows", { count: "6" }) });
    const lines = Array.from(answer.querySelectorAll("p, li"));
    expect(lines.length).toBeGreaterThan(0);
    for (const line of lines) expect(line.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING, line.textContent ?? "").toBeTruthy();
    expect(answer.textContent).not.toContain("Поставщик 1183");
    fireEvent.click(button);
    const sheet = screen.getByRole("dialog").textContent ?? "";
    const at = [64, 2051, 315, 2611, 2612, 1183].map((n) => sheet.indexOf(`Поставщик ${n}`));
    expect(at.every((x) => x >= 0)).toBe(true);
    expect([...at].sort((a, b) => a - b)).toEqual(at);
  });

  // Круг 3 проверяющих, А32: два предложения над списком — и на первом экране не было ни одного счёта, только «Показать все 6».
  it("телефон: слова над списком и первые три строки, сколько бы слов ни было; остальное — по кнопке", () => {
    const heading = "Нашёл неоплаченные счета: 6, всего на 4 124,90 BYN. Ближайший срок — 03.12.2026.\nХватит на все: доступно 4 870,40 BYN, после оплаты останется 745,50 BYN.";
    panel(true, { ...invoices, summary: `${heading}\n${row(64, "410,00")}`, view: { ...invoices.view!, more_text: [row(2051, "1 840,00"), ...invoices.view!.more_text!] } });
    const answer = document.querySelector(".answer") as HTMLElement;
    for (const n of [64, 2051, 315]) expect(answer.textContent).toContain(`Поставщик ${n}`);
    for (const n of [2611, 2612, 1183]) expect(answer.textContent).not.toContain(`Поставщик ${n}`);
    expect(answer.textContent).toContain("Хватит на все");
    expect(screen.getByRole("button", { name: t("v6.all_rows", { count: "6" }) })).toBeInTheDocument();
  });

  it("телефон: трёх строк и меньше прятать нечего — кнопки нет", () => {
    panel(true, { summary: ["Нашёл счета: 3.", row(1, "410,00"), row(2, "1 840,00"), row(3, "64,90")].join("\n"), view: { headline_label: "", table_fact_ids: [], link_url: "/documents", link_label: "Документы" } as AgentResponse["view"] });
    const answer = document.querySelector(".answer") as HTMLElement;
    for (const n of [1, 2, 3]) expect(answer.textContent).toContain(`Поставщик ${n}`);
    expect(screen.queryByRole("button", { name: /Показать все/ })).toBeNull();
  });

  it("компьютер: все строки на виду, кнопки нет", () => {
    panel(false, invoices);
    const answer = document.querySelector(".answer") as HTMLElement;
    for (const n of [64, 2051, 315, 2611, 2612, 1183]) expect(answer.textContent).toContain(`Поставщик ${n}`);
    expect(screen.queryByRole("button", { name: /Показать все/ })).toBeNull();
  });

  it("над карточкой подписи на телефоне — одна фраза, остальное листом", () => {
    panel(true, {
      ...invoices,
      kind: "confirmation_required",
      summary: "Подготовил платёж: ООО «Стройдрев», 1 840,00 BYN. Осталось подписать.\nСумму взял из счёта № 2051: 1 840,00 BYN.",
      view: { headline_label: "", table_fact_ids: [], more_text: ["Хватит и на «Подоходный налог»: 325,00 BYN до 07.12.2026."] } as AgentResponse["view"],
      pending_action: { document_id: "doc_57", document_number: "57", fingerprint: "fp", card_url: "/documents/doc_57", confirmation: "code" },
    });
    const answer = document.querySelector(".answer") as HTMLElement;
    expect(answer.textContent).toContain("Подготовил платёж.");
    expect(answer.textContent).not.toContain("Подоходный налог");
    fireEvent.click(screen.getByRole("button", { name: t("v4.more") }));
    expect(screen.getByRole("dialog").textContent).toContain("Подоходный налог");
  });
});
