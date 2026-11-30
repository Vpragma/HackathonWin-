import { describe, expect, it } from "vitest";
import type { Transaction } from "../contracts/bank";
import { balanceByDay, events, heights } from "./MoneyPicture";

const tx = (day: string, amount: string, direction: "credit" | "debit"): Transaction => ({ id: `${day}${amount}`, account_id: "a", booked_at: day, amount, currency: "BYN", direction });
const items = [tx("2026-11-21", "2300.00", "credit"), tx("2026-11-24", "1240.00", "credit"), tx("2026-11-24", "45.00", "debit")];

describe("живая картина денег", () => {
  it("остаток по дням считается от сегодняшнего назад; день без операций — как накануне", () => {
    const days = balanceByDay("3870.40", items, "2026-11-20", "2026-11-25");
    expect(days.map((d) => d.day)).toEqual(["2026-11-20", "2026-11-21", "2026-11-22", "2026-11-23", "2026-11-24", "2026-11-25"]);
    expect(days.map((d) => d.kop)).toEqual([37540, 267540, 267540, 267540, 387040, 387040]);
  });

  it("сумма расхода с минусом и без — одно и то же", () => {
    const a = balanceByDay("100.00", [tx("2026-11-25", "-40.00", "debit")], "2026-11-24", "2026-11-25");
    const b = balanceByDay("100.00", [tx("2026-11-25", "40.00", "debit")], "2026-11-24", "2026-11-25");
    expect(a).toEqual(b);
    expect(a[0].kop).toBe(14000);
  });

  it("высоты: самый большой остаток — вверху, самый малый виден, ровный остаток — посередине", () => {
    const h = heights(balanceByDay("3870.40", items, "2026-11-20", "2026-11-25"));
    expect(Math.max(...h)).toBe(1);
    expect(Math.min(...h)).toBeCloseTo(0.14);
    expect(new Set(heights([{ day: "a", kop: 5 }, { day: "b", kop: 5 }]))).toEqual(new Set([0.5]));
  });

  it("подписаны самый большой приход и самый большой расход", () => {
    const days = balanceByDay("3870.40", items, "2026-11-20", "2026-11-25");
    expect(events(days, items).map((e) => [e.at, e.kind, e.text.replace(/\s/g, " ")])).toEqual([
      [1, "credit", "+2 300,00"],
      [4, "debit", "−45,00"],
    ]);
  });

  it("кривой период рисунка не даёт", () => {
    expect(balanceByDay("1.00", [], "2026-11-25", "2026-11-20")).toEqual([]);
    expect(balanceByDay("1.00", [], "нет", "2026-11-20")).toEqual([]);
  });
});
