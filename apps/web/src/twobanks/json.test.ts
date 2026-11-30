import { describe, expect, it } from "vitest";
import { toB } from "../api/mock/twoBanks";
import { address, pretty, tokens } from "./json";
import { defaultIndex, indexOf, pickOf } from "./Wire";
import type { WireExchange } from "./types";

describe("запрос и ответ банка строками", () => {
  it("короткое — в одну строку, вложенное — лесенкой, порядок полей не меняется", () => {
    expect(pretty({ sum: { units: 80000, scale: 2 }, ccy: "BYN", rows: [] })).toEqual(["{", '  "sum": {"units": 80000, "scale": 2},', '  "ccy": "BYN",', '  "rows": []', "}"]);
    expect(pretty({ a: 1 })).toEqual(['{"a": 1}']);
    expect(pretty(null)).toEqual(["null"]);
    expect(pretty([])).toEqual(["[]"]);
  });

  it("собранное обратно равно исходному: ничего не потеряно и не добавлено", () => {
    const value = { ok: true, data: { rows: [{ id: "x", note: 'кавычка " и \\ черта', list: [1, "два", null, { n: -3.5 }] }, { "…": "ещё 23" }] } };
    expect(JSON.parse(pretty(value).join("\n"))).toEqual(value);
    expect(JSON.parse(pretty(value, 0, "", 10).join("\n"))).toEqual(value);
  });

  it("раскраска не меняет текст строки", () => {
    const line = '  "sum": {"units": -80000, "scale": 2}, "ok": true, "t": "a: \\"b\\" 5"';
    const parts = tokens(line);
    expect(parts.map((x) => x.text).join("")).toBe(line);
    expect(parts.filter((x) => x.kind === "key").map((x) => x.text)).toEqual(['"sum"', '"units"', '"scale"', '"ok"', '"t"']);
    expect(parts.filter((x) => x.kind === "number").map((x) => x.text)).toEqual(["-80000", "2"]);
    expect(parts.filter((x) => x.kind === "word").map((x) => x.text)).toEqual(["true"]);
    expect(parts.filter((x) => x.kind === "string").map((x) => x.text)).toEqual(['"a: \\"b\\" 5"']);
  });

  it("адрес — с параметрами, как ушёл в банк", () => {
    expect(address("/v1/accounts", {})).toBe("/v1/accounts");
    expect(address("/v1/documents", { limit: 5, status: ["DRAFT", "SIGNED"] })).toBe("/v1/documents?limit=5&status=DRAFT&status=SIGNED");
    expect(address("/v1/accounts", null)).toBe("/v1/accounts");
  });
});

describe("выбор обмена общий для двух банков", () => {
  const call = (n: number, operation: string, method = "GET", request: unknown = null, status = 200): WireExchange => ({ n, at: "", ms: 1, operation, method, path: "/", query: {}, request, status, response: {}, truncated: false });
  const a = [call(1, "list_accounts"), call(2, "search"), call(3, "search"), call(4, "create", "POST", { x: 1 }, 201)];
  const b = [call(1, "search"), call(2, "list_accounts"), call(3, "search"), call(4, "create", "POST", { x: 1 }, 201), call(5, "list_accounts")];

  it("сразу показан созданный документ, а без него — последний обмен", () => {
    expect(defaultIndex(a)).toBe(3);
    expect(defaultIndex(b)).toBe(3);
    expect(defaultIndex(a.slice(0, 3))).toBe(2);
    expect(defaultIndex([])).toBe(-1);
    expect(defaultIndex([call(1, "x"), call(2, "create", "POST", { x: 1 }, 422)])).toBe(1);
  });

  it("выбрали второй поиск в одном банке — второй поиск и в другом", () => {
    const pick = pickOf(a, 2);
    expect(pick).toEqual({ operation: "search", nth: 1 });
    expect(indexOf(a, pick)).toBe(2);
    expect(indexOf(b, pick)).toBe(2);
    expect(indexOf(b, pickOf(a, 0))).toBe(1);
  });

  it("такой операции в другом банке не было — там показан свой главный обмен", () => {
    expect(indexOf(a, { operation: "get_overdraft", nth: 0 })).toBe(3);
  });
});

describe("заглушка формата банка Б", () => {
  it("имена полей, деньги и статус — другие", () => {
    expect(toB({ amount: "800.00", currency: "BYN", status: "DRAFT", purpose_code: "2305", items: [{ iban: "BY", total_debit: "800.30" }] })).toEqual({
      sum: { units: 80000, scale: 2 },
      ccy: "BYN",
      state: "DOC_NEW",
      purposeCode: "2305",
      rows: [{ accountNo: "BY", totalDebit: { units: 80030, scale: 2 } }],
    });
  });
});
