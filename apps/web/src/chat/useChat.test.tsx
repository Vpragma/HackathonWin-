import { describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { AgentApi, ChatStreamEvent } from "../api/agent";
import { ApiError } from "../api/errors";
import type { AgentResponse } from "../contracts/agent_response";
import { useChat } from "./useChat";

const answer: AgentResponse = {
  kind: "answer",
  trace_id: "tr_1",
  session_id: "ses_1",
  summary: "Готово",
  summary_parts: [{ text: "Готово" }],
};

function stubAgent(over: Partial<AgentApi>): AgentApi {
  const unused = () => Promise.reject(new Error("не нужен в этом тесте"));
  return {
    streamChat: unused,
    getTurn: unused,
    getSession: unused,
    getDocumentChecks: unused,
    confirmCode: unused,
    confirmSign: unused,
    confirmStatus: unused,
    ...over,
  } as AgentApi;
}

const stateEvent: ChatStreamEvent = { type: "state", data: { state: "planning", trace_id: "tr_1", session_id: "ses_1", turn: 1 } };

function setup(agent: AgentApi) {
  return renderHook(() =>
    useChat({ agent, accessToken: "A", onUnauthorized: vi.fn(), recoverDelaysMs: [1, 1, 1], storage: sessionStorage }),
  );
}

describe("чат: поток и обрыв", () => {
  it("поток закрылся без ответа — итог спрашивается по trace_id, реплика повторно не отправляется", async () => {
    const streamChat = vi.fn(async (_t: string, _r: unknown, onEvent: (e: ChatStreamEvent) => void) => {
      onEvent(stateEvent);
      onEvent({ type: "plan", data: { plan: [{ id: "p1", title: "Счета", status: "pending" }] } });
      return { closed: true };
    });
    const getTurn = vi.fn().mockResolvedValueOnce(null).mockResolvedValueOnce(answer);
    const { result } = setup(stubAgent({ streamChat, getTurn }));

    await act(() => result.current.send("Сколько у меня денег?"));

    await waitFor(() => expect(result.current.turns[0].phase).toBe("done"));
    expect(streamChat).toHaveBeenCalledTimes(1);
    expect(getTurn).toHaveBeenCalledTimes(2);
    expect(getTurn).toHaveBeenCalledWith("A", "tr_1");
    expect(result.current.turns[0].answer?.summary).toBe("Готово");
    expect(result.current.turns[0].plan).toHaveLength(1);
  });

  it("обрыв сети посреди потока — тоже без повторной отправки", async () => {
    const streamChat = vi.fn(async (_t: string, _r: unknown, onEvent: (e: ChatStreamEvent) => void) => {
      onEvent(stateEvent);
      throw new TypeError("network error");
    });
    const getTurn = vi.fn().mockResolvedValue(answer);
    const { result } = setup(stubAgent({ streamChat, getTurn }));
    await act(() => result.current.send("Заплати Ковалёву 800 за аренду"));
    await waitFor(() => expect(result.current.turns[0].phase).toBe("done"));
    expect(streamChat).toHaveBeenCalledTimes(1);
  });

  it("помощник так и не ответил — честное «не удалось узнать», а не повтор", async () => {
    const streamChat = vi.fn(async (_t: string, _r: unknown, onEvent: (e: ChatStreamEvent) => void) => {
      onEvent(stateEvent);
      return { closed: true };
    });
    const getTurn = vi.fn().mockResolvedValue(null);
    const { result } = setup(stubAgent({ streamChat, getTurn }));
    await act(() => result.current.send("Сколько у меня денег?"));
    await waitFor(() => expect(result.current.turns[0].phase).toBe("lost"));
    expect(streamChat).toHaveBeenCalledTimes(1);
    expect(getTurn).toHaveBeenCalledTimes(4);
  });

  it("сообщение не ушло (нет trace_id) — ошибка отправки, человек повторяет сам", async () => {
    const streamChat = vi.fn().mockRejectedValue(new ApiError(0, null, "network"));
    const getTurn = vi.fn();
    const { result } = setup(stubAgent({ streamChat, getTurn }));
    await act(() => result.current.send("Сколько у меня денег?"));
    expect(result.current.turns[0]).toMatchObject({ phase: "failed", failure: { kind: "send" } });
    expect(getTurn).not.toHaveBeenCalled();
  });

  it("пока идёт реплика, вторая не уходит", async () => {
    let release: () => void = () => undefined;
    const streamChat = vi.fn(
      (_t: string, _r: unknown, onEvent: (e: ChatStreamEvent) => void) =>
        new Promise<{ closed: boolean }>((resolve) => {
          onEvent({ type: "answer", data: answer });
          release = () => resolve({ closed: true });
        }),
    );
    const { result } = setup(stubAgent({ streamChat }));
    let first: Promise<void> = Promise.resolve();
    act(() => {
      first = result.current.send("раз");
      void result.current.send("два");
    });
    await act(async () => {
      release();
      await first;
    });
    expect(streamChat).toHaveBeenCalledTimes(1);
  });

  it("истёкший пропуск — выход на экран входа", async () => {
    const onUnauthorized = vi.fn();
    const streamChat = vi.fn().mockRejectedValue(new ApiError(401, { code: "UNAUTHORIZED" as never, message: "" }));
    const { result } = renderHook(() =>
      useChat({ agent: stubAgent({ streamChat }), accessToken: "A", onUnauthorized, recoverDelaysMs: [], storage: sessionStorage }),
    );
    await act(() => result.current.send("Сколько у меня денег?"));
    expect(onUnauthorized).toHaveBeenCalled();
  });
});

describe("чат: файл счёта (docs/14, 9.1)", () => {
  it("файл сначала ложится в разговор, затем уходит реплика с его номером; без слов — тоже можно", async () => {
    const order: string[] = [];
    const uploadAttachment = vi.fn(async () => {
      order.push("upload");
      return { attachment_id: "att_0000000000000001", session_id: "ses_9", name: "счёт.pdf", size: 1200, kind: "pdf" as const };
    });
    const streamChat = vi.fn(async (_t: string, _r: unknown, onEvent: (e: ChatStreamEvent) => void) => {
      order.push("chat");
      onEvent({ type: "answer", data: answer });
      return { closed: true };
    });
    const { result } = setup(stubAgent({ streamChat, uploadAttachment }));
    const file = new File(["%PDF-1.4"], "счёт.pdf", { type: "application/pdf" });

    await act(() => result.current.send("", undefined, file));

    expect(order).toEqual(["upload", "chat"]);
    expect(uploadAttachment).toHaveBeenCalledWith("A", file, null);
    expect(streamChat.mock.calls[0][1]).toMatchObject({ message: "", session_id: "ses_9", attachment_id: "att_0000000000000001" });
    expect(result.current.turns[0].file).toEqual({ name: "счёт.pdf", size: file.size, type: "application/pdf" });
  });

  it("файл не приняли (таблица гостя, макросы, размер) — причина словами сервиса, реплика без файла не уходит", async () => {
    const refusal = { code: "GUEST_FILE_KIND", what: "Таблицу гость приложить не может.", next_text: "Приложите счёт в PDF или фото." };
    const uploadAttachment = vi.fn(async () => {
      throw new ApiError(415, refusal as never, "Unsupported Media Type");
    });
    const streamChat = vi.fn();
    const { result } = setup(stubAgent({ streamChat, uploadAttachment }));
    await act(() => result.current.send("оплати", undefined, new File(["a;b"], "ведомость.csv", { type: "text/csv" })));
    expect(streamChat).not.toHaveBeenCalled();
    expect(result.current.turns[0]).toMatchObject({ phase: "failed", failure: { kind: "refused", text: "Таблицу гость приложить не может. Приложите счёт в PDF или фото." } });
    expect(result.current.busy).toBe(false);
  });

  it("сбой без объяснения — прежняя строка «не отправилось» и «Повторить»", async () => {
    for (const err of [new ApiError(0, null, "network"), new ApiError(500, { what: "x" } as never), new ApiError(413, null, "Payload Too Large")]) {
      const uploadAttachment = vi.fn(async () => {
        throw err;
      });
      const { result, unmount } = setup(stubAgent({ uploadAttachment }));
      await act(() => result.current.send("оплати", undefined, new File(["x"], "счёт.pdf", { type: "application/pdf" })));
      expect(result.current.turns.at(-1)).toMatchObject({ phase: "failed", failure: { kind: "send" } });
      unmount();
    }
  });
});

describe("чат: прошлые разговоры этой вкладки", () => {
  it("«Новый разговор» откладывает текущий в «Недавние»; к нему можно вернуться, и реплика уходит в него же", async () => {
    let n = 0;
    const streamChat = vi.fn(async (_t: string, r: { session_id?: string | null }, onEvent: (e: ChatStreamEvent) => void) => {
      const id = r.session_id ?? `ses_${++n}`;
      onEvent({ type: "answer", data: { ...answer, session_id: id } });
      return { closed: true };
    });
    const { result } = setup(stubAgent({ streamChat: streamChat as unknown as AgentApi["streamChat"] }));

    await act(() => result.current.send("Сколько у меня денег?"));
    act(() => result.current.newDialog());
    expect(result.current.turns).toHaveLength(0);
    expect(result.current.past.map((d) => d.title)).toEqual(["Сколько у меня денег?"]);

    await act(() => result.current.send("Найди платёж"));
    act(() => result.current.openDialog("ses_1"));
    expect(result.current.turns.map((x) => x.text)).toEqual(["Сколько у меня денег?"]);
    expect(result.current.past.map((d) => d.title)).toEqual(["Найди платёж"]);

    await act(() => result.current.send("А на валютном?"));
    expect(streamChat.mock.calls.at(-1)?.[1]).toMatchObject({ message: "А на валютном?", session_id: "ses_1" });
    sessionStorage.clear();
  });

  it("пустой разговор в «Недавние» не попадает", () => {
    const { result } = setup(stubAgent({}));
    act(() => result.current.newDialog());
    expect(result.current.past).toEqual([]);
  });
});
