import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import type { Handoff, HandoffFull } from "./types";
import { at } from "./text";
import { ClientsSection } from "./Check";
import { DeskProvider, type Desk } from "./ui";
import { byClient, docState, QueueSection } from "./Watch";

// Очередь обращений (круг 2 проверяющих, 48 и 49): один клиент — одна строка; переписка — та, что видел клиент; причина под
// «пальцем вниз» видна; на телефоне список сверху, а не «слева».


const item = (id: string, over: Partial<Handoff> = {}): Handoff => ({
  id, session_id: `ses_${id}`, client_id: "cl_guest3", name: "Гость 3", user: "user_1", channel: "web", reason: "asked", summary: "Клиент просит человека",
  at: "2026-11-30T21:41:00+03:00", status: "waiting", operator: "", messages_count: 0, ...over,
});
const full: HandoffFull = {
  ...item("h1"), messages: [], mine: false,
  documents: [{ number: "173", status: "CANCELLED", status_text: "отменён", status_at: "2026-11-30T21:45:00+03:00" }, { number: "174", status: "DRAFT", status_text: "черновик" }, { number: "175" }],
  talk: [
    {
      trace_id: "tr_1", question: "нужна справка", at: "2026-11-30T21:40:00+03:00", answer: "Справка готова: обороты за ноябрь. Скачать её можно кнопкой в карточке.",
      shown: { kind: "confirmation_required", summary: "Справка готова: обороты за ноябрь. Скачать её можно кнопкой в карточке.", pending_action: { document_number: "173" } } as never,
      rating: { value: "bad", comment: "я только спросил, а он отменил платёж" },
    },
    { trace_id: "tr_2", question: "погоду", at: "2026-11-30T21:40:30+03:00", answer: "", shown: { kind: "refusal", summary: "", refusal: { code: "out_of_scope", text: "Погоду не знаю." } } as never },
    {
      trace_id: "tr_3", question: "кому", at: "2026-11-30T21:40:40+03:00", answer: "Кому платим?",
      shown: { kind: "clarification", summary: "Кому платим?", options: [{ id: "o1", label: "ИП Гурко П. А." }] } as never,
    },
  ],
};

function open(items: Handoff[], id = "") {
  const desk = { api: { handoffs: async () => ({ items }), handoff: async () => full }, header: { now: "2026-11-30T21:50:00+03:00", me: { rights: ["answer"], sections: ["queue"] } }, open: vi.fn(), reload: vi.fn() };
  render(
    <DeskProvider value={desk as unknown as Desk}>
      <QueueSection query={new URLSearchParams(id ? `id=${id}` : "")} />
    </DeskProvider>,
  );
}

beforeEach(() => vi.useRealTimers());
afterEach(() => vi.restoreAllMocks());

describe("очередь", () => {
  it("один клиент — одна строка, сколько у него разговоров — сказано", async () => {
    open([item("h1"), item("h2"), item("h3", { client_id: "cl_main", user: "user_2", name: "Ольга Кравченко" })]);
    const rows = await screen.findAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Гость 3");
    expect(rows[0]).toHaveTextContent(at("queue.talks", { n: "2" }));
    expect(rows[1]).not.toHaveTextContent(at("queue.talks", { n: "1" }));
  });

  it("порядок — как у сервера: самое срочное обращение клиента первым", () => {
    expect(byClient([item("a"), item("b", { client_id: "x" }), item("c")]).map((g) => g.map((h) => h.id))).toEqual([["a", "c"], ["b"]]);
  });

  it("внутри обращения — остальные разговоры того же клиента", async () => {
    open([item("h1"), item("h2", { status: "closed", at: "2026-11-30T20:10:00+03:00" })], "h1");
    const group = await screen.findByRole("group", { name: at("queue.more_talks") });
    expect(within(group).getAllByRole("button")).toHaveLength(2);
  });

  it("«слева» не говорится: на телефоне список сверху", async () => {
    open([item("h1")]);
    expect(await screen.findByText(at("queue.choose"))).toBeInTheDocument();
    expect(at("queue.choose")).not.toMatch(/слева|справа/);
  });
});

describe("переписка — та, что видел клиент", () => {
  it("видимые слова, под ними свёрнутое «Подробнее», документ и кнопки", async () => {
    open([item("h1")], "h1");
    expect(await screen.findByText("Справка готова.")).toBeInTheDocument();
    const more = screen.getByText(at("queue.under_more")).closest("details")!;
    expect(more).not.toHaveAttribute("open");
    expect(more).toHaveTextContent("обороты за ноябрь");
    expect(screen.getByText(at("queue.document", { number: "173" }))).toBeInTheDocument();
    expect(screen.getByText(at("queue.buttons", { names: "«ИП Гурко П. А.»" }))).toBeInTheDocument();
  });

  it("отказ виден словами, а не пустотой", async () => {
    open([item("h1")], "h1");
    expect(await screen.findByText("Погоду не знаю.")).toBeInTheDocument();
  });

  it("причина под «пальцем вниз» стоит у того ответа, к которому она", async () => {
    open([item("h1")], "h1");
    const said = await screen.findByText((_c, el) => el?.tagName === "P" && el.textContent === `${at("queue.rated_bad")}: «я только спросил, а он отменил платёж»`);
    expect(said.closest("li")).toHaveTextContent("нужна справка");
  });
});

// Круг 3 проверяющих, А33: «Подготовленные документы: № 178» и «ждёт подписи» — а клиент его уже отменил.
describe("что с документами сейчас", () => {
  it("по ответу банка: отменён — отменён, ждёт — ждёт, банк молчит — так и сказано", async () => {
    open([item("h1")], "h1");
    expect((await screen.findByText(at("journal.document", { number: "173" }))).closest("p")).toHaveTextContent(/отменён, /);
    expect(screen.getByText(at("journal.document", { number: "174" })).closest("p")).toHaveTextContent(at("journal.document_waiting"));
    expect(screen.getByText(at("journal.document", { number: "175" })).closest("p")).toHaveTextContent(at("journal.document_unknown"));
  });

  it.each([
    [{ status: "AWAITING_SIGNATURE", status_text: "ждёт подписи" }, at("journal.document_waiting")],
    [{ status: "EXECUTED", status_text: "исполнен" }, "исполнен"],
    [{ status: "CANCELLED", status_text: "" }, "CANCELLED"],
    [{ status: "" }, at("journal.document_unknown")],
  ])("%o → «%s»", (doc, words) => {
    expect(docState(doc)).toBe(words);
  });
});

// С18: дома гостей нет, а пульт спрашивал о них раз в десять секунд — в консоли копились 404.
describe("клиенты: вход гостей", () => {
  it.each([
    [false, 0],
    [true, 1],
  ])("сайт по ссылке: %s — запросов о гостях: %i", async (site, calls) => {
    const guestEntry = vi.fn(async () => ({ open: true, count: 2, limit: 60 }));
    const desk = { api: { guestEntry, clients: async () => ({ items: [] }), changes: async () => ({ items: [] }) }, header: { public: site, pending: [], now: "2026-12-01T00:00:00+03:00", me: { rights: ["clients"], sections: ["clients"] } }, open: vi.fn(), reload: vi.fn() };
    render(
      <DeskProvider value={desk as unknown as Desk}>
        <ClientsSection />
      </DeskProvider>,
    );
    await new Promise((r) => setTimeout(r, 50));
    expect(guestEntry).toHaveBeenCalledTimes(calls);
  });
});
