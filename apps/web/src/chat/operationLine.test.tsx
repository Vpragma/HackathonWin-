import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import type { AgentResponse } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { operationOf } from "./ReadView";
import { TurnView } from "./TurnView";
import type { ChatTurn } from "./useChat";

// Сборщик, 01.12.2026: «найди куда 800 рублей пропало» на телефоне — четырнадцать строк слов до первой кнопки.
const one = (text: string) => operationOf([{ text }]);

describe("строка операции", () => {
  it("дата, сумма со знаком, кто; назначение с кавычками внутри не мешает", () => {
    expect(one("05.11.2026 — списание 800,00 BYN: ИП Ковалёв Сергей Михайлович, «Аренда помещения по договору № 12-А от 10.01.2025 за ноябрь 2026. Без НДС».")).toEqual({ date: "05.11.2026", sum: "−800,00 BYN", income: false, who: "ИП Ковалёв Сергей Михайлович" });
    expect(one("30.11.2026 — списание 45,00 BYN: Банк Вежа, «Плата за пакет услуг «Старт» за ноябрь 2026».")).toMatchObject({ who: "Банк Вежа" });
    expect(one("24.11.2026 — поступление 1 240,00 BYN: ООО «Нить-Связь», «По счёту 12».")).toEqual({ date: "24.11.2026", sum: "+1 240,00 BYN", income: true, who: "ООО «Нить-Связь»" });
    expect(one("24.11.2026 — поступление 1 240,00 BYN: Эквайринг, терминал 0147.")).toMatchObject({ who: "Эквайринг, терминал 0147" });
  });

  it("другие слова и числа-ссылки не трогаем", () => {
    expect(one("Сентябрь 2026 — поступлений: 1, на 10,00 BYN.")).toBeNull();
    expect(one("№ 1 от 24.11.2026 на 410,00 BYN, срок 04.12.2026 — ООО «Поставщик 1»")).toBeNull();
    expect(operationOf([{ text: "05.11.2026 — списание " }, { text: "800,00 BYN", fact_id: "f1" }, { text: ": ИП Ковалёв." }])).toBeNull();
  });
});

describe("на телефоне операция — две строки листа", () => {
  beforeEach(() => vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener: () => undefined, removeEventListener: () => undefined })));
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("видно дату, сумму и кто; слова сервера целиком — для читалки", () => {
    const lines = ["05.11", "05.10", "07.09"].map((d) => `${d}.2026 — списание 800,00 BYN: ИП Ковалёв Сергей Михайлович, «Аренда помещения».`);
    const answer = { kind: "answer", trace_id: "t", session_id: "s", summary: "Подходящих операций: 3.", view: { headline_label: "", table_fact_ids: [], chart: undefined, items: [], files: [], more_text: lines, link_url: "/statement", link_label: "Выписка" } } as unknown as AgentResponse;
    const turn: ChatTurn = { key: "a", text: "найди", askedAt: "2026-12-01T04:21:00+03:00", plan: [], steps: [], phase: "done", recoverTries: 0, answer: { ...answer, view: { ...answer.view, items: [{}] } } as AgentResponse };
    const nothing = () => undefined;
    const { container } = render(
      <SessionProvider api={createApi("mock")}>
        <MemoryRouter>
          <TurnView turn={{ ...turn, answer: { ...turn.answer!, view: undefined, summary: ["Подходящих операций: 3.", ...lines].join("\n") } }} busy={false} onChoose={nothing} onAsk={nothing} onPrefill={nothing} onBankChanged={nothing} onRetry={nothing} />
        </MemoryRouter>
      </SessionProvider>,
    );
    const rows = Array.from(container.querySelectorAll(".op7"));
    expect(rows).toHaveLength(3);
    expect(rows[0].querySelector(".op7__date")).toHaveTextContent("05.11.2026");
    expect(rows[0].querySelector(".op7__sum")).toHaveTextContent("800,00");
    expect(rows[0].querySelector(".op7__who")).toHaveTextContent("Ковалёв");
    expect(rows[0].querySelector(".visually-hidden")?.textContent?.replace(/\s/g, " ")).toContain("Аренда помещения");
  });
});
