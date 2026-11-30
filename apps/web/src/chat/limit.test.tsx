import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "../App";
import { createApi } from "../api";
import type { AgentApi } from "../api/agent";
import { ApiError } from "../api/errors";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { isTooLong, lengthOf, tooLongText } from "./limit";
import { useChat } from "./useChat";

// Длинное сообщение (круг 2 проверяющих, Б-22): 1 923 знака → «Сообщение не отправилось. Проверьте соединение» и бесконечное
// «Повторить». Теперь — правда с числами, текст остаётся у человека, предел виден заранее и один на сервере и на экране.

const LONG = "сколько у меня денег ".repeat(92).trim(); // 1 931 знак

describe("слова о длине", () => {
  it.each([
    [1923, "1 923 знака"],
    [1001, "1 001 знак"],
    [1005, "1 005 знаков"],
    [1011, "1 011 знаков"],
  ])("%d → «%s»", (n, words) => {
    expect(tooLongText("я".repeat(n), 1000).replace(/\u00a0/g, " ")).toBe(`Слишком длинно: ${words}, можно до 1 000. Сократите или разбейте на два сообщения.`);
  });

  it("смайлик — один знак: столько же насчитает сервер", () => {
    expect(lengthOf("😀а")).toBe(2);
  });

  it("длина — это 413 и отказы MESSAGE_TOO_LONG, GUEST_LENGTH; связь и пауза — нет", () => {
    expect(isTooLong(new ApiError(413, { code: "MESSAGE_TOO_LONG" as never, message: "" }))).toBe(true);
    expect(isTooLong(new ApiError(429, { code: "GUEST_LENGTH" as never, message: "" }))).toBe(true);
    expect(isTooLong(new ApiError(0, null, "network"))).toBe(false);
    expect(isTooLong(new ApiError(429, { code: "GUEST_RATE" as never, message: "" }))).toBe(false);
  });
});

describe("разговор: сервер отказал из-за длины", () => {
  it.each([new ApiError(413, { code: "MESSAGE_TOO_LONG" as never, message: "Сообщение слишком длинное" }), new ApiError(429, { code: "GUEST_LENGTH" as never, message: "" })])(
    "правда с числами, без «Повторить»: %s",
    async (err) => {
      const agent = { streamChat: vi.fn().mockRejectedValue(err) } as unknown as AgentApi;
      const { result } = renderHook(() => useChat({ agent, accessToken: "A", onUnauthorized: vi.fn(), recoverDelaysMs: [], storage: sessionStorage, maxMessage: 1000 }));
      await act(() => result.current.send(LONG));
      expect(result.current.turns[0]).toMatchObject({ phase: "failed", text: LONG, failure: { kind: "long", text: tooLongText(LONG, 1000) } });
      expect(agent.streamChat).toHaveBeenCalledTimes(1);
    },
  );

  it("следующее сообщение убирает неудачное: на экране его второй раз нет", async () => {
    const streamChat = vi.fn().mockRejectedValueOnce(new ApiError(413, null)).mockImplementation(async (_t, _r, on) => {
      on({ type: "answer", data: { kind: "answer", trace_id: "tr_1", session_id: "ses_1", summary: "Готово" } });
      return { closed: true };
    });
    const { result } = renderHook(() => useChat({ agent: { streamChat } as unknown as AgentApi, accessToken: "A", onUnauthorized: vi.fn(), recoverDelaysMs: [], storage: sessionStorage }));
    await act(() => result.current.send(LONG));
    await act(() => result.current.send("коротко"));
    expect(result.current.turns.map((x) => x.text)).toEqual(["коротко"]);
    sessionStorage.clear();
  });
});

describe("поле ввода", () => {
  beforeEach(() => sessionStorage.clear());
  afterEach(() => sessionStorage.clear());

  async function open(path: string, limit = 1000) {
    const api = createApi("mock");
    sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
    const stream = vi.fn(api.agent.streamChat);
    const real = api.agent;
    const over: Partial<AgentApi> = { assistantMode: async () => ({ rules_only: false, note: null, max_message: limit }), streamChat: stream };
    api.agent = new Proxy(real, { get: (target, prop) => over[prop as keyof AgentApi] ?? Reflect.get(target, prop) });
    render(
      <SessionProvider api={api}>
        <MemoryRouter initialEntries={[path]}>
          <AppRoutes />
        </MemoryRouter>
      </SessionProvider>,
    );
    return stream;
  }

  it.each([
    ["/", "chat.input_label"],
    ["/statement", "actions.ask_assistant"],
  ] as const)("«%s»: длиннее предела — не уходит, текст на месте, сказано, что сделать", async (path, label) => {
    const user = userEvent.setup();
    const stream = await open(path);
    const field = await screen.findByLabelText(t(label));
    await user.click(field);
    await user.paste(LONG);
    expect(await screen.findByText(tooLongText(LONG, 1000).replace(/\u00a0/g, " "))).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t("chat.send") })).toBeDisabled();
    await user.keyboard("{Enter}");
    expect(stream).not.toHaveBeenCalled();
    expect(field).toHaveValue(LONG);
    await user.clear(field);
    await user.paste("сколько денег");
    expect(screen.queryByText(/Слишком длинно/)).not.toBeInTheDocument();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(stream).toHaveBeenCalledTimes(1));
  });

  it("заранее видно, сколько набрано из скольких; в начале счётчика нет", async () => {
    const user = userEvent.setup();
    await open("/", 100);
    const field = await screen.findByLabelText(t("chat.input_label"));
    await user.click(field);
    await user.paste("я".repeat(70));
    expect(screen.queryByText(t("chat.chars.of", { count: "70", limit: "100" }))).not.toBeInTheDocument();
    await user.paste("я".repeat(15));
    expect(await screen.findByText(t("chat.chars.of", { count: "85", limit: "100" }))).toBeInTheDocument();
  });
});
