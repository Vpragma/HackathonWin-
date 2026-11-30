import { afterEach, describe, expect, it } from "vitest";
import { chooseBank } from "../bankChoice";
import { orderName } from "../bankb/docs";
import { docTitle } from "../components/docTitle";
import type { Document } from "../contracts/bank";
import { detailRows } from "./DocDetails";
import { docValues } from "./words";

// Круг 3 проверяющих, А13: «Действие с картой № 12» — блокировка это или лимит, и какая карта, на экране было не понять.

const doc = (action: string, title: string, details: Record<string, unknown> = {}) =>
  ({ id: "d", number: "12", type: "card_action", title, amount: null, currency: "BYN", fee: "0.00", details: { action, card_id: "card_1", card: "•• 7302", ...details } }) as unknown as Document;
const limit = doc("set_limit", "Лимит карты •• 7302: 500,00 BYN в день", { new_limit: "500.00" });
const block = doc("block", "Блокировка карты •• 7302", { reason: "Потерял" });
const plain = (x: string) => x.replace(/\u00a0/g, " ");

afterEach(() => chooseBank("a"));

describe.each(["a", "b"] as const)("банк %s", (bank) => {
  it("название — делом и картой", () => {
    chooseBank(bank);
    expect(plain(docTitle(limit))).toBe("Лимит карты •• 7302: 500,00 BYN в день № 12");
    expect(plain(docTitle(block))).toBe("Блокировка карты •• 7302 № 12");
  });

  it("строки карточки: что делаем, сумма лимита, какая карта", () => {
    chooseBank(bank);
    expect(detailRows(limit).map((r) => plain(`${r[0]}: ${r[1]}`))).toEqual(["Новый лимит по карте: 500,00 BYN в день", "Карта: •• 7302"]);
    expect(detailRows(block).map((r) => plain(`${r[0]}: ${r[1]}`))).toEqual(["Блокировка карты: •• 7302", "Карта: •• 7302", "Причина: Потерял"]);
  });

  it("в списке «Ждут подписи» — дело, а не «действие с картой»", () => {
    chooseBank(bank);
    expect(plain(orderName(limit))).toMatch(/лимит.*500,00 BYN/i);
    expect(plain(orderName(block))).toMatch(/Блокировка карты.*7302/);
  });
});

it("слова согласованы с делом: «блокировку карты», «новый лимит карты»", () => {
  expect(docValues(block).doc_acc).toBe("блокировку карты");
  expect(docValues(limit).doc_acc).toBe("новый лимит карты");
});

it("банк вида не назвал — прежнее общее слово, экран не ломается", () => {
  expect(docTitle({ type: "card_action", number: "12", title: "" } as unknown as Document)).toMatch(/№ 12$/);
  expect(detailRows({ type: "card_action", details: null } as unknown as Document)).toEqual([]);
});
