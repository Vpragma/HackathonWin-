import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import type { AgentApi, ChatStreamEvent } from "../api/agent";
import { ApiError } from "../api/errors";
import type { AgentResponse } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { ChatPanel } from "./ChatPanel";
import { TurnView } from "./TurnView";
import { NOT_SENT, useChat, type ChatTurn } from "./useChat";

// Круг 4 живых проверяющих: реплика, посланная во время «Работаю», пропадала без следа; первый нажим по варианту не
// срабатывал; «банк не отвечает» выглядел как «нет связи»; перезагрузка страницы теряла сказанное.

const KEY = "hw.chat.session.v1";
const answer: AgentResponse = { kind: "answer", trace_id: "tr_1", session_id: "ses_1", summary: "Готово", summary_parts: [{ text: "Готово" }] };
type Emit = (e: ChatStreamEvent) => void;

function gate() {
  let open: () => void = () => undefined;
  const wait = new Promise<void>((resolve) => {
    open = resolve;
  });
  return { wait, open };
}

function chat(over: Partial<AgentApi>) {
  const agent = { getTurn: vi.fn(async () => null), getSession: vi.fn(async () => ({ session_id: "ses_1", turns: [] })), ...over } as unknown as AgentApi;
  return renderHook(() => useChat({ agent, accessToken: "A", onUnauthorized: () => undefined, recoverDelaysMs: [1, 1] }));
}

beforeEach(() => sessionStorage.clear());

describe("реплика во время «Работаю»", () => {
  it("не принята — так и сказано, лента прежняя", async () => {
    const g = gate();
    const streamChat = vi.fn(async (_a: string, _r: unknown, emit: Emit) => {
      await g.wait;
      emit({ type: "answer", data: answer });
      return { closed: true };
    });
    const { result } = chat({ streamChat });
    let first: unknown;
    act(() => {
      first = result.current.send("остаток");
    });
    expect(first).not.toBe(NOT_SENT);
    expect(result.current.send("50,00 BYN")).toBe(NOT_SENT);
    expect(result.current.send("Вариант", "opt_1")).toBe(NOT_SENT);
    expect(streamChat).toHaveBeenCalledTimes(1);
    await act(async () => g.open());
    expect(result.current.turns.map((x) => x.text)).toEqual(["остаток"]);
  });

  it("история с незаконченным ходом держит разговор занятым", async () => {
    sessionStorage.setItem(KEY, "ses_1");
    const g = gate();
    const getSession = vi.fn(async () => ({ session_id: "ses_1", turns: [{ turn: 1, created_at: "2026-11-30T10:00:00+03:00", user_message: "заплати", trace_id: "tr_9", response: null }] }));
    const getTurn = vi.fn(async () => {
      await g.wait;
      return { ...answer, trace_id: "tr_9" };
    });
    const { result } = chat({ getSession, getTurn } as unknown as Partial<AgentApi>);
    await waitFor(() => expect(result.current.turns).toHaveLength(1));
    expect(result.current.busy).toBe(true);
    expect(result.current.send("50,00 BYN")).toBe(NOT_SENT);
    await act(async () => g.open());
    await waitFor(() => expect(result.current.busy).toBe(false));
  });

  it("прошлый разговор открыт, история ещё идёт: написанное под ней не стирается", async () => {
    const g = gate();
    const getSession = vi.fn(async () => {
      await g.wait;
      return { session_id: "ses_2", turns: [{ turn: 1, created_at: "2026-11-30T10:00:00+03:00", user_message: "старое", trace_id: "tr_0", response: { ...answer, trace_id: "tr_0" } }] };
    });
    const streamChat = vi.fn(async (_a: string, _r: unknown, emit: Emit) => {
      emit({ type: "answer", data: { ...answer, session_id: "ses_2" } });
      return { closed: true };
    });
    const { result } = chat({ getSession, streamChat } as unknown as Partial<AgentApi>);
    act(() => result.current.openDialog("ses_2"));
    await act(async () => void (await result.current.send("50,00 BYN")));
    await act(async () => g.open());
    await waitFor(() => expect(result.current.turns.map((x) => x.text)).toEqual(["старое", "50,00 BYN"]));
  });

  it("поле: Enter и кнопка ничего не стирают, пока идёт ответ и пока реплика не принята", async () => {
    const api = createApi("mock");
    sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
    const send = vi.fn(() => NOT_SENT);
    const turn: ChatTurn = { key: "t1", text: "остаток", askedAt: "2026-11-30T10:00:00+03:00", plan: [], steps: [], phase: "streaming", recoverTries: 0 };
    const view = (busy: boolean) => (
      <SessionProvider api={api}>
        <MemoryRouter>
          <ChatPanel turns={[turn]} busy={busy} send={send} onBankChanged={() => undefined} />
        </MemoryRouter>
      </SessionProvider>
    );
    const { rerender } = render(view(true));
    const field = screen.getByLabelText(t("chat.input_label"));
    fireEvent.change(field, { target: { value: "50,00 BYN" } });
    fireEvent.keyDown(field, { key: "Enter" });
    expect(screen.getByRole("button", { name: t("chat.send") })).toBeDisabled();
    expect(send).not.toHaveBeenCalled();
    expect(field).toHaveValue("50,00 BYN");
    // разговор занят, а экран об этом ещё не знает: отправка отказала — текст остался
    rerender(view(false));
    fireEvent.keyDown(field, { key: "Enter" });
    fireEvent.click(screen.getByRole("button", { name: t("chat.send") }));
    expect(send).toHaveBeenCalled();
    expect(field).toHaveValue("50,00 BYN");
  });
});

