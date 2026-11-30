import { describe, expect, it } from "vitest";
import { createApi } from "./api";
import { CAPS, OVERDRAFT } from "./api/mock/caps";
import { chooseBank } from "./bankChoice";
import { choiceTitle, feature, hasAny, hasFeature, parseCaps, parseOverdraft, requiredField } from "./bankCaps";

// Договор work/helpers/bank-b-contract.md, раздел 5: что показать, экран узнаёт из возможностей банка.
describe("возможности банка", () => {
  const a = parseCaps(CAPS.a);
  const b = parseCaps(CAPS.b);

  it("разбирает ответ обоих банков", () => {
    expect(a?.bank).toEqual({ name: "Банк Вежа", code: "XUCB", bic: "XUCBBY2X" });
    expect(b?.bank).toEqual({ name: "Банк Брама", code: "XBRM", bic: "XBRMBY2X" });
    expect(a?.limits).toEqual({ single: "20000.00", daily: "30000.00", monthly: "150000.00", currency: "BYN" });
    expect(b?.limits).toEqual({ single: "3000.00", daily: "6000.00", monthly: null, currency: "BYN" });
    expect(b?.numbering).toEqual({ text: "год, месяц и порядковый номер", example: "26110047" });
    expect(b?.documents.payment_order).toBe("Платёжная инструкция");
    expect(b?.fees.find((f) => f.code === "PAY_OTHER_BANK")?.text).toBe("0,20 % от суммы, от 0,90 до 15,00 BYN");
  });

  it("что есть и чего нет, говорит сам банк", () => {
    for (const key of ["deposits", "fx", "credits"]) {
      expect(hasFeature(a, key), `банк А, ${key}`).toBe(true);
      expect(hasFeature(b, key), `банк Б, ${key}`).toBe(false);
    }
    expect(hasFeature(a, "overdraft")).toBe(false);
    expect(hasFeature(b, "overdraft")).toBe(true);
    expect(feature(b, "deposits")).toMatchObject({ genitive: "депозитов", instead: ["overdraft", "cards", "tariff_plans"] });
    expect(hasAny(b, ["deposits", "cards"])).toBe(true);
    expect(hasAny(b, ["deposits", "credits"])).toBe(false);
    expect(hasAny(b)).toBe(true);
  });

  it("банк не сказал — привычное показываем, редкое нет", () => {
    expect(hasFeature(null, "deposits")).toBe(true);
    expect(hasFeature(null, "overdraft")).toBe(false);
    const short = parseCaps({ bank: {}, features: [{ key: "cards", available: false }] });
    expect(hasFeature(short, "cards")).toBe(false);
    expect(hasFeature(short, "payments")).toBe(true);
    expect(hasFeature(short, "overdraft")).toBe(false);
  });

  it("обязательное поле и его значения", () => {
    expect(requiredField(b, "purpose_code", "payment_order")?.choices).toHaveLength(5);
    expect(requiredField(b, "purpose_code", "salary")).toBeNull();
    expect(requiredField(a, "purpose_code", "payment_order")).toBeNull();
    expect(choiceTitle(b, "purpose_code", "2305")).toBe("Аренда");
    expect(choiceTitle(b, "purpose_code", "0000")).toBe("");
  });

  it("мусор не ломает экран: не список возможностей — нет сведений, чужие поля и кривые суммы отброшены", () => {
    for (const bad of [null, undefined, "", "<html>", [], {}, { bank: {} }, { features: [] }, { bank: "x", features: [] }]) expect(parseCaps(bad)).toBeNull();
    const caps = parseCaps({
      bank: { name: "Банк", code: 7 },
      features: [{ key: "payments", available: "да" }, { title: "без ключа", available: true }, null, "x"],
      fees: [{ code: "A" }, { code: "B", title: "Б", text: "1,00 BYN" }, 5],
      limits: { single: 20000, daily: "много", monthly: "", currency: null },
      required_fields: [{ title: "без поля" }, { field: "purpose_code", choices: "x" }],
      documents: { payment_order: 5, salary: "", other: "Документ" },
    });
    expect(caps).toEqual({
      bank: { name: "Банк", code: "7", bic: "" },
      features: [{ key: "payments", title: "", genitive: "", available: false, instead: [], ask: "" }],
      fees: [{ code: "B", title: "Б", text: "1,00 BYN" }],
      limits: { single: null, daily: null, monthly: null, currency: "BYN" },
      required_fields: [{ field: "purpose_code", title: "", documents: [], choices: [] }],
      documents: { payment_order: "5", other: "Документ" },
      numbering: { text: "", example: "" },
    });
  });

  it("овердрафт: суммы по договору или ничего", () => {
    expect(parseOverdraft(OVERDRAFT.b)).toMatchObject({ limit: "3000.00", used: "0.00", available: "3000.00", max_limit: "8000.00", rate_percent: "13.9", debt_due: null, status: "active" });
    expect(parseOverdraft(OVERDRAFT.a)).toBeNull();
    expect(parseOverdraft({ limit: 3000, used: "0.00", available: "3000.00", max_limit: "8000.00" })).toBeNull();
  });
});

describe("два банка на заглушке", () => {
  it("каждый вызов идёт в тот банк, куда вошёл человек", async () => {
    const api = createApi("mock");
    const login = await api.bank.demoLogin("main");
    expect(login.client.short_name).toBe("ИП Кравченко О. Н.");
    expect((await api.bank.capabilities(login.access_token))?.bank.code).toBe("XUCB");
    expect(await api.bank.overdraft(login.access_token)).toBeNull();
    chooseBank("b");
    try {
      const second = await api.bank.demoLogin("main");
      expect(second.client.short_name).toBe("ИП Жданович Е. С.");
      expect((await api.bank.capabilities(second.access_token))?.bank.code).toBe("XBRM");
      expect((await api.bank.overdraft(second.access_token))?.limit).toBe("3000.00");
      expect((await api.bank.listAccounts(second.access_token)).map((x) => x.title)).toEqual(["Текущий счёт BYN"]);
      expect((await api.money.tariffPlans(second.access_token)).map((x) => x.title)).toEqual(["Калитка", "Ворота", "Крепость"]);
    } finally {
      chooseBank("a");
    }
  });
});
