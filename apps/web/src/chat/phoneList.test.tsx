import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import type { AgentResponse } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { ChatPanel } from "./ChatPanel";
import { firstRows } from "./ReadView";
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

  // Браузерный тест сайта, А6: «Подходящих операций: 3» — и ни одной операции на экране. Строка операции начинается с даты, а не с
  // «№» или знака списка: правило первых трёх строк её не узнавало.
  const op = (n: number) => `0${n}.11.2026 — списание 800,00 BYN: ООО «Поставщик ${n}», «аренда».`;
  const operations = (n: number): Partial<AgentResponse> => ({
    summary: `Посмотрел выписку с 01.09.2026 по 01.12.2026. Подходящих операций: ${n}.`,
    view: { headline_label: "", table_fact_ids: [], more_text: Array.from({ length: n }, (_, i) => op(i + 1)), link_url: "/statement", link_label: "Выписка" } as AgentResponse["view"],
  });

  it("телефон, операции: три из трёх — все в ленте, кнопки нет, ссылка на месте", () => {
    panel(true, operations(3));
    const answer = document.querySelector(".answer") as HTMLElement;
    for (const n of [1, 2, 3]) expect(answer.textContent).toContain(`Поставщик ${n}`);
    expect(answer.querySelector(".answer__more")).toBeNull();
    expect(screen.getByRole("link", { name: "Выписка" })).toBeInTheDocument();
  });

  it("телефон, операции: восемь — три в ленте, остальные по «Показать все 8», в листе все и по порядку", () => {
    panel(true, operations(8));
    const answer = document.querySelector(".answer") as HTMLElement;
    expect(answer.textContent).toContain("Подходящих операций: 8");
    for (const n of [1, 2, 3]) expect(answer.textContent).toContain(`Поставщик ${n}`);
    for (const n of [4, 5, 6, 7, 8]) expect(answer.textContent).not.toContain(`Поставщик ${n}`);
    fireEvent.click(screen.getByRole("button", { name: t("v6.all_rows", { count: "8" }) }));
    const sheet = screen.getByRole("dialog").textContent ?? "";
    const at = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => sheet.indexOf(`Поставщик ${n}`));
    expect(at.every((x) => x >= 0)).toBe(true);
    expect([...at].sort((a, b) => a - b)).toEqual(at);
  });

  it("телефон, операции: дата в строке — ссылка на факт, строку всё равно видно", () => {
    const date = (n: number) => ({ id: `d${n}`, label: "Дата операции", value: `0${n}.11.2026`, raw: `2026-11-0${n}`, kind: "date" });
    panel(true, {
      summary: ["Подходящих операций: 4.", op(1), op(2), op(3), op(4)].join("\n"),
      facts: [1, 2, 3, 4].map(date) as never,
      summary_parts: [{ text: "Подходящих операций: 4.\n" }, ...[1, 2, 3, 4].flatMap((n) => [{ text: `0${n}.11.2026`, fact_id: `d${n}` }, { text: `${op(n).slice(10)}\n` }])],
      view: { headline_label: "", table_fact_ids: [], link_url: "/statement", link_label: "Выписка" } as AgentResponse["view"],
    });
    const answer = document.querySelector(".answer") as HTMLElement;
    for (const n of [1, 2, 3]) expect(answer.textContent).toContain(`Поставщик ${n}`);
    expect(answer.textContent).not.toContain("Поставщик 4");
    expect(screen.getByRole("button", { name: t("v6.all_rows", { count: "4" }) })).toBeInTheDocument();
  });

  const month = (name: string) => `${name} 2026 — поступлений: 2, на 1 000,00 BYN.`;
  const months = (more: string[]): Partial<AgentResponse> => ({
    summary: ["Выписка с 01.06.2026 по 01.12.2026, только операции со словом «Evolution»: поступило 4 000,00 BYN, списано 0,00 BYN, операций — 8.", month("Июнь"), month("Июль")].join("\n"),
    view: { headline_label: "", table_fact_ids: [], more_text: more, link_url: "/statement", link_label: "Выписка" } as AgentResponse["view"],
  });

  it("телефон, месяцы выписки: первые три в ленте, остальные — по «Показать все 5»", () => {
    panel(true, months([month("Август"), month("Сентябрь"), month("Октябрь")]));
    const answer = document.querySelector(".answer") as HTMLElement;
    for (const name of ["Июнь", "Июль", "Август"]) expect(answer.textContent).toContain(`${name} 2026 — поступлений`);
    for (const name of ["Сентябрь", "Октябрь"]) expect(answer.textContent).not.toContain(`${name} 2026 — поступлений`);
    fireEvent.click(screen.getByRole("button", { name: t("v6.all_rows", { count: "5" }) }));
    expect(screen.getByRole("dialog").textContent).toContain(month("Октябрь"));
  });

  it("телефон: все строки на виду, спрятаны только слова под ними — «Подробнее», а не «Показать все 3»", () => {
    panel(true, months([month("Август"), "Файл выписки с этим же отбором — PDF или CSV — по кнопкам ниже."]));
    const answer = document.querySelector(".answer") as HTMLElement;
    for (const name of ["Июнь", "Июль", "Август"]) expect(answer.textContent).toContain(`${name} 2026 — поступлений`);
    expect(answer.textContent).not.toContain("Файл выписки");
    expect(screen.queryByRole("button", { name: /Показать все/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: t("v4.more") }));
    expect(screen.getByRole("dialog").textContent).toContain("Файл выписки");
  });

  it("телефон: период и одна дата в предложении — не список", () => {
    const period = "01.06.2026 — 01.12.2026, операций: 8.";
    expect(firstRows([[{ text: period }], [{ text: period }]])).toBeNull();
    expect(firstRows([[{ text: "Нашёл." }], [{ text: "05.12.2026 — последний день срока." }], [{ text: "Заплатить можно сейчас." }]])).toBeNull();
    expect(firstRows([[{ text: "Итоги." }], [{ text: "Март прошёл без трат." }], [{ text: "Май — тоже." }]])).toBeNull();
  });

  it("компьютер, операции: все строки на виду, кнопки нет", () => {
    panel(false, operations(8));
    const answer = document.querySelector(".answer") as HTMLElement;
    for (const n of [1, 2, 3, 4, 5, 6, 7, 8]) expect(answer.textContent).toContain(`Поставщик ${n}`);
    expect(answer.querySelector(".answer__more")).toBeNull();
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
