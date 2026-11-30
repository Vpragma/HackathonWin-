import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import type { AgentResponse, Option } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { ChatPanel } from "./ChatPanel";
import { replyTo, usedButtons } from "./replyTo";
import type { ChatTurn } from "./useChat";

// Живые проверяющие, 30.11: «Напишу сам» — «жму, ничего не происходит»; «Уточню запрос» — «спамит чат». Кнопка с курсором
// ничего не отправляет, над полем видно, на что ответит набранное, и ответ уходит на тот же вопрос.

const option = (id: string, label: string, action = id): Option => ({ id, label, hint: null, payload: { action } });
const turn = (key: string, text: string, answer?: Partial<AgentResponse>, optionId?: string): ChatTurn => ({
  key, text, optionId, askedAt: "2026-11-30T19:05:00+03:00", plan: [], steps: [], phase: "done", recoverTries: 0,
  answer: answer ? ({ kind: "answer", trace_id: key, session_id: "ses_1", summary: "Готово.", ...answer } as AgentResponse) : undefined,
});
const notFound = [option("show_all", "Показать список"), option("rephrase", "Уточню запрос")];
const failed = (key: string, next = notFound): ChatTurn =>
  turn(key, "заплати иванову 200", { kind: "error", summary: "", error: { code: "NOT_FOUND", what: "Не нашёл контрагента по запросу «иванову».", why: "", done: [], next, next_text: null, field: null } });

function panel(turns: ChatTurn[], send = vi.fn()) {
  const view = (list: ChatTurn[]) => (
    <SessionProvider api={createApi("mock")}>
      <MemoryRouter>
        <ChatPanel turns={list} busy={false} send={send} onBankChanged={() => undefined} />
      </MemoryRouter>
    </SessionProvider>
  );
  const r = render(view(turns));
  return { send, again: (list: ChatTurn[]) => r.rerender(view(list)) };
}

const input = () => screen.getByLabelText(t("chat.input_label"));
const hint = () => document.querySelector(".reply-to");

afterEach(cleanup);

describe("кнопки, которые ничего не отправляют", () => {
  it("«Уточню запрос»: курсор и подсказка, набранное уходит с номером кнопки", async () => {
    const { send } = panel([failed("a")]);
    fireEvent.click(screen.getByRole("button", { name: "Уточню запрос" }));
    expect(send).not.toHaveBeenCalled();
    await vi.waitFor(() => expect(document.activeElement).toBe(input()));
    expect(hint()?.textContent).toContain(t("chat.reply.rephrase"));
    fireEvent.change(input(), { target: { value: "ковалёву" } });
    fireEvent.submit(input().closest("form") as HTMLFormElement);
    expect(send).toHaveBeenCalledWith("ковалёву", "rephrase", undefined, false);
    expect(hint()).toBeNull();
  });

  it("«Напишу сам»: подсказка называет вопрос, ответ уходит просто словами — вопрос помнит сервис", () => {
    const options = [option("o1", "ИП Ковалёв", ""), option("other", "Напишу сам", "other")];
    const { send } = panel([turn("a", "заплати 300", { kind: "clarification", summary: "Кому платим?", options })]);
    fireEvent.click(screen.getByRole("button", { name: "Напишу сам" }));
    expect(send).not.toHaveBeenCalled();
    expect(hint()?.textContent).toContain("Кому платим?");
    fireEvent.change(input(), { target: { value: "савицкому" } });
    fireEvent.submit(input().closest("form") as HTMLFormElement);
    expect(send).toHaveBeenCalledWith("савицкому", undefined, undefined, false);
  });

  it("набранное до нажатия не стирается; от вопроса можно отказаться; другая реплика снимает подсказку", () => {
    const { send, again } = panel([failed("a")]);
    fireEvent.change(input(), { target: { value: "начал писать" } });
    fireEvent.click(screen.getByRole("button", { name: "Уточню запрос" }));
    expect(input()).toHaveProperty("value", "начал писать");
    fireEvent.click(screen.getByRole("button", { name: t("chat.reply.clear") }));
    expect(hint()).toBeNull();
    fireEvent.submit(input().closest("form") as HTMLFormElement);
    expect(send).toHaveBeenCalledWith("начал писать", undefined, undefined, false);
    fireEvent.click(screen.getByRole("button", { name: "Уточню запрос" }));
    expect(hint()).not.toBeNull();
    again([failed("a"), turn("b", "сколько денег", {})]);
    expect(hint()).toBeNull();
  });

  it("каждая такая кнопка узнаётся, остальные отправляются", () => {
    for (const id of ["rephrase", "edit_requisites", "new_payment"]) {
      const o = option(id, "Кнопка");
      expect(replyTo(o, [failed("a", [o])])).toMatchObject({ optionId: id });
    }
    for (const action of ["write", "other", "restart"]) {
      const o = option("x", "Кнопка", action);
      const reply = replyTo(o, [turn("a", "x", { kind: "clarification", summary: "Вопрос?", options: [o] })]);
      expect(reply?.question).toBeTruthy();
      expect(reply?.optionId).toBeUndefined();
    }
    for (const id of ["show_all", "other_account", "cancel", "reduce_amount", "operator", "retry", "check_status", "open_card", "o1"]) {
      const o = option(id, "Кнопка");
      expect(replyTo(o, [failed("a", [o])])).toBeNull();
    }
  });
});

