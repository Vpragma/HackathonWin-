import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { createApi, type Api } from "../api";
import type { BatchRow } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { BatchRows, batchLines, leftRows } from "./BatchRows";
import { OrderPrint } from "./DocDetails";
import { SignatureCard } from "./SignatureCard";

const ITEMS = [
  { counterparty_id: "cp_a", amount: "410.00", purpose: "Стекло по счёту № 64" },
  { counterparty_id: "cp_b", amount: "1250.50", purpose: "Связь за ноябрь" },
];
const PAYEES = [
  { id: "cp_a", name: "ЧУП «Стеклодекор»", unp: "993000092", iban: "BY00", bic: "X" },
  { id: "cp_b", name: "ООО «Связь-Онлайн»", unp: "993000134", iban: "BY01", bic: "X" },
];
const ROWS: BatchRow[] = [
  { row: 2, taken: true, payee_text: "ЧУП «Стеклодекор»", amount_text: "410,00", purpose_text: "Стекло", note_text: "", level: "ok" },
  { row: 3, taken: true, payee_text: "ООО «Связь-Онлайн»", amount_text: "1 250,50", purpose_text: "Связь", note_text: "новый получатель", level: "warning" },
  { row: 4, taken: false, payee_text: "ООО «ЛакКраска»", amount_text: "50,00", purpose_text: "", note_text: "счёт не тот, что в справочнике", level: "failed" },
  { row: 5, taken: false, payee_text: "", amount_text: "сто", purpose_text: "", note_text: "сумма не читается", level: "warning" },
];

function batch(over: Partial<Document> = {}): Document {
  return {
    id: "doc_b", number: "170", type: "payment_batch", status: "DRAFT", currency: "BYN", amount: "1660.50", fee: "1.20", total_debit: "1661.70",
    fingerprint: "fp_b", fingerprint_short: "FFFF-0001", created_at: "2026-11-25T10:00:00+03:00", created_via: "agent", confirmation: "code",
    details: { items: ITEMS, payees: PAYEES, count: 2 },
    ...over,
  } as unknown as Document;
}

async function loggedIn(): Promise<Api> {
  const api = createApi("mock");
  api.mock!.streamDelayMs = 0;
  sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
  return api;
}

function wrap(api: Api, node: React.ReactNode) {
  return render(
    <SessionProvider api={api}>
      <MemoryRouter>{node}</MemoryRouter>
    </SessionProvider>,
  );
}

const plain = (text: string | null | undefined) => (text ?? "").replace(/ /g, " ");

