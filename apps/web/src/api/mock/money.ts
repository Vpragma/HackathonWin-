// Заглушка отчётов «Деньги под контролем» для режима без сервисов и для тестов интерфейса.
// Числа согласованы между собой (итог = сумма строк), но это учебные данные заглушки, а не расчёт банка.
import type { MoneyApi } from "../money";
import type { CardProduct, CashbackOffer, Loan, LoanPayment } from "../../contracts/bank_money";
import type { Transaction } from "../../contracts/bank";
import type { MockBankState } from "./bank";
import { fromKopecks, toKopecks } from "./kopecks";
import { searchMatch } from "./search";

const sum = (values: string[]): string => fromKopecks(values.reduce((acc, v) => acc + toKopecks(v), 0n));

const CARD_ROWS: Transaction[] = [
  { id: "trc_1", account_id: "acc_byn_main", booked_at: "2026-11-20", direction: "debit", amount: "64.20", currency: "BYN", counterparty_name: "Магазин «Корзинка»", purpose: "Оплата картой **** 4821", category: "other", mcc: "5411", spending: "groceries", spending_reason: "mcc:5411" },
  { id: "trc_2", account_id: "acc_byn_main", booked_at: "2026-11-18", direction: "debit", amount: "118.40", currency: "BYN", counterparty_name: "АЗС «Белтопливо»", purpose: "Оплата картой **** 4821", category: "other", mcc: "5541", spending: "fuel", spending_reason: "mcc:5541" },
  { id: "trc_3", account_id: "acc_byn_main", booked_at: "2026-11-12", direction: "debit", amount: "27.50", currency: "BYN", counterparty_name: "Кофейня «Зерно»", purpose: "Оплата картой **** 4821", category: "other", mcc: "5814", spending: "cafe", spending_reason: "mcc:5814" },
  { id: "trc_4", account_id: "acc_byn_main", booked_at: "2026-10-10", direction: "debit", amount: "412.00", currency: "BYN", counterparty_name: "Авиакасса «Крыло»", purpose: "Оплата картой **** 4821", category: "other", mcc: "4511", spending: "travel", spending_reason: "mcc:4511" },
  { id: "trc_5", account_id: "acc_byn_main", booked_at: "2026-10-10", direction: "credit", amount: "2400.00", currency: "BYN", counterparty_name: "ООО «Эволюшн Интерьер»", purpose: "Оплата по договору. Evolution Interior", category: "customer", spending: "income", spending_reason: "rule:incoming" },
];

const PRODUCTS: CardProduct[] = [
  { id: "cardp_trip", title: "Бизнес-карта «Поездки»", rates: { travel: "6", fuel: "2" }, base_rate: "0.5", monthly_cap: "100.00", monthly_fee: "12.00", min_turnover: "500.00", note: "" },
  { id: "cardp_lunch", title: "Бизнес-карта «Обед»", rates: { cafe: "5", groceries: "3" }, base_rate: "0.5", monthly_cap: "50.00", monthly_fee: "4.90", min_turnover: "0.00", note: "" },
];

function schedule(): LoanPayment[] {
  const rows: LoanPayment[] = [];
  let balance = 1200_00n;
  for (let n = 1; n <= 4; n += 1) {
    const principal = 300_00n;
    balance -= principal;
    // сроки — от даты данных заглушки (25.11.2026): два платежа внесены, ближайший — 15.12.2026, а не прошедший 15.11
    const month = 9 + n;
    const due = month <= 12 ? `2026-${String(month).padStart(2, "0")}-15` : `2027-${String(month - 12).padStart(2, "0")}-15`;
    rows.push({ n, due, payment: "312.00", principal: fromKopecks(principal), interest: "12.00", balance: fromKopecks(balance), paid: n <= 2 });
  }
  return rows;
}

const LOAN: Loan = {
  id: "loan_mock_1", title: "Кредит на пополнение оборотных средств", contract: "КР-118/25", account_id: "acc_byn_main", principal: "1200.00",
  rate_percent: "16", term_months: 4, opened_at: "2026-09-15", status: "active", overdue: false, balance: "600.00", interest_left: "24.00",
  total_left: "624.00", payments_left: 2, next_payment: schedule()[2], last_due: "2027-01-15", min_early: "100.00", schedule: schedule(),
};

function offer(product: CardProduct, cashback: string, months: number): CashbackOffer {
  const fee = fromKopecks(toKopecks(product.monthly_fee) * BigInt(months));
  const net = fromKopecks(toKopecks(cashback) - toKopecks(fee));
  return {
    product, lines: [{ key: "travel", spend: "412.00", rate: product.rates?.travel ?? product.base_rate, cashback }], gross: cashback, cashback, fee,
    net, net_month: fromKopecks((toKopecks(cashback) - toKopecks(fee)) / BigInt(months)), net_year: fromKopecks(((toKopecks(cashback) - toKopecks(fee)) * 12n) / BigInt(months)),
    capped_months: 0, below_turnover_months: 0,
  };
}

