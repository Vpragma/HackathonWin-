import { describe, expect, it } from "vitest";
import type { Transaction } from "../contracts/bank";
import { balanceByDay, events, grades, heights, markLevel, months, shortName, sideOf, spaced } from "./MoneyPicture";

const tx = (day: string, amount: string, direction: "credit" | "debit", name?: string): Transaction => ({ id: `${day}${amount}`, account_id: "a", booked_at: day, amount, currency: "BYN", direction, counterparty_name: name });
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

  it("событие — с днём и именем и из последнего месяца: под словами про ноябрь октябрьского прихода нет", () => {
    const list = [tx("2026-10-10", "2400.00", "credit", "ООО «Эволюшн Интерьер»"), tx("2026-11-21", "2300.00", "credit", "ООО «Северный двор»"), tx("2026-10-28", "800.00", "debit", "ИП Ковалёв С. М.")];
    const days = balanceByDay("3870.40", list, "2026-10-01", "2026-11-25");
    const [credit, debit] = events(days, list);
    expect(credit.who).toBe("21.11 Северный двор");
    expect(days[credit.at].day).toBe("2026-11-21");
    // расхода в ноябре нет — берём из всего отрезка, день и имя всё равно названы
    expect(debit.who).toBe("28.10 Ковалёв С. М.");
  });

  it("имя — коротко и целыми словами", () => {
    expect(shortName("Эквайринг, терминал 0147")).toBe("Эквайринг");
    expect(shortName("Отдел ФСЗН Ленинского района г. Гродно")).toBe("Отдел ФСЗН");
    expect(shortName("ООО «БинтСнаб»")).toBe("БинтСнаб");
    expect(shortName("Сверхдлинноеимябезпробелов").length).toBeLessThanOrEqual(18);
  });

  it("на оси — месяцы: имя у первого своего дня, в длинном отрезке — коротко", () => {
    expect(months(balanceByDay("1.00", [], "2026-10-01", "2026-11-25"))).toEqual([
      { at: 0, name: "октябрь" },
      { at: 31, name: "ноябрь" },
    ]);
    expect(months(balanceByDay("1.00", [], "2026-06-01", "2026-11-25")).map((m) => m.name)).toEqual(["июн", "июл", "авг", "сен", "окт", "ноя"]);
  });

  it("шкала: два-три круглых числа внутри размаха; ровный остаток делений не требует", () => {
    const days = balanceByDay("3870.40", items, "2026-11-20", "2026-11-25");
    const list = grades(days);
    expect(list.map((g) => g.text.replace(/\s/g, " "))).toEqual(["1 000", "2 000", "3 000"]);
    for (const closing of ["3870.40", "512.75", "12900000.00", "99.99", "-150.00"]) {
      const some = balanceByDay(closing, items, "2026-11-01", "2026-11-25");
      const own = grades(some);
      expect(own.length, closing).toBeGreaterThanOrEqual(2);
      expect(own.length, closing).toBeLessThanOrEqual(3);
      // деления стоят ровно: шаг один
      const steps = own.slice(1).map((g, i) => g.kop - own[i].kop);
      expect(new Set(steps).size, closing).toBe(1);
      for (const g of own) {
        expect(Math.abs(g.kop % 100)).toBe(0); // целые рубли, и в минусе тоже
        expect(g.kop).toBeGreaterThan(Math.min(...some.map((d) => d.kop)));
        expect(g.kop).toBeLessThan(Math.max(...some.map((d) => d.kop)));
      }
    }
    expect(grades(balanceByDay("5.00", [], "2026-11-20", "2026-11-25"))).toEqual([]);
  });

  it("подпись стоит выше всех ступеней, над которыми лежит: на толстые линии не попадает", () => {
    // сорок дней: остаток держался высоко и упал на двадцатый день
    const level = Array.from({ length: 40 }, (_, i) => (i < 20 ? 1 : 0.2));
    expect(sideOf(20, 40)).toBe("mid");
    expect(markLevel(level, 20, "mid")).toBe(1); // левая половина подписи — над высокой ступенью
    expect(markLevel(level, 30, "end")).toBe(1);
    expect(markLevel(level, 24, "end")).toBe(1);
    expect(markLevel(level, 38, sideOf(38, 40))).toBe(0.2);
    expect(markLevel(level, 1, sideOf(1, 40))).toBe(1);
  });

  it("две подписи не налезают друг на друга даже на телефоне 360: тесно — остаётся приход", () => {
    const e = (at: number, kind: "credit" | "debit") => ({ at, kind, text: "+2 300,00", who: "21.11 Северный двор" });
    expect(spaced([e(1, "credit"), e(38, "debit")], 40)).toHaveLength(2);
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
