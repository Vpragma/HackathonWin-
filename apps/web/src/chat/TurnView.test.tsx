import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import type { AgentResponse } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { shareOf, isOwnLink } from "./ReadView";
import { nextReplies, TurnView } from "./TurnView";
import type { ChatTurn } from "./useChat";

const noop = () => undefined;

function renderTurn(answer: AgentResponse) {
  const turn: ChatTurn = { key: "t1", text: "Сколько у меня денег?", askedAt: "2026-11-25T10:00:00+03:00", plan: [], steps: [], answer, phase: "done", recoverTries: 0 };
  return render(
    <SessionProvider api={createApi("mock")}>
      <MemoryRouter>
        <TurnView turn={turn} busy={false} onChoose={noop} onAsk={noop} onPrefill={noop} onBankChanged={noop} onRetry={noop} />
      </MemoryRouter>
    </SessionProvider>,
  );
}

const base: AgentResponse = { kind: "answer", trace_id: "tr", session_id: "s", summary: "Готово." };

describe("служебная подпись «собрано по шаблону» (Р-47)", () => {
  // Замечание человека 29.11.2026: «Итог собран по шаблону: в тексте модели было число без источника» —
  // служебное, под ответом ему не место. Оно остаётся в «Почему так?» и в журнале.
  it.each([[undefined], ["no_model"], ["number_mismatch"], ["model_error"]] as const)("summary_reason=%s — под ответом подписи нет", (reason) => {
    const { container } = renderTurn({ ...base, summary_source: "template", summary_reason: reason });
    expect(container.querySelector(".answer__template")).toBeNull();
    expect(container.textContent ?? "").not.toContain(t("route.summary_reasons.number_mismatch"));
    expect(container.textContent ?? "").not.toContain(t("route.summary_reasons.model_error"));
  });
});

describe("итог ответа", () => {
  it("строки «- …» — список, а не одна строка", () => {
    const { container } = renderTurn({ ...base, summary: "Доступно на счетах:\n- Расчётный счёт\n- Валютный счёт\n- Депозит" });
    const items = container.querySelectorAll(".answer__list li");
    expect(Array.from(items).map((li) => li.textContent)).toEqual(["Расчётный счёт", "Валютный счёт", "Депозит"]);
  });

  it("список «текст: - а - б - в» без переносов — тоже список", () => {
    const { container } = renderTurn({ ...base, summary: "Доступно на счетах: - Расчётный счёт - Валютный счёт - Депозит" });
    expect(container.querySelectorAll(".answer__list li")).toHaveLength(3);
  });

  it("ответ-чтение по view: подпись, главное число-ссылка, таблица с итогом", () => {
    const facts = [
      { id: "f1", label: "Итого", value: "8 114,00", raw: "8114.00", unit: "BYN", kind: "money" as const, source: "calc" as const },
      { id: "f2", label: "Поставщики", value: "5 314,00", raw: "5314.00", unit: "BYN", kind: "money" as const, source: "calc" as const },
      { id: "f3", label: "Налоги", value: "2 800,00", raw: "2800.00", unit: "BYN", kind: "money" as const, source: "calc" as const },
    ];
    renderTurn({
      ...base,
      facts,
      view: { headline_fact_id: "f1", headline_label: "Потратили за октябрь 2026", table_fact_ids: ["f2", "f3"], total_fact_id: "f1", period_text: "с 01.10.2026 по 31.10.2026" },
    });
    expect(screen.getByText("Потратили за октябрь 2026")).toBeInTheDocument();
    // Главное число и строка итога — один факт: обе цифры ведут к нему.
    expect(screen.getAllByRole("button", { name: /^Итого: 8.114,00/ })).toHaveLength(2);
    const table = screen.getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    expect(within(table).getByText("Поставщики")).toBeInTheDocument();
  });
});

describe("служебное", () => {
  it("доля полосы — целыми копейками, шагом 5 %", () => {
    expect(shareOf("5314.00", "5314.00")).toBe(100);
    expect(shareOf("2500.00", "5314.00")).toBe(45);
    expect(shareOf("0.01", "0.00")).toBe(0);
  });

  it("ссылка на файл — только свой адрес", () => {
    expect(isOwnLink("/agent/api/v1/files/x.xlsx")).toBe(true);
    expect(isOwnLink("//evil.example/x")).toBe(false);
    expect(isOwnLink("javascript:alert(1)")).toBe(false);
    expect(isOwnLink("https://evil.example/x")).toBe(false);
  });
});

describe("что спросить дальше", () => {
  const turn = (over: Partial<AgentResponse>, phase: ChatTurn["phase"] = "done", text = "Сколько у меня денег?"): ChatTurn => ({
    key: "t1",
    text,
    askedAt: "2026-11-25T10:00:00+03:00",
    plan: [],
    steps: [],
    answer: { ...base, ...over },
    phase,
    recoverTries: 0,
  });

  it("подсказки — по виду ответа; только что спрошенного среди них нет", () => {
    const pending = { document_id: "doc_57", document_number: "57", fingerprint: "fp", card_url: "/documents/doc_57", confirmation: "code" } as AgentResponse["pending_action"];
    expect(nextReplies(turn({ pending_action: pending }, "done", "Заплати Ковалёву 800"))).toContain("Что нового за день?");
    expect(nextReplies(turn({ pending_action: pending }, "done", "Что нового за день?"))).not.toContain("Что нового за день?");
    expect(nextReplies(turn({ pending_action: pending, fraud: { level: 2, signals: [], pause_s: 60 } }, "done", "Переведи на безопасный счёт"))).toContain("Позови человека");
    expect(nextReplies(turn({}))).toContain("Как мне сэкономить?");
  });

  it("пока помощник работает, задаёт вопрос или сообщает об ошибке — подсказок нет", () => {
    expect(nextReplies(turn({}, "streaming"))).toEqual([]);
    expect(nextReplies(turn({ options: [{ id: "o1", label: "Ковалёв С. М." }] as AgentResponse["options"] }))).toEqual([]);
    expect(nextReplies(turn({ error: { code: "BANK_UNAVAILABLE", what: "Банк не ответил" } as AgentResponse["error"] }))).toEqual([]);
  });
});

describe("несколько документов в одном ответе (круг проверяющих 3, А4)", () => {
  // «50 Савицкому и 100 Стройдреву»: второй документ был готов, а на экране — только первая карточка
  const card = (n: string) => ({ document_id: `doc_${n}`, document_number: n, fingerprint: "fp", card_url: `/sign/doc_${n}`, confirmation: "code" }) as NonNullable<AgentResponse["pending_action"]>;

  it("карточка — у каждого документа, по порядку", () => {
    const { container } = renderTurn({ ...base, kind: "confirmation_required", pending_action: card("57"), pending_actions: [card("57"), card("56")] });
    expect(container.querySelectorAll(".sign-card")).toHaveLength(2);
  });

  it("один документ — одна карточка, и без списка тоже", () => {
    const one = renderTurn({ ...base, kind: "confirmation_required", pending_action: card("57"), pending_actions: [card("57")] });
    expect(one.container.querySelectorAll(".sign-card")).toHaveLength(1);
    one.unmount();
    const old = renderTurn({ ...base, kind: "confirmation_required", pending_action: card("57") });
    expect(old.container.querySelectorAll(".sign-card")).toHaveLength(1);
  });
});