export function createMockMoneyApi(state: MockBankState): MoneyApi {
  const rows = (token: string, accountId: string, from: string, to: string): Transaction[] => {
    const own = state.owner(token, ["access"]).transactions.filter((x) => x.account_id === accountId);
    return [...own, ...CARD_ROWS.filter((x) => x.account_id === accountId)]
      .filter((x) => x.booked_at.slice(0, 10) >= from && x.booked_at.slice(0, 10) <= to)
      .sort((a, b) => b.booked_at.localeCompare(a.booked_at));
  };
  return {
    async statement(token, accountId, q) {
      const owner = state.owner(token, ["access"]);
      const acc = owner.accounts.find((a) => a.id === accountId) ?? owner.accounts[0];
      const list = rows(token, acc.id, q.from, q.to)
        .filter((x) => !q.word || searchMatch(q.word, x.counterparty_name, x.purpose))
        .filter((x) => !q.direction || x.direction === q.direction)
        .filter((x) => !q.amount || toKopecks(x.amount) === toKopecks(q.amount))
        .filter((x) => !q.payee || x.counterparty_id === q.payee);
      const credit = sum(list.filter((x) => x.direction === "credit").map((x) => x.amount));
      const debit = sum(list.filter((x) => x.direction === "debit").map((x) => x.amount));
      const months = [...new Set(list.map((x) => x.booked_at.slice(0, 7)))].sort();
      return {
        number: "В-20261125-MOCK01", account_id: acc.id, iban: acc.iban, currency: "BYN", owner_name: owner.client.short_name, owner_unp: owner.client.unp,
        bank_name: "Банк Вежа", date_from: q.from, date_to: q.to, opening_balance: "0.00", closing_balance: acc.balance?.balance ?? "0.00",
        turnover_credit: credit, turnover_debit: debit, count: list.length, filter: { word: q.word ?? null, direction: q.direction ?? null, amount_min: null, amount_max: null },
        months: months.map((m) => {
          const inMonth = list.filter((x) => x.booked_at.startsWith(m));
          return {
            month: m, credit: sum(inMonth.filter((x) => x.direction === "credit").map((x) => x.amount)), debit: sum(inMonth.filter((x) => x.direction === "debit").map((x) => x.amount)),
            credit_count: inMonth.filter((x) => x.direction === "credit").length, debit_count: inMonth.filter((x) => x.direction === "debit").length,
          };
        }),
        months_without_credit: [], months_without_debit: [], matched_counterparties: [], transactions: structuredClone(list), generated_at: "2026-11-25T10:00:00+03:00",
      };
    },
    async statementFile() {
      return new Blob(["%PDF-1.3 mock"], { type: "application/pdf" });
    },
    async spending(_token, from, to, groupBy) {
      if (groupBy === "category") {
        // траты по категориям — за выбранный период из операций заглушки (круг 4 проверки вида: «за полгода» и «за
        // ноябрь» показывали одно и то же число); суммы — в копейках, доли — целочисленно до десятых
        const rows = CARD_ROWS.filter((r) => r.direction === "debit" && r.spending && r.spending !== "income" && (!from || r.booked_at >= from) && (!to || r.booked_at <= to));
        const byKey = new Map<string, bigint>();
        for (const r of rows) byKey.set(r.spending as string, (byKey.get(r.spending as string) ?? 0n) + toKopecks(r.amount));
        const total = [...byKey.values()].reduce((a, b) => a + b, 0n);
        const groups = [...byKey.entries()]
          .sort((a, b) => (b[1] > a[1] ? 1 : b[1] < a[1] ? -1 : 0))
          .map(([key, kop]) => {
            const tenths = total > 0n ? (kop * 1000n + total / 2n) / total : 0n;
            return { key, amount: fromKopecks(kop), count: rows.filter((r) => r.spending === key).length, share_percent: `${tenths / 10n}.${tenths % 10n}` };
          });
        return { date_from: from, date_to: to, group_by: groupBy, currency: "BYN", total: fromKopecks(total), count: rows.length, groups };
      }
      const groups = [
        { key: (groupBy as string) === "category" ? "travel" : groupBy === "month" ? "2026-10" : groupBy === "season" ? "2026-autumn" : "Авиакасса «Крыло»", amount: "412.00", count: 1, share_percent: "66.2" },
        { key: (groupBy as string) === "category" ? "fuel" : groupBy === "month" ? "2026-11" : groupBy === "season" ? "2026-summer" : "АЗС «Белтопливо»", amount: "118.40", count: 1, share_percent: "19.0" },
        { key: (groupBy as string) === "category" ? "groceries" : groupBy === "month" ? "2026-09" : groupBy === "season" ? "2026-spring" : "Магазин «Корзинка»", amount: "64.20", count: 1, share_percent: "10.3" },
        { key: (groupBy as string) === "category" ? "cafe" : groupBy === "month" ? "2026-08" : groupBy === "season" ? "2025-winter" : "Кофейня «Зерно»", amount: "27.50", count: 1, share_percent: "4.4" },
      ];
      return { date_from: from, date_to: to, group_by: groupBy, currency: "BYN", total: sum(groups.map((g) => g.amount)), count: 4, groups };
    },
    async trends() {
      return {
        month: "2026-10", months_back: 3, currency: "BYN",
        trends: [
          { key: "fuel", current: "335.25", usual: "144.77", diff: "190.48", diff_percent: 132, direction: "up" },
          { key: "cafe", current: "59.64", usual: "214.68", diff: "-155.04", diff_percent: -72, direction: "down" },
        ],
      };
    },
    async monthly(_token, from, to) {
      return {
        date_from: from, date_to: to, currency: "BYN",
        months: [
          { month: "2026-09", income: "9800.00", expenses: "7400.00", by_category: { suppliers: "5000.00", rent: "800.00", taxes: "1600.00" } as Record<string, string> },
          { month: "2026-10", income: "11200.00", expenses: "8212.00", by_category: { suppliers: "5400.00", rent: "800.00", travel: "412.00", taxes: "1600.00" } as Record<string, string> },
          { month: "2026-11", income: "8400.00", expenses: "6010.10", by_category: { suppliers: "5000.00", rent: "800.00", fuel: "118.40", groceries: "64.20", cafe: "27.50" } as Record<string, string> },
        ],
      };
    },
    async loans() {
      return structuredClone([LOAN]);
    },
    async earlyPreview(_token, loanId, amount, mode) {
      const after = fromKopecks(toKopecks(LOAN.balance) - toKopecks(amount));
      return {
        loan_id: loanId, mode, amount, balance_before: LOAN.balance, balance_after: after, interest_before: "24.00", interest_after: "12.00", saved: "12.00",
        payment_before: "312.00", payment_after: mode === "reduce_payment" ? "156.00" : "312.00", last_due_before: "2026-12-15",
        last_due_after: mode === "reduce_term" ? "2026-12-15" : "2027-01-15", payments_before: 2, payments_after: mode === "reduce_term" ? 1 : 2,
      };
    },
    async fullQuote(_token, loanId) {
      return { loan_id: loanId, on: "2026-11-25", balance: LOAN.balance, interest: "2.63", amount: "602.63" };
    },
    async cardProducts() {
      return structuredClone(PRODUCTS);
    },
    async cashback(_token, months) {
      return {
        months, date_from: "2026-05-25", date_to: "2026-11-24", currency: "BYN", purchases_count: 4, purchases_total: "622.10", reliable: false,
        offers: [offer(PRODUCTS[0], "96.00", months), offer(PRODUCTS[1], "40.00", months)],
      };
    },
    async savings() {
      return {
        date_from: "2026-08-27", date_to: "2026-11-24", currency: "BYN",
        findings: [
          { kind: "tariff_plan", amount_year: "279.68", action: "switch_plan", action_ref: "plan_light", values: { current_plan: "Старт", best_plan: "Лёгкий", current_cost: "169.31", best_cost: "99.39", months: "3" } },
          { kind: "missed_cashback", amount_year: "188.88", action: "order_card", action_ref: "cardp_trip", values: { card: "Бизнес-карта «Поездки»", net_month: "15.74", months: "6" } },
        ],
      };
    },
    async tariffPlans() {
      return [
        { id: "plan_start", title: "Старт", monthly_fee: "0.00", payment_fee: "2.90", free_payments: 0, cash_percent: "2.5", current: true },
        { id: "plan_light", title: "Лёгкий", monthly_fee: "15.00", payment_fee: "1.20", free_payments: 10, cash_percent: "1.5", current: false },
      ];
    },
    async file(_token, url) {
      if (url.endsWith("/iso20022")) {
        const xml = ['<?xml version="1.0" encoding="utf-8"?>', '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"/>'].join("\n");
        return new Blob([xml], { type: "application/xml" });
      }
      return new Blob(["%PDF-1.3 mock"], { type: "application/pdf" });
    },
  };
}