describe("строки пакета в карточке подписи", () => {
  it("кому, сколько и за что — из документа банка; от помощника только номер строки и пометка", () => {
    const lies = ROWS.map((r) => ({ ...r, payee_text: "ООО «Подставная фирма»", amount_text: "99 999,00", purpose_text: "обман" }));
    const lines = batchLines(batch(), lies);
    expect(lines.map((l) => [l.row, l.payee, plain(l.amount), l.purpose, l.note])).toEqual([
      [2, "ЧУП «Стеклодекор»", "410,00 BYN", "Стекло по счёту № 64", ""],
      [3, "ООО «Связь-Онлайн»", "1 250,50 BYN", "Связь за ноябрь", "новый получатель"],
    ]);
  });

  it("состав пакета другой — номера строк и пометки помощника не приклеиваются к чужим платежам", () => {
    const lines = batchLines(batch({ details: { items: ITEMS.slice(0, 1), payees: PAYEES } } as Partial<Document>), ROWS);
    expect(lines).toHaveLength(1);
    expect(lines[0].row).toBeNull();
    expect(lines[0].note).toBe("");
  });

  it("таблица: платежи пакета и отдельно то, что не вошло, с причиной", () => {
    render(<BatchRows doc={batch()} rows={ROWS} />);
    const table = screen.getByRole("table", { name: t("sign.batch.title", { count: "2" }) });
    expect(within(table).getByText("ЧУП «Стеклодекор»")).toBeInTheDocument();
    expect(within(table).getByText("новый получатель")).toBeInTheDocument();
    expect(table.textContent).not.toContain("ЛакКраска");
    const left = screen.getByRole("group", { name: t("sign.batch.left_title", { count: "2" }) });
    expect(within(left).getByText("счёт не тот, что в справочнике").closest(".batch__note")).toHaveAttribute("data-level", "failed");
    expect(within(left).getByText("сумма не читается")).toBeInTheDocument();
    expect(within(left).getByText(t("sign.batch.row", { row: "5" }))).toBeInTheDocument();
    expect(leftRows(ROWS).map((r) => r.row)).toEqual([4, 5]);
  });

  it("длинный пакет свёрнут: первые строки и «показать все» с числом", async () => {
    const user = userEvent.setup();
    const items = Array.from({ length: 30 }, (_, i) => ({ counterparty_id: "cp_a", amount: `${i + 1}.00`, purpose: `Платёж ${i + 1}` }));
    render(<BatchRows doc={batch({ details: { items, payees: PAYEES } } as Partial<Document>)} />);
    expect(screen.getAllByRole("row")).toHaveLength(1 + 6);
    await user.click(screen.getByRole("button", { name: t("sign.batch.show_all", { count: "30" }) }));
    expect(screen.getAllByRole("row")).toHaveLength(1 + 30);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("скрытые символы в тексте файла видны меткой, разметка остаётся текстом", () => {
    const items = [{ counterparty_id: "cp_a", amount: "1.00", purpose: "Оплата‮ <b>жирно</b>" }];
    const { container } = render(<BatchRows doc={batch({ details: { items, payees: PAYEES } } as Partial<Document>)} />);
    expect(container.querySelector("b")).toBeNull();
    expect(container.querySelector("[data-hidden-chars]")).not.toBeNull();
    expect(container.textContent).not.toContain("‮");
  });

  it("у обычного платежа и у пустого пакета таблицы нет", () => {
    const { container, rerender } = render(<BatchRows doc={batch({ type: "payment_order" } as Partial<Document>)} rows={[]} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<BatchRows doc={batch({ details: {} } as Partial<Document>)} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("в карточке подписи: строки видны, а устаревшие пометки — нет", async () => {
    const api = await loggedIn();
    const doc = batch();
    api.bank.getDocument = async () => doc;
    const checks = { document_id: "doc_b", fingerprint: "fp_b", checks: [], facts: [], stale: false, file_fields: ["sheet"], uncertain_fields: [], attachment_id: null, rows: ROWS };
    const spy = vi.fn(async () => checks);
    api.agent.getDocumentChecks = spy as unknown as Api["agent"]["getDocumentChecks"];
    const first = wrap(api, <SignatureCard documentId="doc_b" />);
    expect(await screen.findByText(t("sign.batch.left_title", { count: "2" }))).toBeInTheDocument();
    expect(screen.getByText("ООО «Связь-Онлайн»")).toBeInTheDocument();
    first.unmount();

    spy.mockImplementation(async () => ({ ...checks, stale: true }));
    wrap(api, <SignatureCard documentId="doc_b" />);
    expect(await screen.findByText("ООО «Связь-Онлайн»")).toBeInTheDocument();
    expect(screen.queryByText("новый получатель")).toBeNull();
    expect(screen.queryByText(t("sign.batch.left_title", { count: "2" }))).toBeNull();
  });

  it("файл ведомости сохраняется, а не открывается страницей", async () => {
    const api = await loggedIn();
    api.bank.getDocument = async () => batch();
    api.agent.getDocumentChecks = (async () => ({
      document_id: "doc_b", fingerprint: "fp_b", checks: [], facts: [], stale: false, file_fields: ["sheet"], uncertain_fields: [], attachment_id: "att_1", rows: ROWS,
    })) as unknown as Api["agent"]["getDocumentChecks"];
    api.agent.getAttachment = async () => new Blob(["a;b"], { type: "text/csv" });
    const create = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:sheet");
    wrap(api, <SignatureCard documentId="doc_b" />);
    const link = await screen.findByRole("link", { name: t("sign.file.open_sheet") });
    expect(link).toHaveAttribute("download", `${t("sign.file.sheet_name")}.csv`);
    expect(link).not.toHaveAttribute("target");
    create.mockRestore();
  });
});

describe("«Распечатать» рядом с ISO 20022", () => {
  it("спрашивает у банка PDF этого документа по пропуску человека", async () => {
    const api = await loggedIn();
    const user = userEvent.setup();
    const file = vi.fn(async (_token: string, _url: string) => new Blob(["%PDF"], { type: "application/pdf" }));
    api.money.file = file;
    const create = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:order");
    wrap(api, <OrderPrint doc={batch({ id: "doc_57", number: "57", type: "payment_order" } as Partial<Document>)} />);
    expect(screen.getByText(t("sign.details.order_training"))).toBeInTheDocument(); // «учебная форма» — на экране
    await user.click(screen.getByRole("button", { name: t("sign.details.order_print") }));
    await waitFor(() => expect(file).toHaveBeenCalledTimes(1));
    expect(file.mock.calls[0][0]).toBe("mock-access-main");
    expect(file.mock.calls[0][1]).toMatch(/\/documents\/doc_57\/order\.pdf$/);
    create.mockRestore();
  });

  it("банк не отдал файл — понятная строка, а не тишина", async () => {
    const api = await loggedIn();
    const user = userEvent.setup();
    api.money.file = async () => {
      throw new Error("404");
    };
    wrap(api, <OrderPrint doc={batch({ type: "budget_payment" } as Partial<Document>)} />);
    await user.click(screen.getByRole("button", { name: t("sign.details.order_print") }));
    expect(await screen.findByRole("alert")).toHaveTextContent(t("money.file_error"));
  });

  it.each(["payment_batch", "request", "card_action", "salary"])("у документа «%s» бумажной формы нет", async (type) => {
    const api = await loggedIn();
    const { container } = wrap(api, <OrderPrint doc={batch({ type } as Partial<Document>)} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("в карточке документа стоит рядом с ISO 20022", async () => {
    const api = await loggedIn();
    wrap(api, <SignatureCard documentId="doc_57" expectedFingerprint="fp_57_v1" />);
    const print = await screen.findByRole("button", { name: t("sign.details.order_print") });
    const iso = screen.getByRole("button", { name: t("sign.details.iso_download", { standard: "ISO 20022 (pain.001)" }) });
    expect(print.closest(".sign-card__iso")?.nextElementSibling).toBe(iso.closest(".sign-card__iso"));
  });
});
