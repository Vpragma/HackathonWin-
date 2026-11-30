import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "../App";
import { createApi, ApiError, type Api } from "../api";
import type { ChatStreamEvent } from "../api/agent";
import { useChat } from "../chat/useChat";
import type { ChatRequest } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { installFakeSpeech, type FakeSpeech, type FakeSpeechOptions } from "./fakeSpeech";

const speech = () => (window as unknown as { __speech: FakeSpeech }).__speech;
const tick = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 5)));
const hear = (text: string, final = false) => act(() => speech().hear(text, final));
/** Запись уже прервана, а браузер прислал ещё слова, ошибку и конец. */
const late = (text: string) => act(() => speech().late(text));

/** Вошли в банк: на экране разговор (поле помощника) и ни одной реплики. */
async function enter(options: FakeSpeechOptions = {}, path = "/") {
  installFakeSpeech(options);
  const api: Api = createApi("mock");
  if (api.mock) api.mock.streamDelayMs = 0;
  const sent: ChatRequest[] = [];
  const stream = api.agent.streamChat;
  api.agent.streamChat = (token, req, onEvent, signal) => {
    sent.push(req);
    return stream(token, req, onEvent, signal);
  };
  const user = userEvent.setup();
  render(
    <SessionProvider api={api}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
  await user.click(screen.getByRole("button", { name: t("login.demo_button") }));
  const field = () => (screen.queryByLabelText(t("chat.input_label")) ?? screen.getByLabelText(t("actions.ask_assistant"))) as HTMLTextAreaElement;
  await waitFor(() => expect(field()).toBeInTheDocument());
  return { user, api, sent, field };
}

const micButton = () => screen.queryByRole("button", { name: t("voice.start") });
const stopButton = () => screen.queryByRole("button", { name: t("voice.stop_record") });
const line = () => document.querySelector(".voice-line");
const aloud = () => Array.from(document.querySelectorAll('[role="status"][aria-live="polite"]')).map((el) => el.textContent).join("");
const send = () => screen.getByRole("button", { name: t("chat.send") });

/** Нажать микрофон и дождаться, пока браузер его включит. */
async function listen(user: ReturnType<typeof userEvent.setup>) {
  await user.click(micButton()!);
  await tick();
}

afterEach(() => {
  installFakeSpeech({ none: true });
  Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
});

describe("голосовой ввод: слова встают в поле, отправляет человек", () => {
  it("сказанное появляется по ходу речи и дописывается к набранному; начатая запись — русская и с промежуточными словами", async () => {
    const { user, field, sent } = await enter();
    await user.type(field(), "Заплати");
    await listen(user);
    expect(speech().asked).toEqual({ lang: "ru-RU", continuous: true, interimResults: true });
    expect(speech().live).toBe(true);

    hear("ковалёву");
    expect(field()).toHaveValue("Заплати ковалёву");
    hear("ковалёву восемьсот");
    expect(field()).toHaveValue("Заплати ковалёву восемьсот");
    hear("ковалёву восемьсот рублей", true);
    hear("пятьдесят копеек за аренду");
    expect(field()).toHaveValue("Заплати ковалёву восемьсот рублей пятьдесят копеек за аренду");
    expect(sent).toEqual([]);
  });

  it("само не отправляется: ни по паузе, ни по слову «отправь», ни когда браузер закончил запись", async () => {
    const { user, field, sent } = await enter();
    await listen(user);
    hear("сколько у меня денег отправь", true);
    hear("отправь", true);
    hear("отправить сообщение enter\n", true);
    act(() => speech().end());
    await tick();
    expect(field()).toHaveValue("сколько у меня денег отправь отправь отправить сообщение enter");
    expect(sent).toEqual([]);
    expect(document.querySelectorAll("article.turn")).toHaveLength(0);
    // запись кончилась, слова в поле: человеку — проверить и отправить
    expect(line()).toHaveTextContent(t("voice.recognized"));
    expect(aloud()).toContain(t("voice.live.recognized"));
    expect(micButton()).toBeInTheDocument();

    await user.click(send());
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ message: "сколько у меня денег отправь отправь отправить сообщение enter", voice: true });
  });

  it("состояния видны и слышны: «слушаю», подпись про браузер, «остановить»", async () => {
    const { user } = await enter({ ask: true });
    expect(line()).toBeNull();
    expect(micButton()).toHaveAttribute("title", `${t("voice.start")}. ${t("voice.note")}`);
    await user.click(micButton()!);
    await tick();
    expect(line()).toHaveTextContent(t("voice.starting"));
    expect(line()).toHaveTextContent(t("voice.starting_note"));
    expect(aloud()).toContain(t("voice.live.starting"));
    expect(stopButton()).toHaveAttribute("title", t("voice.stop_hint"));

    act(() => speech().allow());
    expect(line()).toHaveTextContent(t("voice.listening"));
    expect(line()).toHaveTextContent(t("voice.note"));
    expect(aloud()).toContain(t("voice.live.listening"));
    expect(screen.getByRole("button", { name: t("voice.stop") })).toBeInTheDocument();
    expect(micButton()).toBeNull();
  });
});

