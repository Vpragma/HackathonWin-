import { beforeEach, describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { ApiError, createApi, type Api } from "../api";
import type { AgentApi } from "../api/agent";
import { hasLabel, onlyLabel, plainLabels } from "../format/labels";
import { TraceJournal } from "../service/TracePanels";
import { AppRoutes } from "../App";
import type { PaymentPassport } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { MIN_SCALE, sheetScale } from "./oneSheet";

// Паспорт документа (круг живых проверяющих, А8, снимок 9): служебных номеров и пустых строк на экране нет.

const FULL = "3d8d13226c4f73b860617126ce74ea79cdbabd15a8b9b75310195f20bbcbe288";

const passport = (over: Partial<PaymentPassport>): PaymentPassport =>
  ({
    document_id: "doc_57", document_number: "168", fingerprint: FULL, status: "EXECUTED", generated_at: "2026-11-30T18:16:00+03:00", created_via: "agent",
    requested_by: { user: "user_f99c74d1", channel: "web", at: "2026-11-30T18:16:00+03:00" }, user_message: "Оформи карту «Поездки»", understood_as: "Заявка на карту",
    steps: [], facts: [], checks: [], assumptions: [], trace_id: "tr_0c4bfe5fb7a1d2d3",
    confirmation: { by: "user_f99c74d1", method: "button", at: "2026-11-30T18:16:00+03:00" },
    status_history: [{ status: "DRAFT", at: "2026-11-30T18:16:00+03:00" }],
    ...over,
  }) as unknown as PaymentPassport;

async function open(over: Partial<PaymentPassport> = {}, doc: Partial<Document> = {}, agent: Partial<AgentApi> = {}): Promise<HTMLElement> {
  const api: Api = createApi("mock");
  sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
  const get = api.bank.getDocument;
  api.bank.getDocument = async (token, id) => ({ ...(await get(token, id)), ...doc });
  Object.assign(api.agent, { getPassport: async () => passport(over) }, agent);
  render(
    <SessionProvider api={api}>
      <MemoryRouter initialEntries={["/documents/doc_57/passport"]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
  await screen.findByRole("heading", { level: 1, name: /^Паспорт/ }, { timeout: 4000 });
  return document.querySelector<HTMLElement>(".passport")!;
}

const request: Partial<Document> = { type: "request", title: "Заявка на карту", payee: null, amount: null, fields: null, details: { kind: "card_order", title: "Карта «Поездки»" } };

beforeEach(() => sessionStorage.clear());

describe("паспорт без служебного", () => {
  it("заявка названа заявкой, подписал человек по имени, отпечаток короткий, номер запроса — кнопка", async () => {
    const page = await open({}, request);
    expect(await within(page).findByRole("heading", { level: 1, name: /Паспорт заявки на карту № 168/ })).toBeInTheDocument();
    expect(page.textContent).not.toMatch(/user_|tr_0c4bfe/);
    expect(page.textContent).not.toContain(FULL);
    expect(page.textContent).toContain(FULL.slice(0, 12));
    expect(page.textContent).toMatch(/ИП Кравченко О\. Н\., кнопкой в интернет-банке/);
    expect(page.textContent).toContain(t("passport.button_note"));
    expect(within(page).getByRole("button", { name: t("passport.trace_open") })).toHaveAttribute("title", "tr_0c4bfe5fb7a1d2d3");
  });

  it("пустых строк нет: ни прочерков, ни заголовков без содержимого", async () => {
    const page = await open({ requested_by: null, user_message: null, understood_as: null, trace_id: null, status_history: [] } as never, request);
    expect(page.textContent).not.toContain("—\n");
    const rows = Array.from(page.querySelectorAll(".passport__row:not([hidden])"));
    expect(rows.map((r) => r.querySelector("dt")?.textContent)).toEqual([t("passport.signed_by")]);
    for (const dd of rows.map((r) => r.querySelector("dd")!)) expect(dd.textContent?.trim()).not.toMatch(/^—?$/);
    // у заявки без получателя и суммы пояснения про имена нет
    expect(page.textContent).not.toContain(t("passport.names_note", {}));
  });

  it("платёж подписан кодом — без пояснения про кнопку", async () => {
    const page = await open({ confirmation: { by: "user_f99c74d1", method: "code", at: "2026-11-30T18:16:00+03:00" } } as never);
    expect(page.textContent).toMatch(/кодом из SMS/);
    expect(page.textContent).not.toContain(t("passport.button_note"));
  });
});

describe("печать одним листом", () => {
  it("входит — как есть; чуть длиннее — ужимается, но не мельче 9 пунктов; намного длиннее — листов больше, а не мельче", () => {
    expect(sheetScale(() => true)).toBe(1);
    expect(sheetScale((scale) => scale <= 0.94)).toBe(0.94);
    expect(sheetScale((scale) => scale <= MIN_SCALE)).toBe(MIN_SCALE);
    expect(sheetScale(() => false)).toBe(1);
    expect(14 * MIN_SCALE).toBeGreaterThanOrEqual(12); // 12 px = 9 pt
  });

  it("на бумагу не идут шаги, исходные данные и разметка ISO; заголовок проверок один", async () => {
    const page = await open({
      steps: [{ id: "s1", operation: "create_payment_draft", brief: "Подготовил", started_at: "2026-11-30T18:16:00+03:00", event_id: "e" }],
      facts: [{ id: "f1", label: "Останется на счёте", value: "4 749,20", raw: "4749.20", unit: "BYN", kind: "money" }],
      checks: [{ code: "limits", result: "passed", text: "Лимиты не превышены." }],
      iso: { version: "pain.001", label: "учебная выгрузка", rows: [{ field: "Сумма", element: "InstdAmt", rule: "" }] },
    } as never);
    const rows = Array.from(page.querySelectorAll(".passport__row"));
    const of = (title: string) => rows.find((r) => r.querySelector("dt")?.textContent === title);
    for (const title of [t("passport.steps"), t("passport.data_used"), t("passport.iso_title")]) expect(of(title)?.getAttribute("data-print"), title).toBe("no");
    for (const title of [t("passport.checks"), t("passport.signed_by"), t("passport.requested_by")]) expect(of(title)?.hasAttribute("data-print"), title).toBe(false);
    expect(page.textContent!.split(t("passport.checks")).length - 1).toBe(1);
  });

  it("исполненная справка: в паспорте — «Скачать справку»", async () => {
    const page = await open({}, { type: "request", title: "Заявка", payee: null, amount: null, fields: null, status: "EXECUTED", details: { kind: "certificate_turnover", date_from: "2026-01-01", date_to: "2026-11-30", language: "ru", fee: "0.00" } });
    expect(await within(page).findByRole("button", { name: t("sign.details.certificate_download") })).toBeInTheDocument();
    expect(page.textContent).toContain("01.01.2026–30.11.2026");
  });
});

// Круг 2 проверяющих, А-53 и Б-17: слова человека — дословно, метка модели («[СЧЁТ_7]») на экран человека не попадает.
const MASKED = {
  user_message: "ой не ему, [КОНТРАГЕНТ_2] 45 BYN",
  understood_as: "Платёж контрагенту",
  steps: [{ id: "s1", operation: "find_counterparty", title: "Контрагент", brief: "Нашёл контрагента: [КОНТРАГЕНТ_2], одно совпадение.", status: "ok", started_at: "2026-11-30T18:16:00+03:00", duration_ms: 1 }],
  facts: [
    { id: "f1", label: "Счёт получателя", value: "[СЧЁТ_7]", raw: "", kind: "text" },
    { id: "f2", label: "Получатель", value: "[КОНТРАГЕНТ_2]", raw: "", kind: "text" },
    { id: "f3", label: "Сумма платежа", value: "45,00", raw: "45.00", unit: "BYN", kind: "money" },
  ],
  assumptions: [{ kind: "other", text: "«ему» понял как [КОНТРАГЕНТ_1]." }],
  checks: [{ code: "limit", result: "passed", text: "Сумма для [КОНТРАГЕНТ_2] в пределах лимита." }],
} as unknown as Partial<PaymentPassport>;
const SAID = "ой не ему, нить-связи 45 рублей";
const forgotten = async () => {
  throw new ApiError(404, null, "нет");
};

describe("паспорт: слова человека и метки", () => {
  it("слова — дословно, а не переписанные", async () => {
    const page = await open(MASKED, {}, { turnWords: async () => ({ text: SAID }) });
    expect(await within(page).findByText(SAID)).toBeInTheDocument();
    expect(page.textContent).not.toContain("45 BYN»");
  });

  it("данные, проверки, шаги и допущения — с настоящими именами из своего же ответа", async () => {
    const page = await open(MASKED, {}, {
      turnWords: async () => ({ text: SAID }),
      getDocumentChecks: async () =>
        ({ document_id: "doc_57", fingerprint: FULL, stale: false, checks: [{ code: "limit", result: "passed", text: "Сумма для ООО «Нить-Связь» в пределах лимита." }],
          facts: [{ id: "f1", label: "Счёт получателя", value: "BY10XBRM30130000000000060007", raw: "", kind: "text" }] }) as never,
      getTurn: async () => ({ kind: "confirmation_required", trace_id: "tr_0c4bfe5fb7a1d2d3", session_id: "s", summary: "", assumptions: [{ kind: "other", text: "«ему» понял как ИП Гурко П. А." }],
        steps: [{ ...MASKED.steps![0], brief: "Нашёл контрагента: ООО «Нить-Связь», одно совпадение." }] }) as never,
    });
    for (const text of ["BY10XBRM30130000000000060007", "Нашёл контрагента: ООО «Нить-Связь», одно совпадение.", "«ему» понял как ИП Гурко П. А.", "Сумма для ООО «Нить-Связь» в пределах лимита."])
      expect(await within(page).findByText((_c, el) => el?.textContent?.trim().startsWith(text) === true && (el.children.length === 0 || el.tagName === "LI"))).toBeInTheDocument();
    expect(hasLabel(page.textContent)).toBe(false);
  });

  it("черновик с тех пор изменили (другой отпечаток) — числа из него в паспорт не идут", async () => {
    const page = await open(MASKED, {}, {
      getDocumentChecks: async () => ({ document_id: "doc_57", fingerprint: "другой", stale: true, checks: [], facts: [{ id: "f1", label: "Сумма платежа", value: "999,00", raw: "", unit: "BYN", kind: "money" }] }) as never,
    });
    expect(await within(page).findByText("45,00 BYN")).toBeInTheDocument();
    expect(page.textContent).not.toContain("999,00");
  });

  it("сервис перезапускали, имён взять негде — обычные слова, меток на экране всё равно нет", async () => {
    const page = await open(MASKED, {}, { turnWords: forgotten, getTurn: async () => null, getDocumentChecks: forgotten });
    expect(hasLabel(page.textContent)).toBe(false);
    expect(page.textContent).toContain("ой не ему, получатель");
    expect(page.textContent).not.toContain("Счёт получателя[");
  });

  it("«Какие проверки прошёл» — один раз", async () => {
    const page = await open(MASKED);
    expect(within(page).getAllByText(t("passport.checks"))).toHaveLength(1);
  });
});

// Круг 3 проверяющих, А29: «Кто попросил» — надпись кнопки вместо просьбы; «Как это уйдёт в банк» — элементы без значений.
describe("паспорт: с чего началось дело и что уйдёт в банк", () => {
  const BUTTON = "Услуги связи за ноябрь — как в прошлый раз";

  it("просьба — первая реплика дела, нажатая кнопка — отдельной строкой", async () => {
    const page = await open(MASKED, {}, { turnWords: async () => ({ text: BUTTON, asked: SAID, answers: ["45", BUTTON] }) });
    expect((await within(page).findByText(SAID)).closest("blockquote")).toBeTruthy();
    expect(await within(page).findByText(t("passport.clarified", { words: `«45», «${BUTTON}»` }))).toBeInTheDocument();
    expect(Array.from(page.querySelectorAll("blockquote")).map((q) => q.textContent)).toEqual([SAID]);
  });

  it("уточнений не было — строки нет", async () => {
    const page = await open(MASKED, {}, { turnWords: async () => ({ text: SAID, asked: SAID, answers: [] }) });
    await within(page).findByText(SAID);
    expect(page.textContent).not.toContain("Уточнили");
  });

  const ISO = { iso: { version: "pain.001", label: "учебная выгрузка", rows: [{ field: "Сумма", element: "CdtTrfTxInf/Amt/InstdAmt @Ccy", rule: "ISO 20022" }, { field: "Код назначения", element: "CdtTrfTxInf/Purp/Prtry", rule: "СПР" }] } } as Partial<PaymentPassport>;

  it("значения стоят рядом с элементами; пустое значение строку не портит", async () => {
    const page = await open(ISO, {}, { isoValues: async () => ({ values: { "CdtTrfTxInf/Amt/InstdAmt @Ccy": "45.00 BYN", "CdtTrfTxInf/Purp/Prtry": "" } }) });
    const value = await within(page).findByText("45.00 BYN");
    expect(value.closest("tr")).toHaveTextContent("CdtTrfTxInf/Amt/InstdAmt @Ccy");
    expect(within(page).getByText("CdtTrfTxInf/Purp/Prtry").closest("td")?.textContent).toBe("CdtTrfTxInf/Purp/Prtry");
  });

  it("сервис значений не дал — таблица прежняя", async () => {
    const page = await open(ISO, {}, { isoValues: forgotten });
    expect(await within(page).findByText("CdtTrfTxInf/Amt/InstdAmt @Ccy")).toBeInTheDocument();
  });
});

describe("журнал для человека", () => {
  it("его слова — дословно, остальное — без меток", async () => {
    const api: Api = createApi("mock");
    sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
    api.agent.turnWords = async () => ({ text: SAID });
    api.agent.getTrace = async () =>
      [
        { event_id: "e1", ts: "2026-11-30T18:16:00+03:00", event: "user_message", actor: "user", trace_id: "t", session_id: "s", input: { text: "ой не ему, [КОНТРАГЕНТ_2] 45 BYN" } },
        { event_id: "e2", ts: "2026-11-30T18:16:01+03:00", event: "tool_call", actor: "agent", tool: "find_counterparty", result_brief: "Нашёл контрагента: [КОНТРАГЕНТ_2], счёт [СЧЁТ_7].", trace_id: "t", session_id: "s" },
      ] as never;
    render(
      <SessionProvider api={api}>
        <MemoryRouter>
          <TraceJournal traceId="tr_1" />
        </MemoryRouter>
      </SessionProvider>,
    );
    expect(await screen.findByText(SAID)).toBeInTheDocument();
    expect(screen.getByText("Нашёл контрагента: получатель, счёт счёт.")).toBeInTheDocument();
    expect(hasLabel(document.body.textContent)).toBe(false);
  });
});

describe("метка → слово", () => {
  it.each([
    ["Платёж [КОНТРАГЕНТ_4] на [СЧЁТ_7]", "Платёж получатель на счёт"],
    ["[КОНТРАГЕНТ_2] и [КОНТРАГЕНТ_5], снова [КОНТРАГЕНТ_2]", "получатель 1 и получатель 2, снова получатель 1"],
    ["[ЧТОТО_1]", "личные данные"],
    ["обычный текст [не метка] № 57", "обычный текст [не метка] № 57"],
    ["", ""],
  ])("«%s» → «%s»", (text, words) => {
    expect(plainLabels(text)).toBe(words);
  });

  it("строка из одной метки — показывать нечего", () => {
    expect(onlyLabel("[СЧЁТ_7]")).toBe(true);
    expect(onlyLabel("счёт [СЧЁТ_7]")).toBe(false);
  });
});