describe("вариант ответа", () => {
  it("ответ на экране — кнопки живые сразу, хотя соединение ещё не закрыто; прошлый ход следующий не отпускает", async () => {
    const first = gate();
    const second = gate();
    let call = 0;
    const streamChat = vi.fn(async (_a: string, _r: unknown, emit: Emit) => {
      call += 1;
      if (call === 1) {
        emit({ type: "answer", data: answer });
        await first.wait;
      } else {
        await second.wait;
        emit({ type: "answer", data: { ...answer, trace_id: "tr_2" } });
      }
      return { closed: true };
    });
    const { result } = chat({ streamChat });
    await act(async () => void result.current.send("налоги"));
    expect(result.current.busy).toBe(false);
    await act(async () => void result.current.send("Подоходный налог", "opt_1"));
    expect(streamChat).toHaveBeenCalledTimes(2);
    expect(result.current.busy).toBe(true);
    await act(async () => first.open()); // первое соединение закрылось, второй ход ещё идёт
    expect(result.current.busy).toBe(true);
    await act(async () => second.open());
    expect(result.current.busy).toBe(false);
  });

  it("первый же нажим по надписи выбирает вариант, во время ответа кнопка неактивна", () => {
    const label = "Подоходный налог с зарплаты работников за ноябрь 2026: 325,00 BYN, срок 07.12.2026";
    const asked: ChatTurn = {
      key: "t1", text: "заплати налог", askedAt: "2026-11-30T10:00:00+03:00", plan: [], steps: [], phase: "done", recoverTries: 0,
      answer: { ...answer, kind: "clarification", summary: "Какой обязательный платёж оплатить?", options: [{ id: "o1", label }] } as AgentResponse,
    };
    const choose = vi.fn();
    const noop = () => undefined;
    const view = (busy: boolean) => (
      <SessionProvider api={createApi("mock")}>
        <MemoryRouter>
          <TurnView turn={asked} busy={busy} onChoose={choose} onAsk={noop} onPrefill={noop} onBankChanged={noop} onRetry={noop} />
        </MemoryRouter>
      </SessionProvider>
    );
    const { rerender } = render(view(true));
    fireEvent.click(screen.getByText(label));
    expect(choose).not.toHaveBeenCalled();
    expect(screen.getByText(label).closest("button")).toBeDisabled();
    rerender(view(false));
    fireEvent.click(screen.getByText(label));
    expect(choose).toHaveBeenCalledTimes(1);
  });
});