describe("голосовой ввод: остановка", () => {
  it("кнопкой в поле и кнопкой «Остановить»: последние слова приходят после остановки и остаются", async () => {
    const { user, field, sent } = await enter({ tail: 20 });
    await listen(user);
    hear("сколько у меня");
    await user.click(stopButton()!);
    expect(speech().calls).toEqual(["start", "stop"]);
    expect(line()).toHaveTextContent(t("voice.recognized"));
    await act(() => new Promise<void>((r) => setTimeout(r, 30)));
    expect(field()).toHaveValue("сколько у меня");
    expect(speech().live).toBe(false);

    // вторая запись дописывает к первой
    await listen(user);
    hear("денег на счёте");
    await user.click(screen.getByRole("button", { name: t("voice.stop") }));
    expect(micButton()).toHaveFocus();
    await act(() => new Promise<void>((r) => setTimeout(r, 30)));
    expect(field()).toHaveValue("сколько у меня денег на счёте");
    expect(sent).toEqual([]);
  });

  it("Esc останавливает откуда угодно; микрофон ещё не включился — тоже", async () => {
    const { user, field } = await enter();
    await listen(user);
    hear("найди платёж");
    await user.keyboard("{Escape}");
    await tick();
    expect(speech().live).toBe(false);
    expect(speech().calls).toEqual(["start", "stop"]);
    expect(field()).toHaveValue("найди платёж");

    await listen(user);
    act(() => field().focus());
    await user.keyboard("{Escape}");
    await tick();
    expect(speech().live).toBe(false);
  });

  it("передумал, пока браузер спрашивает разрешение: запись не начнётся, даже если его потом дать", async () => {
    const { user, field } = await enter({ ask: true });
    await user.click(micButton()!);
    await user.keyboard("{Escape}");
    act(() => speech().allow());
    hear("лишние слова");
    late("лишние слова");
    expect(field()).toHaveValue("");
    expect(line()).toBeNull();
    expect(aloud()).toContain(t("voice.live.stopped"));
  });

  it("человек начал писать — запись остановлена, поздние слова не затирают написанное", async () => {
    const { user, field } = await enter();
    await listen(user);
    hear("заплати ковалёву восемьсот");
    const rec = speech();
    await user.type(field(), "!");
    expect(rec.calls).toContain("abort");
    late("заплати ковалёву восемьсот девятьсот");
    await tick();
    expect(field()).toHaveValue("заплати ковалёву восемьсот!");
    expect(line()).toBeNull();
  });

  it("отправил — запись остановлена; поле пустое и пустым остаётся", async () => {
    const { user, field, sent } = await enter();
    await listen(user);
    hear("сколько у меня денег");
    await user.click(send());
    expect(speech().live).toBe(false);
    late("сколько у меня денег и ещё");
    await tick();
    expect(field()).toHaveValue("");
    expect(line()).toBeNull();
    expect(sent.map((r) => r.message)).toEqual(["сколько у меня денег"]);
  });

  it("перешёл на другой экран банка — запись остановлена, слова в поле", async () => {
    const { user, field } = await enter();
    await user.click(await screen.findByRole("link", { name: t("v4.nav.payments") }));
    await listen(user);
    hear("найди платёж ковалёву");
    await user.click(screen.getByRole("link", { name: t("v4.nav.operations") }));
    expect(speech().live).toBe(false);
    late("лишнее");
    expect(field()).toHaveValue("найди платёж ковалёву");
    expect(line()).toHaveTextContent(t("voice.recognized"));
  });

  it("ушёл из разговора — запись остановлена", async () => {
    const { user } = await enter();
    await listen(user);
    hear("найди");
    await user.click(screen.getByRole("link", { name: t("v4.nav.payments") }));
    expect(speech().live).toBe(false);
    expect(micButton()).toBeInTheDocument();
  });

  it("свернул вкладку — запись остановлена", async () => {
    const { user, field } = await enter();
    await listen(user);
    hear("найди платёж");
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    expect(speech().live).toBe(false);
    late("чужой разговор в комнате");
    expect(field()).toHaveValue("найди платёж");
  });

  it("занялся чем-то ещё (меню, плитка, «Новый разговор») — запись остановлена; нажатия внутри поля её не трогают", async () => {
    const { user, field } = await enter();
    await listen(user);
    hear("найди платёж");
    await user.click(field());
    await user.click(screen.getByRole("heading", { level: 1 }));
    expect(speech().live).toBe(true);
    await user.click(screen.getByRole("button", { name: t("v2.client_menu") }));
    expect(speech().live).toBe(false);
    expect(field()).toHaveValue("найди платёж");
    expect(line()).toHaveTextContent(t("voice.recognized"));
    await user.keyboard("{Escape}");

    await listen(user);
    await user.click(screen.getByRole("button", { name: t("v4.new_chat") }));
    expect(speech().live).toBe(false);
  });

  it("браузер не закончил запись сам — она прервана: «остановлено» значит остановлено", async () => {
    const { user, field } = await enter({ tail: 60_000 });
    await listen(user);
    hear("найди платёж");
    vi.useFakeTimers();
    try {
      fireEvent.click(stopButton()!);
      act(() => void vi.advanceTimersByTime(3000));
      expect(speech().live).toBe(true);
      act(() => void vi.advanceTimersByTime(1500));
      expect(speech().live).toBe(false);
      expect(speech().calls).toEqual(["start", "stop", "abort"]);
      expect(field()).toHaveValue("найди платёж");
      expect(line()).toHaveTextContent(t("voice.recognized"));
    } finally {
      vi.useRealTimers();
    }
  });

  it("забытый микрофон сам не слушает: через две минуты запись остановлена, слова целы", async () => {
    const { field } = await enter({ ask: true });
    fireEvent.click(micButton()!);
    vi.useFakeTimers();
    try {
      act(() => speech().allow());
      hear("найди платёж");
      act(() => void vi.advanceTimersByTime(119_000));
      hear("найди платёж ковалёву");
      expect(speech().live).toBe(true);
      act(() => void vi.advanceTimersByTime(2000));
      expect(speech().live).toBe(false);
      late("чужой разговор в комнате");
      expect(field()).toHaveValue("найди платёж ковалёву");
      expect(line()).toHaveTextContent(t("voice.recognized"));
    } finally {
      vi.useRealTimers();
    }
  });

  it("замолчал после сказанного — не ошибка", async () => {
    const { user, field } = await enter();
    await listen(user);
    hear("найди платёж", true);
    act(() => speech().fail("no-speech"));
    expect(field()).toHaveValue("найди платёж");
    expect(line()).toHaveTextContent(t("voice.recognized"));
  });
});

