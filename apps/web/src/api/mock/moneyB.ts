// Отчёты заглушки второго банка: считаются из его же операций (целые копейки), поэтому сходятся с выпиской.
import type { MoneyApi } from "../money";
import type { CashbackOffer } from "../../contracts/bank_money";
import type { Transaction } from "../../contracts/bank";
import type { MockBankState } from "./bank";
import { CARD_PRODUCTS_B, PLANS_B } from "./dataB";
import { fromKopecks, toKopecks } from "./kopecks";
import { createMockMoneyApi } from "./money";

const sum = (rows: Transaction[]): string => fromKopecks(rows.reduce((acc, r) => acc + toKopecks(r.amount), 0n));
const isSpend = (r: Transaction): boolean => r.direction === "debit" && r.spending !== "transfer";
const SEASONS = ["winter", "winter", "spring", "spring", "spring", "summer", "summer", "summer", "autumn", "autumn", "autumn", "winter"];

function keyOf(r: Transaction, by: string): string {
  const day = r.booked_at.slice(0, 10);
  if (by === "counterparty") return r.counterparty_name ?? "";
  if (by === "month") return day.slice(0, 7);
  if (by === "season") return `${day.slice(0, 4)}-${SEASONS[Number(day.slice(5, 7)) - 1]}`;
  return r.spending ?? "other";
}

export function createMockMoneyApiB(state: MockBankState): MoneyApi {
  const rows = (token: string): Transaction[] => state.owner(token, ["access"]).transactions;
  const base = createMockMoneyApi(state);
  return {
    ...base,
    async statement(token, accountId, q) {
      const st = await base.statement(token, accountId, q);
      const opening = toKopecks(st.closing_balance) - toKopecks(st.turnover_credit) + toKopecks(st.turnover_debit);
      return { ...st, bank_name: "Банк Брама", opening_balance: fromKopecks(opening) };
    },
    async spending(token, from, to, groupBy) {
      const list = rows(token).filter((r) => isSpend(r) && r.booked_at >= from && r.booked_at <= to);
      const groups = new Map<string, Transaction[]>();
      for (const r of list) groups.set(keyOf(r, groupBy), [...(groups.get(keyOf(r, groupBy)) ?? []), r]);
      const total = toKopecks(sum(list));
      return {
        date_from: from, date_to: to, group_by: groupBy, currency: "BYN", total: fromKopecks(total), count: list.length,
        groups: [...groups.entries()]
          .sort((a, b) => Number(toKopecks(sum(b[1])) - toKopecks(sum(a[1]))))
          .map(([key, items]) => {
            const tenths = total > 0n ? (toKopecks(sum(items)) * 1000n + total / 2n) / total : 0n;
            return { key, amount: sum(items), count: items.length, share_percent: `${tenths / 10n}.${tenths % 10n}` };
          }),
      };
    },
    async trends() {
      return {
        month: "2026-10", months_back: 3, currency: "BYN",
        trends: [
          { key: "suppliers", current: "1307.40", usual: "1120.00", diff: "187.40", diff_percent: 17, direction: "up" },
          { key: "fuel", current: "62.30", usual: "148.00", diff: "-85.70", diff_percent: -58, direction: "down" },
        ],
      };
    },
    async monthly(token, from, to) {
      const list = rows(token).filter((r) => r.booked_at >= from && r.booked_at <= to);
      const months = [...new Set(list.map((r) => r.booked_at.slice(0, 7)))].sort();
      return {
        date_from: from, date_to: to, currency: "BYN",
        months: months.map((month) => {
          const inMonth = list.filter((r) => r.booked_at.startsWith(month));
          const spend = inMonth.filter(isSpend);
          const by: Record<string, string> = {};
          for (const key of new Set(spend.map((r) => r.spending ?? "other"))) by[key] = sum(spend.filter((r) => (r.spending ?? "other") === key));
          return { month, income: sum(inMonth.filter((r) => r.direction === "credit")), expenses: sum(spend), by_category: by };
        }),
      };
    },
    async loans() {
      return [];
    },
    async cardProducts() {
      return structuredClone(CARD_PRODUCTS_B);
    },
    async cashback(_token, months) {
      const nets: [string, string][] = [["24.60", "0.00"], ["18.40", "23.40"], ["11.20", "45.00"], ["9.70", "0.00"]];
      const offers = [3, 0, 2, 1].map((index, i): CashbackOffer => {
        const [gross, fee] = nets[i];
        const net = fromKopecks(toKopecks(gross) - toKopecks(fee));
        return {
          product: CARD_PRODUCTS_B[index], lines: [], gross, cashback: gross, fee, net, net_month: fromKopecks(toKopecks(net) / BigInt(months)),
          net_year: fromKopecks((toKopecks(net) * 12n) / BigInt(months)), capped_months: 0, below_turnover_months: 0,
        };
      });
      return { months, date_from: "2026-05-25", date_to: "2026-11-24", currency: "BYN", purchases_count: 14, purchases_total: "622.10", reliable: true, offers };
    },
    async savings() {
      return {
        date_from: "2026-08-27", date_to: "2026-11-24", currency: "BYN",
        findings: [{ kind: "tariff_plan", amount_year: "186.00", action: "switch_plan", action_ref: "plan_gate", values: { current_plan: "Ворота", best_plan: "Калитка", current_cost: "93.80", best_cost: "47.30", months: "3" } }],
      };
    },
    async tariffPlans() {
      return structuredClone(PLANS_B);
    },
  };
}
