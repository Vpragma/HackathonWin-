import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import type { AgentResponse } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { ChatPanel } from "./ChatPanel";
import type { ChatTurn } from "./useChat";

// Круг 2, п. 10: в карточке экономии нажал один совет — остальные посерели. Советы не исключают друг друга.

const turn = (key: string, text: string, answer?: Partial<AgentResponse>, phase: ChatTurn["phase"] = "done"): ChatTurn => ({
  key,
  text,
  askedAt: "2026-11-30T19:05:00+03:00",
  plan: [],
  steps: [],
  phase,
  recoverTries: 0,
  failure: phase === "failed" ? { kind: "send" } : undefined,
  answer: answer ? ({ kind: "answer", trace_id: key, session_id: "ses_1", summary: "Готово.", ...answer } as AgentResponse) : undefined,
});

const ADVICE = [
  ["Разобрать траты", "Разбери траты на «Топливо» за октябрь 2026: что выросло и почему"],
  ["Показать списания", "Покажи регулярные списания"],
  ["Открыть депозит", "Открой депозит на 3 000 рублей"],
] as const;

const savings = turn("a", "Как мне сэкономить?", {
  view: { items: ADVICE.map(([action_label, action_text], i) => ({ key: `i${i}`, title_text: `Находка ${i}`, kind: "year", action_label, action_text })) } as unknown as AgentResponse["view"],
});

function panel(turns: ChatTurn[], busy = false) {
  const send = vi.fn();
  render(
    <SessionProvider api={createApi("mock")}>
      <MemoryRouter>
        <ChatPanel turns={turns} busy={busy} send={send} onBankChanged={() => undefined} />
      </MemoryRouter>
    </SessionProvider>,
  );
  return send;
}

const disabled = () => ADVICE.map(([label]) => (screen.getByRole("button", { name: label }) as HTMLButtonElement).disabled);

afterEach(cleanup);

describe("советы в ответе", () => {
  it("нажатый совет неактивен, остальные можно нажать и из прошлого ответа", () => {
    const send = panel([savings, turn("b", ADVICE[0][1], { summary: "Топливо выросло." })]);
    expect(disabled()).toEqual([true, false, false]);
    fireEvent.click(screen.getByRole("button", { name: "Показать списания" }));
    expect(send).toHaveBeenCalledWith(ADVICE[1][1], undefined, undefined, undefined, ADVICE[1][0]);
  });

  it("нажали два — неактивны два; реплика не ушла — совет снова активен; другая реплика ничего не гасит", () => {
    panel([savings, turn("b", ADVICE[0][1], {}), turn("c", ADVICE[1][1].replace(" ", " "), undefined, "failed"), turn("d", ADVICE[2][1], {}), turn("e", "сколько денег", {})]);
    expect(disabled()).toEqual([true, false, true]);
  });

  it("пока помощник отвечает, не нажать ни один", () => {
    panel([savings], true);
    expect(disabled()).toEqual([true, true, true]);
  });
});