// Круг 2 проверяющих, Б, мелкие: «Начать заново» → «Жду ответ: Новое дело одной фразой» — это не вопрос, отвечать не на что.
describe("что стоит над полем", () => {
  it.each([
    ["restart", "Начать заново", `${t("chat.reply.write")} ${t("chat.reply.restart")}`],
    ["other", "Напишу сам", `${t("chat.reply.label")} Кому платим?`],
  ])("%s: «%s»", (action, label, words) => {
    panel([turn("a", "заплати", { kind: "clarification", summary: "Кому платим?", options: [option("x", label, action)] })]);
    fireEvent.click(screen.getByRole("button", { name: label }));
    expect(hint()?.querySelector(".reply-to__text")?.textContent).toBe(words);
  });

  it("под ошибкой — что написать, а не «жду ответ»", () => {
    panel([failed("a")]);
    fireEvent.click(screen.getByRole("button", { name: "Уточню запрос" }));
    expect(hint()?.querySelector(".reply-to__text")?.textContent).toBe(`${t("chat.reply.write")} ${t("chat.reply.rephrase")}`);
  });
});

describe("повторное нажатие ничего не дублирует", () => {
  it("нажатая кнопка под ошибкой неактивна, соседние — нет", () => {
    panel([failed("a"), turn("b", "Показать список", { kind: "clarification", summary: "Кого выбрать?", options: [option("o1", "ИП Ковалёв", "")] }, "show_all")]);
    expect(screen.getByRole("button", { name: "Показать список" })).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "Уточню запрос" })).toHaveProperty("disabled", false);
  });

  it("не ушло — кнопка снова активна; у новой ошибки своя кнопка; «Проверить статус» нажимают сколько угодно", () => {
    const lost: ChatTurn = { ...turn("b", "Показать список", undefined, "show_all"), phase: "failed", failure: { kind: "send" } };
    expect([...usedButtons([failed("a"), lost], 0)]).toEqual([]);
    const second = failed("b");
    second.optionId = "show_all";
    const third = turn("c", "Показать список", {}, "show_all");
    expect([...usedButtons([failed("a"), second, third], 0)]).toEqual(["show_all"]);
    expect([...usedButtons([failed("a"), second, third], 1)]).toEqual(["show_all"]);
    const status = [option("check_status", "Проверить статус")];
    expect([...usedButtons([failed("a", status), turn("b", "Проверить статус", {}, "check_status")], 0)]).toEqual([]);
  });
});
