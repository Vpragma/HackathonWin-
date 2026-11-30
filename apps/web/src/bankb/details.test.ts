import { describe, expect, it } from "vitest";
import { docTitle } from "../components/docTitle";
import { chooseBank } from "../bankChoice";
import type { Document } from "../contracts/bank";
import { detailRows } from "../sign/DocDetails";
import { rateLine } from "./CardsScreen";
import { orderName } from "./docs";

const doc = (details: Record<string, unknown>, extra: Partial<Document> = {}): Document => ({
  id: "doc_1", number: "26110024", type: "request", title: "Обращение в банк", status: "DRAFT", currency: "BYN", created_at: "2026-11-30T10:00:00+03:00", fingerprint: "f", details, ...extra,
});
const plain = (rows: ReturnType<typeof detailRows>) => rows.map(([label, value]) => `${label}: ${value.replace(/ /g, " ")}`);

describe("документы второго банка в карточке подписи", () => {
  it("новый лимит овердрафта: сколько станет и сколько было — из документа банка", () => {
    expect(plain(detailRows(doc({ kind: "overdraft_change", new_limit: "5000.00", old_limit: "3000.00", rate_percent: "13.9" })))).toEqual([
      "Новый лимит овердрафта: 5 000,00 BYN вместо 3 000,00 BYN",
      "Ставка: 13,9 % годовых",
    ]);
    expect(plain(detailRows(doc({ kind: "overdraft_change", new_limit: "0.00" })))).toEqual(["Новый лимит овердрафта: 0,00 BYN"]);
    expect(detailRows(doc({ kind: "overdraft_change" }))).toEqual([]);
  });

  it("в списке инструкций первой строкой — получатель, у заявки без получателя — её суть", () => {
    const say = (d: Document) => orderName(d).replace(/ /g, " ");
    expect(say(doc({}, { payee: { id: "cp", name: "ООО «Чистый круг»", unp: null, iban: "", bic: "", bank_name: "" } }))).toBe("ООО «Чистый круг»");
    expect(say(doc({ kind: "overdraft_change", new_limit: "5000.00", old_limit: "3000.00" }))).toBe("Новый лимит овердрафта: 5 000,00 BYN вместо 3 000,00 BYN");
    expect(say(doc({ kind: "card_order", title: "Карта «Тропинка»" }))).toBe("Карта «Тропинка»");
    expect(say(doc({}, { type: "salary", title: "Зарплатный реестр" }))).toBe("Зарплатный реестр");
  });

  it("название документа берётся из данных банка только у того банка, который называет их сам", () => {
    const order = { type: "payment_order" as const, number: "26110047", title: "Платёжная инструкция" };
    expect(docTitle(order)).toBe("Платёжное поручение № 26110047");
    chooseBank("b");
    try {
      expect(docTitle(order)).toBe("Платёжная инструкция № 26110047");
      // банк название не прислал — общее, а не пустота
      expect(docTitle({ ...order, title: "" })).toBe("Платёжное поручение № 26110047");
    } finally {
      chooseBank("a");
    }
  });
});

describe("карты второго банка", () => {
  const card = (rates: Record<string, string>) => ({ id: "c", title: "Карта «Тропинка»", monthly_fee: "3.90", free_from: null, base_rate: "1.0", rates, monthly_cap: "35.00", note: "" }) as Parameters<typeof rateLine>[0];

  it("за что и сколько возвращает: категории через запятую, со строчной; без категорий — на всё", () => {
    expect(rateLine(card({ fuel: "4.0", transport: "3.0" })).replace(/ /g, " ")).toBe("Топливо 4 %, транспорт и такси 3 %");
    expect(rateLine(card({})).replace(/ /g, " ")).toBe("1 % на все покупки");
  });
});
