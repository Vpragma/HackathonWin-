import { describe, expect, it } from "vitest";
import ui from "../../../../texts/ui.ru.json";
import { t } from "../texts";
import { docValues, docWord } from "./words";

// Документ всегда называется своим видом (круг живых проверяющих, А4): по всем видам документов обоих банков.

type Doc = Parameters<typeof docWord>[0];
const doc = (type: string, title = "", kind = ""): Doc => ({ type: type as Doc["type"], title, details: kind ? { kind } : {} });

const TYPES = Object.keys(ui.sign.doc_types);
/** Здесь слово «платёж» и есть вид документа. */
const MONEY = new Set(["payment_order", "budget_payment", "payment_batch", "payment_schedule"]);
const KINDS = ["", "certificate_balance", "certificate_account", "card_order", "tariff_change", "overdraft_change"];

/** Все фразы экрана, в которых назван документ. */
function phrases(d: Doc): string[] {
  const words = docValues(d);
  return [
    t("actions.passport", words),
    t("actions.cancel_doc", words),
    t("sign.card.cancel_signing", words),
    t("sign.card.attempts_exceeded", words),
    t("sign.errors.code_expired", words),
    t("sign.errors.wrong_code", { ...words, attempts: "2" }),
    t("sign.result.signed", words),
    t("sign.result.cancelled", words),
    t("sign.result.cancel_confirm_title", words),
    t("sign.result.cancel_confirm_yes", words),
    t("sign.result.cancel_confirm_text", { ...words, doc_number: "167" }),
    t("sign.card.edit_prefill", { ...words, doc_number: "167" }),
    t("sign.card.prepare_again_message", { ...words, doc_number: "167" }),
    t("sign.path.why_rejected_message", { ...words, doc_number: "167" }),
    t("passport.title", { ...words, doc_number: "167" }),
    t("passport.names_note", words),
    t("dash.insight.rejected_title", { ...words, doc_number: "167" }),
    t("chat.suggest.document", { ...words, doc_number: "167" }),
  ];
}

describe("документ называется своим видом", () => {
  it.each(TYPES)("%s: слово есть во всех формах", (type) => {
    const w = docWord(doc(type));
    expect([w.nom, w.gen, w.dat, w.acc].every(Boolean)).toBe(true);
    if (type !== "other") expect(w.nom).not.toBe("документ");
  });

  it.each(TYPES.filter((x) => !MONEY.has(x)))("%s — не «платёж» ни в одной фразе экрана", (type) => {
    for (const kind of type === "request" ? KINDS : [""]) {
      for (const text of phrases(doc(type, "", kind))) expect(text, `${type} ${kind}`).not.toMatch(/плат[её]ж/i);
    }
  });

  it("названия второго банка — его словами", () => {
    expect(docWord(doc("payment_order", "Платёжная инструкция")).dat).toBe("инструкции");
    expect(docWord(doc("budget_payment", "Инструкция в бюджет")).acc).toBe("инструкцию");
    expect(docWord(doc("salary", "Зарплатный реестр")).gen).toBe("реестра");
    expect(docWord(doc("own_transfer", "Внутренний перевод")).nom).toBe("перевод");
    for (const kind of ["overdraft_change", "certificate_balance"]) expect(docWord(doc("request", "Обращение в банк", kind)).dat).toBe("обращению");
    for (const d of [doc("payment_order", "Платёжная инструкция"), doc("request", "Обращение в банк")]) {
      for (const text of phrases(d)) expect(text).not.toMatch(/платежа|платёж\b|платежу/i);
    }
  });

  it("снимки 9, 12 и 20: паспорт заявки, назад к справке, справка не подписана", () => {
    expect(t("passport.title", { ...docValues(doc("request", "Заявка", "card_order")), doc_number: "168" })).toBe("Паспорт заявки на карту № 168");
    const spravka = docValues(doc("request", "Справка", "certificate_balance"));
    expect(t("sign.card.cancel_signing", spravka)).toBe("Назад к справке");
    expect(t("sign.card.attempts_exceeded", spravka)).toBe("Попытки закончились. Справка не подписана — запросите новый код.");
  });
});