describe("банк не отвечает — не «нет связи»", () => {
  const fail = async (err: ApiError) => {
    const { result } = chat({ streamChat: vi.fn(async () => { throw err; }) });
    await act(async () => void (await result.current.send("остаток")));
    return result.current.turns[0].failure;
  };

  it("503 с объяснением — словами сервера и с «Повторить»", async () => {
    expect(await fail(new ApiError(503, { code: "BANK_UNAVAILABLE", message: "Банк сейчас не отвечает. Попробуйте позже." } as never, "Service Unavailable"))).toEqual({ kind: "send", text: "Банк сейчас не отвечает. Попробуйте позже." });
  });

  it("ответа не было вовсе — про соединение", async () => {
    expect(await fail(new ApiError(0, null, "network"))).toEqual({ kind: "send" });
  });

  it("на экране — слова сервера и кнопка", () => {
    const retry = vi.fn();
    const noop = () => undefined;
    const turn: ChatTurn = { key: "t1", text: "остаток", askedAt: "2026-11-30T10:00:00+03:00", plan: [], steps: [], phase: "failed", recoverTries: 0, failure: { kind: "send", text: "Банк сейчас не отвечает." } };
    render(
      <SessionProvider api={createApi("mock")}>
        <MemoryRouter>
          <TurnView turn={turn} busy={false} onChoose={noop} onAsk={noop} onPrefill={noop} onBankChanged={noop} onRetry={retry} />
        </MemoryRouter>
      </SessionProvider>,
    );
    expect(screen.getByText("Банк сейчас не отвечает.")).toBeInTheDocument();
    expect(screen.queryByText(t("chat.errors.send_failed"))).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: t("actions.retry") }));
    expect(retry).toHaveBeenCalled();
  });
});

describe("страницу перезагрузили раньше ответа", () => {
  const never = () => vi.fn(() => new Promise<never>(() => undefined));
  // новая загрузка страницы — модуль разговора читается заново
  const reload = async (over: Partial<AgentApi>) => {
    vi.resetModules();
    const fresh = await import("./useChat");
    const agent = { getTurn: vi.fn(async () => null), getSession: vi.fn(async () => ({ session_id: "ses_1", turns: [] })), ...over } as unknown as AgentApi;
    return renderHook(() => fresh.useChat({ agent, accessToken: "A", onUnauthorized: () => undefined, recoverDelaysMs: [1, 1] }));
  };

  it("реплика на месте, сама второй раз не ушла", async () => {
    const before = chat({ streamChat: never() });
    act(() => void before.result.current.send("заплати пчёлке 30 за учёт"));
    const streamChat = never();
    const after = await reload({ streamChat });
    await waitFor(() => expect(after.result.current.turns.map((x) => x.text)).toEqual(["заплати пчёлке 30 за учёт"]));
    expect(after.result.current.turns[0].failure).toEqual({ kind: "send", text: t("v7_sign.reloaded") });
    expect(streamChat).not.toHaveBeenCalled();
    expect(after.result.current.busy).toBe(false);
  });

  it("ход уже в истории — реплика одна", async () => {
    const before = chat({ streamChat: never() });
    act(() => void before.result.current.send("остаток"));
    sessionStorage.setItem(KEY, "ses_1");
    const at = new Date(Date.now() + 1000).toISOString();
    const after = await reload({ getSession: vi.fn(async () => ({ session_id: "ses_1", turns: [{ turn: 1, created_at: at, user_message: "остаток", trace_id: "tr_1", response: answer }] })) } as unknown as Partial<AgentApi>);
    await waitFor(() => expect(after.result.current.turns).toHaveLength(1));
    expect(after.result.current.turns[0].phase).toBe("done");
  });

  it("ответ пришёл — после перезагрузки лишней реплики нет", async () => {
    const before = chat({ streamChat: vi.fn(async (_a: string, _r: unknown, emit: Emit) => { emit({ type: "answer", data: answer }); return { closed: true }; }) });
    await act(async () => void (await before.result.current.send("остаток")));
    sessionStorage.removeItem(KEY);
    const after = await reload({});
    expect(after.result.current.turns).toEqual([]);
  });
});

