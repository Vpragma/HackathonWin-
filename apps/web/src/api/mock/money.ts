// Заглушка отчётов «Деньги под контролем» для режима без сервисов и для тестов интерфейса.
// Числа согласованы между собой (итог = сумма строк), но это учебные данные заглушки, а не расчёт банка.
import type { MoneyApi } from "../money";
import type { CardProduct, CashbackOffer, Loan, LoanPayment } from "../../contracts/bank_money";
import type { Transaction } from "../../contracts/bank";
import type { MockBankState } from "./bank";
import { fromKopecks, toKopecks } from "./kopecks";
import { searchMatch } from "./search";

const sum = (values: string[]): string => fromKopecks(values.reduce((acc, v) => acc + toKopecks(v), 0n));

/** Расходная операция: не доход и не перевод между своими. */
const isExpense = (x: Transaction): boolean => x.direction === "debit" && !["transfer", "income"].includes(x.spending ?? "none");
const isCard = (x: Transaction): boolean => Boolean(x.mcc);
const inPeriod = (x: Transaction, from?: string, to?: string): boolean => (!from || x.booked_at.slice(0, 10) >= from) && (!to || x.booked_at.slice(0, 10) <= to);
const total = (list: Transaction[]): string => sum(list.map((x) => x.amount));

const SEASON: Record<string, string> = { "12": "winter", "01": "winter", "02": "winter", "03": "spring", "04": "spring", "05": "spring", "06": "summer", "07": "summer", "08": "summer", "09": "autumn", "10": "autumn", "11": "autumn" };

/** Группы расходов по ключу: суммы — в копейках, доли — целочисленно до десятых. */
function groupsOf(list: Transaction[], keyOf: (x: Transaction) => string) {
  const byKey = new Map<string, Transaction[]>();
  for (const x of list) byKey.set(keyOf(x), [...(byKey.get(keyOf(x)) ?? []), x]);
  const all = toKopecks(total(list));
  return [...byKey.entries()]
    .map(([key, items]) => ({ key, kop: toKopecks(total(items)), count: items.length }))
    .sort((a, b) => (b.kop > a.kop ? 1 : b.kop < a.kop ? -1 : 0))
    .map(({ key, kop, count }) => {
      const tenths = all > 0n ? (kop * 1000n + all / 2n) / all : 0n;
      return { key, amount: fromKopecks(kop), count, share_percent: `${tenths / 10n}.${tenths % 10n}` };
    });
}

