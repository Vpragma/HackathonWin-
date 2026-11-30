import { describe, expect, it } from "vitest";
import { CAPS } from "../api/mock/caps";
import { REPORT } from "../api/mock/twoBanks";
import { parseCaps } from "../bankCaps";
import { differences, plural, reportLine, type GroupKey } from "./differences";

// Договор work/helpers/bank-b-contract.md, раздел 8: в таблице нет ни одного числа, вписанного руками.
const a = parseCaps(CAPS.a)!;
const b = parseCaps(CAPS.b)!;
const groups = differences(a, b, REPORT);
const rows = (key: GroupKey) => groups.find((g) => g.key === key)?.rows ?? [];
const row = (key: GroupKey, what: string) => rows(key).find((r) => r.what === what);

describe("таблица отличий", () => {
  it("разделы по порядку, пустых нет", () => {
    expect(groups.map((g) => g.key)).toEqual(["format", "products", "fees", "limits", "fields", "documents"]);
    expect(groups.every((g) => g.rows.length > 0)).toBe(true);
  });

  it("одинакового в таблице нет", () => {
    for (const g of groups) for (const r of g.rows) expect(r.a, `${g.key}: ${r.what}`).not.toBe(r.b);
    expect(row("products", "Платежи")).toBeUndefined();
  });

  it("продукты — чего в каком банке нет", () => {
    expect(row("products", "Депозиты")).toEqual({ what: "Депозиты", a: "есть", b: "нет" });
    expect(row("products", "Покупка и продажа валюты")).toMatchObject({ a: "есть", b: "нет" });
    expect(row("products", "Овердрафт к счёту")).toMatchObject({ a: "нет", b: "есть" });
  });

  it("комиссия, пределы, обязательное поле, документы и номер — словами самих банков", () => {
    expect(row("fees", "Платёж в другой банк")).toMatchObject({ a: "1,20 BYN", b: "0,2 % от суммы, от 0,90 до 15,00 BYN" });
    expect(rows("limits").map((r) => [r.what, r.a.replace(/ /g, " "), r.b.replace(/ /g, " ")])).toEqual([
      ["Один платёж", "20 000,00 BYN", "3 000,00 BYN"],
      ["В день", "30 000,00 BYN", "6 000,00 BYN"],
      ["В месяц", "150 000,00 BYN", "предела нет"],
    ]);
    expect(rows("fields")).toEqual([{ what: "Код назначения платежа", a: "не нужен", b: "обязателен, значений: 5" }]);
    expect(row("documents", "Платёж получателю")).toMatchObject({ a: "Платёжное поручение", b: "Платёжная инструкция" });
    expect(row("documents", "Номер")).toMatchObject({ a: "по порядку: № 57", b: "год, месяц и порядковый номер: № 26110047" });
  });

  it("имя пакета — к числу своего банка, а не в подпись строки", () => {
    const fee = (title: string, text: string) => [{ code: "PACKAGE_MONTHLY", title, text }];
    const list = differences({ ...a, fees: fee("Пакет услуг «Старт», в месяц", "45,00 BYN") }, { ...b, fees: fee("Пакет услуг «Ворота», в месяц", "29,00 BYN") }, REPORT);
    expect(list.find((g) => g.key === "fees")?.rows).toEqual([{ what: "Пакет услуг, в месяц", a: "«Старт»: 45,00 BYN", b: "«Ворота»: 29,00 BYN" }]);
  });

  it("формат данных — из отчёта помощника как есть", () => {
    expect(rows("format")).toEqual(REPORT.format.filter((r) => r.a !== r.b));
  });

  it("поменял банк условия — поменялась таблица", () => {
    const cheaper = { ...b, fees: b.fees.map((f) => (f.code === "PAY_OTHER_BANK" ? { ...f, text: "0,01 % от суммы" } : f)), limits: { ...b.limits, single: "7.00" } };
    const next = differences(a, cheaper, REPORT);
    expect(next.find((g) => g.key === "fees")?.rows.find((r) => r.what === "Платёж в другой банк")?.b).toBe("0,01 % от суммы");
    expect(next.find((g) => g.key === "limits")?.rows[0].b).toContain("7,00");
  });

  it("банки одинаковые или не ответили — таблицы нет, выдумывать нечего", () => {
    expect(differences(a, a, null)).toEqual([]);
    expect(differences(null, null, null)).toEqual([]);
    expect(differences(a, null, REPORT).map((g) => g.key)).toEqual(["format"]);
  });
});

describe("строка итога", () => {
  const line = (lines: number, files: number, changed: number) => {
    const { adapter, core } = reportLine({ ...REPORT, adapter: { ...REPORT.adapter, lines, files }, core: { ...REPORT.core, changed_lines: changed } });
    return `${adapter} ${core}`;
  };

  it("числа из отчёта, слова по числу", () => {
    expect(line(412, 3, 0)).toBe("Переходник для Банка Брама — 412 строк в 3 файлах; ядро помощника для него изменено на 0 строк.");
    expect(line(421, 1, 1)).toBe("Переходник для Банка Брама — 421 строка в 1 файле; ядро помощника для него изменено на 1 строку.");
    expect(line(52, 5, 2)).toBe("Переходник для Банка Брама — 52 строки в 5 файлах; ядро помощника для него изменено на 2 строки.");
  });

  it("формы числа", () => {
    expect([1, 21, 101].map(plural)).toEqual(["one", "one", "one"]);
    expect([2, 3, 4, 22, 104].map(plural)).toEqual(["few", "few", "few", "few", "few"]);
    expect([0, 5, 11, 12, 14, 111, 112].map(plural)).toEqual(["many", "many", "many", "many", "many", "many", "many"]);
  });
});