describe("голосовой ввод: пометка для журнала", () => {
  it("набрано руками — пометки нет; надиктовано — есть, и только у этой реплики", async () => {
    const { user, field, sent } = await enter();
    await user.type(field(), "Сколько у меня денег?{Enter}");
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).not.toHaveProperty("voice");

    await waitFor(() => expect(micButton()).toBeEnabled());
    await listen(user);
    hear("а на валютном", true);
    await user.click(send());
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]).toMatchObject({ message: "а на валютном", voice: true });

    await waitFor(() => expect(micButton()).toBeEnabled());
    await user.type(field(), "Спасибо{Enter}");
    await waitFor(() => expect(sent).toHaveLength(3));
    expect(sent[2]).not.toHaveProperty("voice");
  });

  it("поправил после диктовки — пометка остаётся; стёр всё и написал сам — её нет", async () => {
    const { user, field, sent } = await enter();
    await listen(user);
    hear("сколько у меня денек", true);
    await user.type(field(), "{Backspace}г{Enter}");
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ message: "сколько у меня денег", voice: true });

    await waitFor(() => expect(micButton()).toBeEnabled());
    await listen(user);
    hear("что-то не то", true);
    await user.clear(field());
    await user.type(field(), "Сколько у меня денег?{Enter}");
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]).not.toHaveProperty("voice");
  });

  it("поле заняла подсказка — запись остановлена, пометки нет", async () => {
    const { user, field, sent } = await enter();
    await listen(user);
    hear("что-то не то");
    await user.click(screen.getByRole("button", { name: "Найти платёж" }));
    expect(speech().live).toBe(false);
    expect(field()).toHaveValue("Найти платёж");
    await user.click(send());
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).not.toHaveProperty("voice");
  });

  it("поле на экранах банка: та же кнопка и та же пометка", async () => {
    const { user, field, sent } = await enter();
    await user.click(await screen.findByRole("link", { name: t("v4.nav.payments") }));
    await listen(user);
    hear("сколько у меня денег", true);
    expect(field()).toHaveValue("сколько у меня денег");
    await user.click(send());
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ message: "сколько у меня денег", voice: true });
  });

  it("неотправленную реплику повторили — пометка с ней", async () => {
    let fail = true;
    const sent: ChatRequest[] = [];
    const api = createApi("mock");
    const agent = {
      ...api.agent,
      streamChat: async (_token: string, req: ChatRequest, onEvent: (e: ChatStreamEvent) => void) => {
        sent.push(req);
        if (fail) throw new ApiError(0, null, "network");
        onEvent({ type: "answer", data: { kind: "answer", trace_id: "tr_1", session_id: "ses_1", summary: "Готово", summary_parts: [{ text: "Готово" }] } });
        return { closed: true };
      },
    };
    const { result } = renderHook(() => useChat({ agent, accessToken: "A", onUnauthorized: vi.fn(), recoverDelaysMs: [], storage: sessionStorage }));
    await act(async () => void (await result.current.send("сколько денег", undefined, undefined, true)));
    expect(result.current.turns[0]).toMatchObject({ phase: "failed", voice: true });
    fail = false;
    const failed = result.current.turns[0];
    await act(async () => void (await result.current.send(failed.text, failed.optionId, undefined, failed.voice)));
    expect(sent.map((r) => r.voice)).toEqual([true, true]);
  });
});

