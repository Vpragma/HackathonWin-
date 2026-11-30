import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { AgentApi } from "../api/agent";
import type { AgentResponse } from "../contracts/agent_response";
import { useChat } from "./useChat";

// Прогон сайта 30.11: после перезагрузки «Новый разговор» нажали раньше, чем пришла история, и она вернула старый разговор.

const KEY = "hw.chat.session.v1";
const old: AgentResponse = { kind: "answer", trace_id: "tr_old", session_id: "ses_1", summary: "Остаток 4 870,40 BYN." };

function chat() {
  let arrive: (value: unknown) => void = () => undefined;
  const history = new Promise((resolve) => {
    arrive = resolve;
  });
  const agent = {
    getSession: vi.fn(() => history),
    getTurn: vi.fn(async () => null),
    streamChat: vi.fn(async (_token: string, _req: unknown, onEvent: (e: unknown) => void) => {
      onEvent({ type: "answer", data: { ...old, trace_id: "tr_new", session_id: "ses_1", summary: "Готово." } });
    }),
  } as unknown as AgentApi;
  const r = renderHook(() => useChat({ agent, accessToken: "t", onUnauthorized: () => undefined, recoverDelaysMs: [] }));
  const restore = () =>
    act(async () => {
      arrive({ session_id: "ses_1", turns: [{ turn: 1, created_at: "2026-11-30T10:00:00+03:00", user_message: "остаток", trace_id: "tr_old", response: old }] });
      await history;
    });
  return { r, restore };
}

beforeEach(() => {
  sessionStorage.clear();
  sessionStorage.setItem(KEY, "ses_1");
});

describe("история разговора приходит позже человека", () => {
  it("обычно — прошлые реплики на экране", async () => {
    const { r, restore } = chat();
    await restore();
    await waitFor(() => expect(r.result.current.turns).toHaveLength(1));
  });

  it("успели написать — своя реплика остаётся под историей", async () => {
    const { r, restore } = chat();
    await act(async () => {
      await r.result.current.send("сколько денег");
    });
    await restore();
    await waitFor(() => expect(r.result.current.turns).toHaveLength(2));
    expect(r.result.current.turns.map((x) => x.text)).toEqual(["остаток", "сколько денег"]);
  });

  it("начали новый разговор — старый не возвращается", async () => {
    const { r, restore } = chat();
    act(() => r.result.current.newDialog());
    await restore();
    expect(r.result.current.turns).toEqual([]);
    expect(sessionStorage.getItem(KEY)).toBeNull();
  });
});