const PRODUCTS: CardProduct[] = [
  { id: "cardp_trip", title: "Бизнес-карта «Поездки»", rates: { travel: "6", fuel: "4" }, base_rate: "0.5", monthly_cap: "100.00", monthly_fee: "2.90", min_turnover: "0.00", note: "" },
  { id: "cardp_lunch", title: "Бизнес-карта «Обед»", rates: { cafe: "5", groceries: "3" }, base_rate: "1", monthly_cap: "50.00", monthly_fee: "0.90", min_turnover: "0.00", note: "" },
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

/** Возврат по карте за покупки периода: по категориям, минус обслуживание. Всё в копейках. */
function offer(product: CardProduct, purchases: Transaction[], months: number): CashbackOffer {
  const rateOf = (key: string): string => product.rates?.[key] ?? product.base_rate ?? "0";
  const lines = groupsOf(purchases, (x) => x.spending ?? "other").map((g) => ({
    key: g.key,
    spend: g.amount,
    rate: rateOf(g.key),
    cashback: fromKopecks((toKopecks(g.amount) * BigInt(Math.round(Number(rateOf(g.key)) * 10)) + 500n) / 1000n),
  }));
  const cashback = sum(lines.map((l) => l.cashback));
  const fee = fromKopecks(toKopecks(product.monthly_fee) * BigInt(months));
  const net = toKopecks(cashback) - toKopecks(fee);
  return {
    product, lines, gross: cashback, cashback, fee, net: fromKopecks(net), net_month: fromKopecks(net / BigInt(months)),
    net_year: fromKopecks((net * 12n) / BigInt(months)), capped_months: 0, below_turnover_months: 0,
  };
}

export function createMockMoneyApi(state: MockBankState): MoneyApi {
  const rows = (token: string, accountId: string, from: string, to: string): Transaction[] => {
    return state.owner(token, ["access"]).transactions
      .filter((x) => x.account_id === accountId && inPeriod(x, from, to))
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
        .filter((x) => !q.payee || x.counterparty_id === q.payee)
        .filter((x) => !q.category || (x.category ?? "other") === q.category);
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
    async spending(token, from, to, groupBy) {
      const list = state.owner(token, ["access"]).transactions.filter((x) => isExpense(x) && inPeriod(x, from, to));
      const keyOf = (x: Transaction): string => {
        if (groupBy === "category") return x.spending ?? "none";
        if (groupBy === "month") return x.booked_at.slice(0, 7);
        if (groupBy === "season") return `${x.booked_at.slice(0, 4)}-${SEASON[x.booked_at.slice(5, 7)]}`;
        return x.counterparty_name ?? "";
      };
      return { date_from: from, date_to: to, group_by: groupBy, currency: "BYN", total: total(list), count: list.length, groups: groupsOf(list, keyOf) };
    },
    async trends(token) {
      const list = state.owner(token, ["access"]).transactions.filter(isExpense);
      const of = (month: string, key: string) => toKopecks(total(list.filter((x) => x.booked_at.startsWith(month) && x.spending === key)));
      const rows = ["fuel", "rent"].map((key) => {
        const current = of("2026-10", key);
        const usual = (of("2026-07", key) + of("2026-08", key) + of("2026-09", key)) / 3n;
        const diff = current - usual;
        return { key, current: fromKopecks(current), usual: fromKopecks(usual), diff: fromKopecks(diff), diff_percent: usual > 0n ? Number((diff * 100n) / usual) : 0, direction: diff >= 0n ? ("up" as const) : ("down" as const) };
      });
      return { month: "2026-10", months_back: 3, currency: "BYN", trends: rows.filter((r) => r.diff_percent !== 0) };
    },
    async monthly(token, from, to) {
      const list = state.owner(token, ["access"]).transactions.filter((x) => x.account_id.startsWith("acc_byn") && inPeriod(x, from, to));
      const months = [...new Set(list.map((x) => x.booked_at.slice(0, 7)))].sort();
      return {
        date_from: from, date_to: to, currency: "BYN",
        months: months.map((month) => {
          const own = list.filter((x) => x.booked_at.startsWith(month));
          const spent = own.filter(isExpense);
          return { month, income: total(own.filter((x) => x.direction === "credit")), expenses: total(spent), by_category: Object.fromEntries(groupsOf(spent, (x) => x.spending ?? "none").map((g) => [g.key, g.amount])) as Record<string, string> };
        }),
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
    async cashback(token, months) {
      const to = "2026-11-24";
      const from = `2026-${String(11 - Math.min(months, 6) + 1).padStart(2, "0")}-01`;
      const purchases = state.owner(token, ["access"]).transactions.filter((x) => isCard(x) && inPeriod(x, from, to));
      return {
        months, date_from: from, date_to: to, currency: "BYN", purchases_count: purchases.length, purchases_total: total(purchases), reliable: true,
        offers: PRODUCTS.map((p) => offer(p, purchases, months)).sort((a, b) => Number(b.net_year) - Number(a.net_year)),
      };
    },
    async savings(token) {
      const purchases = state.owner(token, ["access"]).transactions.filter((x) => isCard(x) && inPeriod(x, "2026-06-01", "2026-11-24"));
      const best = offer(PRODUCTS[0], purchases, 6);
      return {
        date_from: "2026-08-27", date_to: "2026-11-24", currency: "BYN",
        findings: [
          { kind: "tariff_plan", amount_year: "279.68", action: "switch_plan", action_ref: "plan_light", values: { current_plan: "Старт", best_plan: "Лёгкий", current_cost: "169.31", best_cost: "99.39", months: "3" } },
          { kind: "missed_cashback", amount_year: best.net_year, action: "order_card", action_ref: "cardp_trip", values: { card: "Бизнес-карта «Поездки»", net_month: best.net_month, months: "6" } },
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
