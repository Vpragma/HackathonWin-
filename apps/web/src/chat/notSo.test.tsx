import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import type { AgentResponse } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { ChatPanel } from "./ChatPanel";
import type { ChatTurn } from "./useChat";

// «Почему так?» → «Не так» (хвалило пробное жюри): у каждого допущения своя кнопка, начало фразы встаёт в поле и ничего не уходит.
// На телефоне объяснение — листом: после нажатия лист закрыт, иначе начатой фразы человек не видит.

const ASSUMED = [
  { kind: "account", text: "Счёт списания — Расчётный счёт BYN." },
  { kind: "period", text: "«в прошлом месяце» понял как ноябрь." },
];
const turn = (assumptions: typeof ASSUMED): ChatTurn => ({
  key: "a", text: "сколько пришло за прошлый месяц", askedAt: "2026-12-01T10:00:00+03:00", plan: [], steps: [], phase: "done", recoverTries: 0,
  answer: { kind: "answer", trace_id: "tr_1", session_id: "ses_1", facts: [], summary: "Пришло 100,00 BYN.", assumptions } as unknown as AgentResponse,
});

function open(narrow: boolean, assumptions = ASSUMED) {
  vi.stubGlobal("matchMedia", () => ({ matches: narrow, addEventListener: () => undefined, removeEventListener: () => undefined }));
  const send = vi.fn();
  render(
    <SessionProvider api={createApi("mock")}>
      <MemoryRouter>
        <ChatPanel turns={[turn(assumptions)]} busy={false} send={send} onBankChanged={() => undefined} />
      </MemoryRouter>
    </SessionProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: t("why.title") }));
  return { send, details: document.querySelector(".why-details") as HTMLElement };
}

const field = () => screen.getByRole("textbox", { name: t("chat.input_label") }) as HTMLTextAreaElement;

beforeEach(() => sessionStorage.clear());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("«Не так» у допущения", () => {
  it.each([
    ["компьютер", false, [t("why.not_so"), t("why.not_so")]],
    ["телефон", true, [t("v6.other_account"), t("why.not_so")]],
  ] as const)("%s: кнопка у каждого допущения", (_where, narrow, names) => {
    const { details } = open(narrow);
    const items = within(details).getAllByRole("listitem");
    expect(items.map((li) => within(li).getByRole("button").textContent)).toEqual(names);
  });

  it.each([["компьютер", false], ["телефон", true]] as const)("%s: начало фразы — в поле, курсор в нём, ничего не отправлено", async (_where, narrow) => {
    const { send, details } = open(narrow);
    fireEvent.click(within(within(details).getAllByRole("listitem")[1]).getByRole("button"));
    expect(field().value).toBe(t("why.not_so_prefill", { text: ASSUMED[1].text }));
    expect(send).not.toHaveBeenCalled();
    await waitFor(() => expect(field()).toHaveFocus());
  });

  it("телефон: лист закрыт — начатую фразу видно", () => {
    const { details } = open(true);
    fireEvent.click(within(within(details).getAllByRole("listitem")[0]).getByRole("button"));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("допущений не было — спорить не о чем: сказано словами, кнопки нет", () => {
    const { details } = open(false, []);
    expect(details).toHaveTextContent(t("why.no_assumptions"));
    expect(within(details).queryByRole("button", { name: t("why.not_so") })).toBeNull();
  });
});
