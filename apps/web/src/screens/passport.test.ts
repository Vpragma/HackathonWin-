import { describe, expect, it } from "vitest";
import type { PaymentPassport } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { labelResolver } from "./PassportScreen";

const doc = { id: "doc_1", number: "167", payee: { name: "ИП Ковалёв Сергей Михайлович", unp: "991000029", iban: "BY44XUCB30130000000200010001" } } as unknown as Document;
const passport = (over: Record<string, unknown>): PaymentPassport =>
  ({ document_id: "doc_1", document_number: "167", fingerprint: "fp", status: "EXECUTED", generated_at: "2026-11-25T10:00:00+03:00", ...over }) as unknown as PaymentPassport;

describe("паспорт платежа: имена вместо меток (пункт 2.26)", () => {
  it("одна метка контрагента и один получатель у документа банка — подставляется имя", () => {
    const named = labelResolver(passport({ user_message: "Заплати [КОНТРАГЕНТ_1] 800 за аренду", steps: [{ brief: "Нашёл контрагента: [КОНТРАГЕНТ_1], УНП [УНП_1]" }] }), doc);
    expect(named("Заплати [КОНТРАГЕНТ_1] 800 за аренду")).toBe("Заплати ИП Ковалёв Сергей Михайлович 800 за аренду");
    expect(named("УНП [УНП_1]")).toBe("УНП 991000029");
  });

  it("две разные метки контрагента — неоднозначно: имя не угадывается, на экране обычные слова", () => {
    const named = labelResolver(passport({ user_message: "Заплати [КОНТРАГЕНТ_1], как [КОНТРАГЕНТ_2]" }), doc);
    expect(named("Заплати [КОНТРАГЕНТ_1], как [КОНТРАГЕНТ_2]")).toBe("Заплати получатель 1, как получатель 2");
  });

  it("банк не ответил — обычные слова; счета не подставляются никогда (круг 2: метке модели на экране человека не место)", () => {
    const named = labelResolver(passport({ user_message: "Заплати [КОНТРАГЕНТ_1] на [СЧЁТ_1]" }), null);
    expect(named("Заплати [КОНТРАГЕНТ_1] на [СЧЁТ_1]")).toBe("Заплати получатель на счёт");
    expect(labelResolver(passport({ user_message: "[СЧЁТ_1]" }), doc)("[СЧЁТ_1]")).toBe("счёт");
    expect(named(null)).toBe("");
  });
});
