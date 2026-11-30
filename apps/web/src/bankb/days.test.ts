import { describe, expect, it } from "vitest";
import { createApi } from "../api";
import { chooseBank } from "../bankChoice";
import type { Transaction } from "../contracts/bank";
import { byDays, fromKop, largest, net, percent, toKop } from "./days";

const tr = (booked_at: string, direction: "credit" | "debit", amount: string, currency: Transaction["currency"] = "BYN"): Transaction => ({ id: `${booked_at}${amount}`, account_id: "a", booked_at, direction, amount, currency });

describe("итог дня", () => {
  it("складывает до копейки, без дробных чисел", () => {
    expect(toKop("1250.5")).toBe(125050n);
    expect(toKop("-0.07")).toBe(-7n);
    expect(toKop("1 250,00")).toBeNull();
    expect(fromKop(-7n)).toBe("-0.07");
    expect(fromKop(125050n)).toBe("1250.50");
    // 0,1 + 0,2 в дробных числах — не 0,3
    expect(net([tr("2026-11-24", "credit", "0.10"), tr("2026-11-24", "credit", "0.20")])).toBe("0.30");
    // больше, чем точно помещается в обычное число
    expect(net([tr("2026-11-24", "credit", "90071992547409.93"), tr("2026-11-24", "debit", "0.01")])).toBe("90071992547409.92");
  });

  it("день — отдельно, списание со знаком минус", () => {
    const days = byDays([tr("2026-11-25", "credit", "318.42"), tr("2026-11-25", "debit", "62.30"), tr("2026-11-24", "debit", "29.00")]);
    expect(days.map((d) => [d.day, d.total, d.items.length])).toEqual([
      ["2026-11-25", "256.12", 2],
      ["2026-11-24", "-29.00", 1],
    ]);
  });

  it("разные валюты и кривая сумма — итога нет, а не выдуманный", () => {
    expect(net([tr("2026-11-24", "credit", "1.00"), tr("2026-11-24", "credit", "1.00", "USD")])).toBeNull();
    expect(net([tr("2026-11-24", "credit", "много")])).toBeNull();
  });

  it("сумма итогов дней равна движению по выписке", async () => {
    chooseBank("b");
    try {
      const api = createApi("mock");
      const { access_token } = await api.bank.demoLogin("main");
      const st = await api.money.statement(access_token, "acc_b_main", { from: "2026-09-01", to: "2026-11-25" });
      const total = byDays([...(st.transactions ?? [])]).reduce((sum, d) => sum + (toKop(d.total ?? "") ?? 0n), 0n);
      expect(fromKop(total)).toBe(fromKop(toKop(st.turnover_credit)! - toKop(st.turnover_debit)!));
    } finally {
      chooseBank("a");
    }
  });

  it("длина полос — от самой большой суммы; мусор её не двигает", () => {
    expect(largest(["1.00", "250.5", "много", "99.99"])).toBe("250.50");
    expect(largest([])).toBe("0.00");
  });

  it("полоса: доля в процентах, мусор — ноль", () => {
    expect(percent("750.00", "3000.00")).toBe(25);
    expect(percent("0.00", "3000.00")).toBe(0);
    expect(percent("5000.00", "3000.00")).toBe(100);
    expect(percent("x", "3000.00")).toBe(0);
    expect(percent("1.00", "0.00")).toBe(0);
  });
});
