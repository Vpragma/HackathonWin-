import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { ApiError } from "../api/errors";
import { config } from "../config";
import { t, tList } from "../texts";
import { createHttpTwoBanks } from "./client";
import { createMockTwoBanks } from "./mock";
import TwoBanksScreen from "./TwoBanksScreen";
import { failureText } from "./useTwoBanks";

// Экран «Два банка» (docs/21, часть 2, п. 4): одна фраза — в оба банка; пропуска только в памяти страницы, подписи нет.

const RENT = "Заплати 800 за аренду";

function show(client = createMockTwoBanks()) {
  return render(
    <MemoryRouter initialEntries={["/two-banks"]}>
      <TwoBanksScreen client={client} />
    </MemoryRouter>,
  );
}

const side = (name: string) => screen.getByRole("region", { name });

describe("экран «Два банка»", () => {
  beforeEach(() => {
    sessionStorage.clear();
    localStorage.clear();
  });

  it("до первой фразы входов нет; «Показать» входит в оба банка и спрашивает оба", async () => {
    const client = createMockTwoBanks();
    const enter = vi.spyOn(client, "enter");
    const user = userEvent.setup();
    show(client);
    expect(enter).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: t("twobanks.show") }));
    await waitFor(() => expect(side(config.bankName)).toHaveTextContent("3 870,40 BYN"), { timeout: 5000 });
    await waitFor(() => expect(side(config.bankBName)).toHaveTextContent("9 412,30 BYN"), { timeout: 5000 });
    expect(enter.mock.calls.map((c) => c[0])).toEqual(["a", "b"]);
    expect(side(config.bankName)).toHaveTextContent("ИП Кравченко О. Н.");
    expect(side(config.bankBName)).toHaveTextContent("ИП Жданович Е. С.");
  });

  it("одна фраза — два документа: названия, номера, комиссия и обязательное поле у банков свои", async () => {
    const user = userEvent.setup();
    show();
    await user.click(screen.getByRole("button", { name: RENT }));
    const a = await screen.findByRole("article", { name: "Платёжное поручение № 58" }, { timeout: 5000 });
    const b = await screen.findByRole("article", { name: "Платёжная инструкция № 26110047" }, { timeout: 5000 });
    expect(a).toHaveTextContent("800,00 BYN, без комиссии");
    expect(a).not.toHaveTextContent("Код назначения");
    expect(b).toHaveTextContent("ИП Гурко Павел Андреевич");
    expect(b).toHaveTextContent("800,00 + комиссия 0,30 = 800,30 BYN");
    expect(b).toHaveTextContent("Код назначения 2305 Аренда");
    // подписи и кода на экране нет
    expect(screen.queryByRole("button", { name: /подписать/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/код из sms/i)).not.toBeInTheDocument();
  });

  it("под каждым ответом — запросы в формате этого банка; выбор обмена общий", async () => {
    const user = userEvent.setup();
    show();
    await user.click(screen.getByRole("button", { name: RENT }));
    await screen.findByRole("article", { name: "Платёжная инструкция № 26110047" }, { timeout: 5000 });
    await screen.findByRole("article", { name: "Платёжное поручение № 58" }, { timeout: 5000 });
    const a = side(config.bankName);
    const b = side(config.bankBName);
    expect(within(a).getByRole("button", { name: /\/v1\/documents\/draft/ })).toHaveAttribute("aria-pressed", "true");
    expect(within(b).getByRole("button", { name: /\/open-api\/v2\/orders\/prepared/ })).toHaveAttribute("aria-pressed", "true");
    expect(a).toHaveTextContent('"amount": "800.00"');
    expect(b).toHaveTextContent('"sum": {"units": 80000, "scale": 2}');
    await user.click(within(a).getByRole("button", { name: /\/v1\/accounts/ }));
    expect(within(b).getByRole("button", { name: /\/open-api\/v2\/ledgers/ })).toHaveAttribute("aria-pressed", "true");
    expect(b).toHaveTextContent('"freeRest": {"units": 941230, "scale": 2}');
  });

  it("чего в банке нет — честный ответ и ни одного документа", async () => {
    const user = userEvent.setup();
    show();
    await user.click(screen.getByRole("button", { name: "Положи 1 000 на депозит" }));
    await waitFor(() => expect(side(config.bankBName)).toHaveTextContent("В Банке Брама депозитов нет"), { timeout: 5000 });
    expect(within(side(config.bankBName)).queryByRole("article")).not.toBeInTheDocument();
    expect(await within(side(config.bankName)).findByRole("article", { name: /Заявка на депозит/ }, { timeout: 5000 })).toBeInTheDocument();
    // формат банка подписан, даже когда к банку за ответом не ходили
    expect(side(config.bankBName).querySelector(".tb-side__api")).toHaveTextContent("/open-api/v2");
  });

  it("таблица отличий и строка итога: числа из отчёта, а не вписаны", async () => {
    const client = createMockTwoBanks();
    const report = client.report;
    client.report = async (s) => {
      const value = (await report(s))!;
      return { ...value, adapter: { ...value.adapter, lines: 777, files: 4 }, core: { ...value.core, changed_lines: 3 } };
    };
    const user = userEvent.setup();
    show(client);
    await user.click(screen.getByRole("tab", { name: t("twobanks.tabs.diff") }));
    expect(await screen.findByRole("row", { name: /Депозиты есть нет/ }, { timeout: 5000 })).toBeInTheDocument();
    expect(await screen.findByText(/777 строк в 4 файлах/)).toBeInTheDocument();
    expect(screen.getByText(/изменено на 3 строки/)).toBeInTheDocument();
  });

  it("отчёт и возможности не пришли с первого раза — приходят после ответа, без перезагрузки страницы", async () => {
    const client = createMockTwoBanks();
    const { report, capabilities } = client;
    let [reports, caps] = [0, 0];
    client.report = (s) => (++reports === 1 ? Promise.reject(new ApiError(502, null, "")) : report(s));
    client.capabilities = (s) => (++caps <= 2 ? Promise.reject(new ApiError(502, null, "")) : capabilities(s));
    const user = userEvent.setup();
    show(client);
    await user.click(screen.getByRole("button", { name: RENT }));
    expect(await screen.findByText(/412 строк в 3 файлах/, undefined, { timeout: 5000 })).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: t("twobanks.tabs.diff") }));
    expect(await screen.findByRole("row", { name: /Депозиты есть нет/ }, { timeout: 5000 })).toBeInTheDocument();
    expect(reports).toBe(2);
    expect(caps).toBe(4);
  });

  it("таблице отличий не хватает банка — так и сказано, «Повторить» спрашивает снова", async () => {
    const client = createMockTwoBanks();
    const { capabilities } = client;
    let silent = true;
    client.capabilities = (s) => (silent && s.bank === "b" ? Promise.reject(new ApiError(502, null, "")) : capabilities(s));
    const user = userEvent.setup();
    show(client);
    await user.click(screen.getByRole("tab", { name: t("twobanks.tabs.diff") }));
    expect(await screen.findByRole("alert", undefined, { timeout: 5000 })).toHaveTextContent(t("twobanks.diff.failed"));
    silent = false;
    await user.click(screen.getByRole("button", { name: t("actions.retry") }));
    expect(await screen.findByRole("row", { name: /Депозиты есть нет/ }, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("фраза и таблица отличий сразу — вход в каждый банк всё равно один", async () => {
    const client = createMockTwoBanks();
    const enter = vi.spyOn(client, "enter");
    const user = userEvent.setup();
    show(client);
    await user.click(screen.getByRole("button", { name: RENT }));
    await user.click(screen.getByRole("tab", { name: t("twobanks.tabs.diff") }));
    expect(await screen.findByRole("row", { name: /Депозиты есть нет/ }, { timeout: 5000 })).toBeInTheDocument();
    expect(enter.mock.calls.map((c) => c[0])).toEqual(["a", "b"]);
  });

  it("пропусков нет ни в хранилище вкладки, ни в localStorage", async () => {
    const user = userEvent.setup();
    show();
    await user.click(screen.getByRole("button", { name: RENT }));
    await screen.findByRole("article", { name: "Платёжная инструкция № 26110047" }, { timeout: 5000 });
    expect(JSON.stringify({ ...sessionStorage })).not.toMatch(/mock-(access|sign|phone)/);
    expect(localStorage.length).toBe(0);
  });

  it("прошлый черновик отменяется перед новой фразой, а при закрытии экрана — выход из обоих банков", async () => {
    const client = createMockTwoBanks();
    const cancel = vi.spyOn(client, "cancel");
    const leave = vi.spyOn(client, "leave");
    const user = userEvent.setup();
    const view = show(client);
    await user.click(screen.getByRole("button", { name: RENT }));
    await screen.findByRole("article", { name: "Платёжная инструкция № 26110047" }, { timeout: 5000 });
    await screen.findByRole("article", { name: "Платёжное поручение № 58" }, { timeout: 5000 });
    await waitFor(() => expect(screen.getByRole("button", { name: RENT })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: RENT }));
    await waitFor(() => expect(cancel.mock.calls.map((c) => c[1]).sort()).toEqual(["doc_m26110047", "doc_m58"]));
    await screen.findByRole("article", { name: "Платёжная инструкция № 26110048" }, { timeout: 5000 });
    await screen.findByRole("article", { name: "Платёжное поручение № 59" }, { timeout: 5000 });
    view.unmount();
    expect(leave.mock.calls.map(([s, draft]) => [s.bank, draft])).toEqual([
      ["a", "doc_m59"],
      ["b", "doc_m26110048"],
    ]);
  });

  it("гость сайта уходит — только выход: его документы банк удаляет вместе с ним", async () => {
    const client = createMockTwoBanks();
    client.mode = async () => "public";
    const enter = vi.spyOn(client, "enter");
    const leave = vi.spyOn(client, "leave");
    const user = userEvent.setup();
    const view = show(client);
    await user.click(screen.getByRole("button", { name: RENT }));
    await screen.findByRole("article", { name: "Платёжная инструкция № 26110047" }, { timeout: 5000 });
    await screen.findByRole("article", { name: "Платёжное поручение № 58" }, { timeout: 5000 });
    expect(enter.mock.calls.map((c) => c[1])).toEqual(["public", "public"]);
    view.unmount();
    expect(leave.mock.calls.map(([s, draft]) => [s.bank, draft])).toEqual([
      ["a", null],
      ["b", null],
    ]);
  });

  it("один банк молчит — во втором всё равно ответ, у молчащего честная строка", async () => {
    const client = createMockTwoBanks();
    const enter = client.enter;
    client.enter = async (bank, mode) => {
      if (bank === "b") throw new ApiError(502, { message: "upstream" } as never);
      return enter(bank, mode);
    };
    const user = userEvent.setup();
    show(client);
    await user.click(screen.getByRole("button", { name: RENT }));
    expect(await screen.findByRole("article", { name: "Платёжное поручение № 58" }, { timeout: 5000 })).toBeInTheDocument();
    expect(within(side(config.bankBName)).getByRole("alert")).toHaveTextContent(t("twobanks.errors.silent"));
    expect(side(config.bankBName)).not.toHaveTextContent("upstream");
  });

  it("фраз-примеров хватает и каждая — кнопка", () => {
    show();
    const list = screen.getByRole("list", { name: t("twobanks.phrases_label") });
    expect(within(list).getAllByRole("button").map((x) => x.textContent)).toEqual(tList("twobanks.phrases"));
    expect(tList("twobanks.phrases").length).toBeGreaterThanOrEqual(5);
  });
});

describe("клиент экрана «Два банка»", () => {
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  const login = { access_token: "acc-1", sign_token: "sig-1", phone_token: "pho-1", client: { short_name: "Гость 7" } };
  const calls = (mock: ReturnType<typeof vi.fn>) => mock.mock.calls as unknown as [string, RequestInit][];

  afterEach(() => {
    vi.unstubAllGlobals();
    sessionStorage.clear();
  });

  it("режим узнаётся у сервера: сайт по ссылке, дом, сервер разработки без такого адреса", async () => {
    const client = createHttpTwoBanks();
    vi.stubGlobal("fetch", vi.fn(async () => json({ public: true, staff: true })));
    expect(await client.mode()).toBe("public");
    vi.stubGlobal("fetch", vi.fn(async () => json({ public: false })));
    expect(await client.mode()).toBe("home");
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<!doctype html>", { status: 200, headers: { "Content-Type": "text/html" } })));
    expect(await client.mode()).toBe("home");
    // связи нет или сервер ещё поднимается — режим не угадываем: иначе на сайте по ссылке экран пошёл бы за демо-входом
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("нет связи"))));
    await expect(client.mode()).rejects.toMatchObject({ status: 0 });
    vi.stubGlobal("fetch", vi.fn(async () => json({}, 502)));
    await expect(client.mode()).rejects.toMatchObject({ status: 502 });
  });

  it("дома — демо-вход в оба банка, на сайте — гость в каждом; остаётся только пропуск чтения", async () => {
    const mock = vi.fn(async () => json(login));
    vi.stubGlobal("fetch", mock);
    const client = createHttpTwoBanks();
    expect(await client.enter("a", "home")).toEqual({ bank: "a", token: "acc-1", client: "Гость 7" });
    expect(await client.enter("b", "home")).toEqual({ bank: "b", token: "acc-1", client: "Гость 7" });
    expect(await client.enter("a", "public")).toEqual({ bank: "a", token: "acc-1", client: "Гость 7" });
    expect(await client.enter("b", "public")).toEqual({ bank: "b", token: "acc-1", client: "Гость 7" });
    expect(calls(mock).map(([url]) => url)).toEqual(["/bank/api/v1/auth/demo-login", "/bank-b/api/v1/auth/demo-login", "/bank/api/v1/auth/guest-login", "/bank-b/api/v1/auth/guest-login"]);
    expect(calls(mock).map(([, init]) => init.body)).toEqual(['{"profile":"main"}', '{"profile":"main"}', "{}", "{}"]);
  });

  it("в какой банк запрос, решает сторона экрана, а не вход в этой вкладке", async () => {
    sessionStorage.setItem("hw.bank.v1", "b");
    const mock = vi.fn(async () => json({}));
    vi.stubGlobal("fetch", mock);
    const client = createHttpTwoBanks();
    const a = { bank: "a" as const, token: "ta", client: "" };
    const b = { bank: "b" as const, token: "tb", client: "" };
    await client.document(a, "doc_1");
    await client.document(b, "doc_1");
    await client.wire(a, "tr_1");
    await client.wire(b, "tr_1");
    await client.report(b);
    await client.capabilities(a);
    const list = calls(mock);
    expect(list.map(([url]) => url)).toEqual([
      "/bank/api/v1/documents/doc_1",
      "/bank-b/api/v1/documents/doc_1",
      "/agent/api/v1/chat/turns/tr_1/wire",
      "/agent/api/v1/chat/turns/tr_1/wire",
      "/agent/api/v1/banks/report",
      "/bank/api/v1/capabilities",
    ]);
    const header = (i: number, name: string) => (list[i][1].headers as Record<string, string>)[name];
    expect([2, 3, 4].map((i) => header(i, "X-Bank"))).toEqual([undefined, "b", "b"]);
    expect([0, 1].map((i) => header(i, "Authorization"))).toEqual(["Bearer ta", "Bearer tb"]);
    expect([0, 1, 5].map((i) => header(i, "X-Bank"))).toEqual([undefined, undefined, undefined]);
  });

  it("фраза: поток помощника, шаги и ответ; заголовок банка — у стороны Б", async () => {
    const stream = (text: string) => new Response(text, { status: 200, headers: { "Content-Type": "text/event-stream" } });
    const sse = ['event: state\ndata: {"state":"understanding","trace_id":"tr_9"}', 'event: step\ndata: {"step":{"id":"s1","title":"Получатель"}}', 'event: answer\ndata: {"kind":"answer","summary":"готово","trace_id":"tr_9"}', ""].join("\n\n");
    const mock = vi.fn(async () => stream(sse));
    vi.stubGlobal("fetch", mock);
    const steps: string[] = [];
    const client = createHttpTwoBanks();
    const answer = await client.ask({ bank: "b", token: "tb", client: "" }, "Сколько денег", (x) => steps.push(x));
    expect(answer).toMatchObject({ summary: "готово", trace_id: "tr_9" });
    expect(steps).toEqual(["Получатель"]);
    const [url, init] = calls(mock)[0];
    expect(url).toBe("/agent/api/v1/chat/stream");
    expect(init.headers).toMatchObject({ Authorization: "Bearer tb", "X-Bank": "b" });
    expect(JSON.parse(String(init.body))).toEqual({ message: "Сколько денег", channel: "web" });
  });

  it("нет такой точки (404) — значения нет, а не ошибка на экране", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ error: { code: "NOT_FOUND" } }, 404)));
    const client = createHttpTwoBanks();
    const b = { bank: "b" as const, token: "tb", client: "" };
    expect(await client.wire(b, "tr")).toBeNull();
    expect(await client.report(b)).toBeNull();
    expect(await client.capabilities(b)).toBeNull();
  });

  it("уход с экрана: сначала отмена черновика, потом выход — запросами, которые переживают страницу", async () => {
    let cancelled: (r: Response) => void = () => undefined;
    const mock = vi.fn((url: string) => (url.endsWith("/cancel") ? new Promise<Response>((done) => (cancelled = done)) : Promise.resolve(json({}))));
    vi.stubGlobal("fetch", mock);
    const seen = () => calls(mock).map(([url, init]) => [url, init.method, init.keepalive]);
    const client = createHttpTwoBanks();
    client.leave({ bank: "b", token: "tb", client: "" }, "doc_5");
    await Promise.resolve();
    expect(seen()).toEqual([["/bank-b/api/v1/documents/doc_5/cancel", "POST", true]]);
    cancelled(json({}));
    await waitFor(() => expect(seen()).toHaveLength(2));
    expect(seen()[1]).toEqual(["/bank-b/api/v1/auth/logout", "POST", true]);
    client.leave({ bank: "a", token: "ta", client: "" }, null);
    expect(seen()[2]).toEqual(["/bank/api/v1/auth/logout", "POST", true]);
  });

  it("о сбое человек читает наши слова, а не текст сервера", () => {
    expect(failureText(new ApiError(429, { code: "GUESTS_FULL" as never, message: "x" }), "public")).toBe(t("twobanks.errors.guests_full"));
    expect(failureText(new ApiError(429, { code: "RATE_LIMIT" as never, message: "x" }), "public")).toBe(t("twobanks.errors.too_often"));
    expect(failureText(new ApiError(404, null), "public")).toBe(t("twobanks.errors.closed"));
    expect(failureText(new ApiError(401, null), "home")).toBe(t("twobanks.errors.expired"));
    expect(failureText(new ApiError(502, null), "home")).toBe(t("twobanks.errors.silent"));
    expect(failureText(new TypeError("нет связи"), "home")).toBe(t("twobanks.errors.silent"));
  });
});
