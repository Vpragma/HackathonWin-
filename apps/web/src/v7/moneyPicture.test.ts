import { describe, expect, it } from "vitest";
import type { Transaction } from "../contracts/bank";
import { balanceByDay, events, heights, markLevel, sideOf, spaced } from "./MoneyPicture";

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

  it("подпись стоит выше всех ступеней, над которыми лежит: на толстые линии не попадает", () => {
    // сорок дней: остаток держался высоко и упал на двадцатый день
    const level = Array.from({ length: 40 }, (_, i) => (i < 20 ? 1 : 0.2));
    expect(sideOf(20, 40)).toBe("mid");
    expect(markLevel(level, 20, "mid")).toBe(1); // левая половина подписи — над высокой ступенью
    expect(markLevel(level, 30, "end")).toBe(0.2);
    expect(markLevel(level, 24, "end")).toBe(1);
    expect(markLevel(level, 38, sideOf(38, 40))).toBe(0.2);
    expect(markLevel(level, 1, sideOf(1, 40))).toBe(1);
  });

  it("две подписи не налезают друг на друга даже на телефоне 360: тесно — остаётся приход", () => {
    const e = (at: number, kind: "credit" | "debit") => ({ at, kind, text: "+2 300,00" });
    expect(spaced([e(5, "credit"), e(35, "debit")], 40)).toHaveLength(2);
    expect(spaced([e(20, "credit"), e(26, "debit")], 40).map((x) => x.kind)).toEqual(["credit"]);
    // левая подпись растёт вправо, середина — в обе стороны: между ними нужен запас
    expect(spaced([e(20, "credit"), e(8, "debit")], 40)).toHaveLength(1);
    expect(spaced([], 40)).toEqual([]);
  });

  it("кривой период рисунка не даёт", () => {
    expect(balanceByDay("1.00", [], "2026-11-25", "2026-11-20")).toEqual([]);
    expect(balanceByDay("1.00", [], "нет", "2026-11-20")).toEqual([]);
  });
});
