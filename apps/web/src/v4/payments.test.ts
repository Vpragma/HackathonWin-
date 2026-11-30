import { describe, expect, it } from "vitest";
import { signable } from "../components/BankRail";
import type { Document } from "../contracts/bank";
import { kindIcon, payeeShort, splitLegal } from "./PaymentsScreen";

const doc = (over: Partial<Document>): Document => ({ id: "d", number: "1", status: "DRAFT", currency: "BYN", created_at: "2026-11-25T10:00:00+03:00", fingerprint: "fp", ...over }) as Document;

describe("строки документов (12.15)", () => {
  it("имя получателя — без формы собственности и кавычек; у фонда и налоговой — ведомство, строка в одну линию", () => {
    expect(payeeShort("ООО «Белмебельторг»")).toBe("Белмебельторг");
    expect(payeeShort("ИП Ковалёв С. М.")).toBe("Ковалёв С. М.");
    expect(payeeShort("Отдел ФСЗН Ленинского района")).toBe("ФСЗН");
    expect(payeeShort("ИМНС по Ленинскому району")).toBe("ИМНС");
    expect(splitLegal("Связь-Онлайн")).toEqual({ form: null, short: "Связь-Онлайн" });
  });

  it("значок есть у каждой строки: буквы вместо значка нет ни у кого", () => {
    expect(kindIcon(doc({ type: "budget_payment" }))).toBe("cat-taxes");
    expect(kindIcon(doc({ fields: { purpose: "Аренда помещения" } as Document["fields"] }))).toBe("cat-rent");
    expect(kindIcon(doc({ payee: { name: "ООО «Белмебельторг»" } as Document["payee"] }))).toBe("cat-suppliers");
  });

  it("счёт «ждут подписи»: платёж на паузе антимошенника в него не входит и стоит последним", () => {
    const hold = { level: 2, signals: [], set_at: "", pause_s: 60, seconds_left: 60, can_sign: false } as unknown as Document["fraud_hold"];
    const { all, count } = signable([doc({ id: "a", fraud_hold: hold }), doc({ id: "b" }), doc({ id: "c", status: "EXECUTED" }), doc({ id: "d", status: "AWAITING_SIGNATURE" })]);
    expect(all.map((d) => d.id)).toEqual(["b", "d", "a"]);
    expect(count).toBe(2);
  });
});
