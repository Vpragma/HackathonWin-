import { describe, expect, it } from "vitest";
import { createApi } from "..";
import { toKopecks } from "./kopecks";

// Числа на разных экранах — из одного реестра операций (проверка вида v6, правка 1): «всего расходов» на «Аналитике»,
// столбцы месяцев, «списано» на «Операциях» и исполненные документы спорили между собой.
async function open() {
  const api = createApi("mock");
  const login = await api.bank.demoLogin("main");
  return { api, token: login.access_token };
}
const total = (values: string[]) => values.reduce((sum, v) => sum + toKopecks(v), 0n);

describe("данные заглушки сходятся между экранами", () => {
  for (const [from, months] of [["2026-09-01", 3], ["2026-06-01", 6]] as const) {
    it(`с ${from}: выписка, категории и месяцы дают одну сумму расходов`, async () => {
      const { api, token } = await open();
      const to = "2026-11-25";
      const statement = await api.money.statement(token, "acc_byn_main", { from, to });
      const spending = await api.money.spending(token, from, to, "category");
      const monthly = await api.money.monthly(token, from, to);
      expect(monthly.months).toHaveLength(months);
      expect(toKopecks(spending.total)).toBe(toKopecks(statement.turnover_debit));
      expect(total((monthly.months ?? []).map((m) => m.expenses))).toBe(toKopecks(spending.total));
      expect(total((monthly.months ?? []).map((m) => m.income))).toBe(toKopecks(statement.turnover_credit));
      expect(total((spending.groups ?? []).map((g) => g.amount))).toBe(toKopecks(spending.total));
    });
  }

  it("каждый исполненный документ есть в операциях той же суммой", async () => {
    const { api, token } = await open();
    const documents = await api.bank.listDocuments(token);
    const { transactions } = await api.money.statement(token, "acc_byn_main", { from: "2026-06-01", to: "2026-11-25" });
    for (const doc of documents.filter((d) => d.status === "EXECUTED")) {
      const row = (transactions ?? []).find((x) => x.document_id === doc.id);
      expect(row?.amount, `документ № ${doc.number}`).toBe(doc.total_debit);
    }
  });

  it("у каждой списанной операции есть категория: знака вопроса у комиссии банка нет", async () => {
    const { api, token } = await open();
    const { transactions } = await api.money.statement(token, "acc_byn_main", { from: "2026-06-01", to: "2026-11-25" });
    expect((transactions ?? []).filter((x) => !x.spending || x.spending === "none")).toEqual([]);
  });
});