describe("в ленте видно то, что человек нажал", () => {
  it("кнопка совета: уходит фраза, в ленте — надпись; и после перезагрузки тоже", async () => {
    const streamChat = vi.fn(async (_a: string, _r: unknown, emit: Emit) => {
      emit({ type: "state", data: { state: "planning", trace_id: "tr_1", session_id: "ses_1", turn: 1 } });
      emit({ type: "answer", data: answer });
      return { closed: true };
    });
    const { result } = chat({ streamChat });
    await act(async () => void (await result.current.send("Оформи карту «Обед»", undefined, undefined, undefined, "Оформить эту карту")));
    expect(streamChat.mock.calls[0][1]).toMatchObject({ message: "Оформи карту «Обед»" });
    expect(result.current.turns[0]).toMatchObject({ text: "Оформи карту «Обед»", label: "Оформить эту карту" });
    const history = { session_id: "ses_1", turns: [{ turn: 1, created_at: "2026-11-30T10:00:00+03:00", user_message: "Оформи карту «Обед»", trace_id: "tr_1", response: answer }] };
    const after = chat({ getSession: vi.fn(async () => history) } as unknown as Partial<AgentApi>);
    await waitFor(() => expect(after.result.current.turns[0]?.label).toBe("Оформить эту карту"));
  });

  it("набрал ту же фразу сам — в ленте его слова", async () => {
    const streamChat = vi.fn(async (_a: string, _r: unknown, emit: Emit) => {
      emit({ type: "answer", data: answer });
      return { closed: true };
    });
    const { result } = chat({ streamChat });
    await act(async () => void (await result.current.send("Оформи карту «Обед»")));
    expect(result.current.turns[0].label).toBeUndefined();
  });

  it("на экране — надпись, а не фраза", () => {
    const noop = () => undefined;
    const turn: ChatTurn = { key: "t1", text: "Оформи карту «Обед»", label: "Оформить эту карту", askedAt: "2026-11-30T10:00:00+03:00", plan: [], steps: [], phase: "done", recoverTries: 0, answer };
    render(
      <SessionProvider api={createApi("mock")}>
        <MemoryRouter>
          <TurnView turn={turn} busy={false} onChoose={noop} onAsk={noop} onPrefill={noop} onBankChanged={noop} onRetry={noop} />
        </MemoryRouter>
      </SessionProvider>,
    );
    expect(screen.getByText("Оформить эту карту")).toBeInTheDocument();
    expect(screen.queryByText("Оформи карту «Обед»")).toBeNull();
  });
});

describe("вопрос прошлого хода", () => {
  it("варианты видны, но неактивны: отправить нечего", () => {
    const choose = vi.fn();
    const noop = () => undefined;
    const asked: ChatTurn = {
      key: "t1", text: "заплати 300", askedAt: "2026-11-30T10:00:00+03:00", plan: [], steps: [], phase: "done", recoverTries: 0,
      answer: { ...answer, kind: "clarification", summary: "Кому заплатить?", options: [{ id: "o1", label: "ИП Ковалёв С. М." }, { id: "own", label: "Напишу сам", payload: { action: "write" } }] } as AgentResponse,
    };
    render(
      <SessionProvider api={createApi("mock")}>
        <MemoryRouter>
          <TurnView turn={asked} past busy={false} onChoose={choose} onAsk={noop} onPrefill={noop} onBankChanged={noop} onRetry={noop} />
        </MemoryRouter>
      </SessionProvider>,
    );
    for (const name of ["ИП Ковалёв С. М.", "Напишу сам"]) {
      const button = screen.getByText(name).closest("button")!;
      expect(button).toBeDisabled();
      fireEvent.click(button);
    }
    expect(choose).not.toHaveBeenCalled();
  });
});