describe("голосовой ввод: не вышло — честная строка, экран цел", () => {
  beforeEach(() => vi.restoreAllMocks());

  for (const [error, key] of [
    ["not-allowed", "no_permission"],
    ["audio-capture", "no_microphone"],
    ["network", "no_network"],
    ["no-speech", "not_recognized"],
    ["service-not-allowed", "unsupported"],
  ] as const) {
    it(`${error}: строка по причине, поле и отправка работают, строка уходит, когда человек пишет`, async () => {
      const { user, field, sent } = await enter({ deny: error });
      await listen(user);
      expect(line()).toHaveTextContent(t(`voice.${key}`));
      expect(aloud()).toContain(t(`voice.live.${key}`));
      expect(screen.queryByRole("button", { name: t("voice.stop") })).toBeNull();
      expect(micButton()).toBeEnabled();

      await user.type(field(), "Сколько у меня денег?");
      expect(line()).toBeNull();
      await user.keyboard("{Enter}");
      await waitFor(() => expect(sent).toHaveLength(1));
      expect(sent[0]).not.toHaveProperty("voice");
    });
  }

  it("объект в браузере есть, но сломан: строка, а не ошибка страницы", async () => {
    const { user, field, sent } = await enter();
    for (const broken of [
      function () {
        throw new Error("нельзя");
      },
      function () {
        return {
          start() {
            throw new Error("нельзя");
          },
          abort() {
            throw new Error("нельзя");
          },
        };
      },
    ]) {
      Object.defineProperty(window, "webkitSpeechRecognition", { value: broken, configurable: true, writable: true });
      await listen(user);
      expect(line()).toHaveTextContent(t("voice.unsupported"));
      await user.type(field(), "а");
      expect(line()).toBeNull();
    }
    await user.clear(field());
    await user.type(field(), "Сколько у меня денег?{Enter}");
    await waitFor(() => expect(sent).toHaveLength(1));
  });

  it("связь пропала посреди речи: сказанное осталось, причина видна", async () => {
    const { user, field } = await enter();
    await listen(user);
    hear("заплати ковалёву");
    act(() => speech().fail("network"));
    expect(field()).toHaveValue("заплати ковалёву");
    expect(line()).toHaveTextContent(t("voice.no_network"));
  });

  it("браузер не умеет: кнопки нет, на экране ничего лишнего; строка — в «Что умеет помощник»", async () => {
    const { user, field, sent } = await enter({ none: true });
    expect(micButton()).toBeNull();
    expect(line()).toBeNull();
    expect(screen.queryByText(t("voice.unsupported"))).toBeNull();
    await user.type(field(), "Сколько у меня денег?{Enter}");
    await waitFor(() => expect(sent).toHaveLength(1));

    await user.click(screen.getByRole("button", { name: t("v2.client_menu") }));
    await user.click(screen.getByRole("menuitem", { name: t("nav.capabilities") }));
    const how = await screen.findByRole("region", { name: t("voice.how.title") });
    expect(how).toHaveTextContent(t("voice.unsupported"));
    expect(how).toHaveTextContent(t("voice.note"));
  });

  it("браузер умеет — «Как это работает» говорит и это: где кнопка, куда уходит звук, кто отправляет", async () => {
    const { user } = await enter();
    await user.click(screen.getByRole("button", { name: t("v2.client_menu") }));
    await user.click(screen.getByRole("menuitem", { name: t("nav.capabilities") }));
    const how = await screen.findByRole("region", { name: t("voice.how.title") });
    for (const text of [t("voice.how.here"), t("voice.note"), t("voice.how.sound"), t("voice.how.browser"), t("voice.how.sends"), t("voice.how.sign")]) expect(how).toHaveTextContent(text);
    expect(how).not.toHaveTextContent(t("voice.unsupported"));
  });
});
