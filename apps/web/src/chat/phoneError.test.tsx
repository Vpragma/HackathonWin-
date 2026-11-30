import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import type { AgentResponse, Option } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { ChatPanel } from "./ChatPanel";
import type { ChatTurn } from "./useChat";

// На телефоне карточка ошибки своя — короткая. Кнопки в ней обязаны вести себя так же, как на компьютере (А1 круга
// проверяющих): второе нажатие ничего не дублирует, «Уточню запрос» ничего не шлёт. Слияние веток это чуть не потеряло.

const option = (id: string, label: string): Option => ({ id, label, hint: null, payload: { action: id } });
const turn = (key: string, text: string, answer?: Partial<AgentResponse>, optionId?: string): ChatTurn => ({
  key, text, optionId, askedAt: "2026-11-30T19:05:00+03:00", plan: [], steps: [], phase: "done", recoverTries: 0,
  answer: answer ? ({ kind: "answer", trace_id: key, session_id: "ses_1", summary: "Готово.", ...answer } as AgentResponse) : undefined,
});
const failed = turn("a", "заплати иванову 200", {
  kind: "error",
  summary: "",
  error: {
    // «не нашёл» на всех экранах — одна-две строки (plain-error); короткая телефонная карточка — у остальных ошибок
    code: "INSUFFICIENT_FUNDS", what: "Не нашёл контрагента по запросу «иванову».", why: "В справочнике такого нет.", done: ["Платёж не создан."],
    next: [option("show_all", "Показать список"), option("rephrase", "Уточню запрос")], next_text: "Можно уточнить имя.", field: null,
  },
});

function panel(turns: ChatTurn[]) {
  const send = vi.fn();
  render(
    <SessionProvider api={createApi("mock")}>
      <MemoryRouter>
        <ChatPanel turns={turns} busy={false} send={send} onBankChanged={() => undefined} />
      </MemoryRouter>
    </SessionProvider>,
  );
  return send;
}

beforeEach(() => {
  vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener: () => undefined, removeEventListener: () => undefined }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("карточка ошибки на телефоне", () => {
  it("короткая: что случилось и что с деньгами; причина и советы — листом снизу", () => {
    panel([failed]);
    const block = document.querySelector(".error-block") as HTMLElement;
    expect(block.textContent).toContain("Не нашёл контрагента");
    expect(block.textContent).toContain("Платёж не создан.");
    expect(block.textContent).not.toContain("В справочнике такого нет.");
    fireEvent.click(screen.getByRole("button", { name: t("v6.error_why") }));
    const sheet = screen.getByRole("dialog");
    expect(sheet.textContent).toContain("В справочнике такого нет.");
    expect(sheet.textContent).toContain("Можно уточнить имя.");
  });

  it("нажатая кнопка второй раз не отправляется", () => {
    const send = panel([failed, turn("b", "Показать список", {}, "show_all")]);
    const used = screen.getByRole("button", { name: "Показать список" });
    expect(used).toBeDisabled();
    fireEvent.click(used);
    expect(send).not.toHaveBeenCalled();
  });

  it("«Уточню запрос» ничего не шлёт: курсор в поле и подсказка, о чём спросили", async () => {
    const send = panel([failed]);
    fireEvent.click(screen.getByRole("button", { name: "Уточню запрос" }));
    expect(send).not.toHaveBeenCalled();
    await vi.waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText(t("chat.input_label"))));
    expect(document.querySelector(".reply-to")?.textContent).toContain(t("chat.reply.rephrase"));
  });
});
