import { describe, expect, it } from "vitest";
import { MissingTextValue, t, tAgent, tList } from ".";
import { docTitle } from "../components/docTitle";

describe("тексты из texts/", () => {
  it("подставляет имя банка из настроек", () => {
    expect(t("login.subtitle")).toContain("Учебный банк");
  });

  it("без нужной подстановки падает, а не показывает {doc_number}", () => {
    expect(() => t("sign.title")).toThrow(MissingTextValue);
    expect(t("sign.title", { doc_type: "Платёжное поручение", doc_number: "57" })).not.toMatch(/[{}]/);
  });

  it("вид документа без названия в texts/ показывается как «Документ»", () => {
    expect(docTitle({ type: "payment_order", number: "57" })).toBe(`${t("sign.doc_types.payment_order")} № 57`);
    expect(docTitle({ type: "unknown_kind" as never, number: "3" })).toBe(`${t("sign.doc_types.other")} № 3`);
  });

  it("читает списки и статусы документа", () => {
    expect(tList("chat.suggestions").length).toBeGreaterThan(0);
    expect(tAgent("doc_status.EXECUTED.label")).toBeTruthy();
  });
});
