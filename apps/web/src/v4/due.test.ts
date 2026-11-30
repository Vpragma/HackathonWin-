import { describe, expect, it } from "vitest";
import type { Obligation } from "../contracts/bank";
import { nearestDue } from "./due";

const due = (title: string, kind = "tax"): Obligation[] => [{ id: "o1", kind, title, amount: "325.00", currency: "BYN", due_date: "2026-12-07", recipient_id: "cp", status: "upcoming" }] as never[];
const ask = (title: string, kind?: string) => nearestDue(due(title, kind), "2026-12-01")?.ask;

describe("плитка ближайшего срока", () => {
  it("просит полным именем из календаря банка: налогов бывает два, и помощник законно спросил бы, какой", () => {
    expect(ask("Подоходный налог с зарплаты работников за ноябрь 2026")).toBe("Заплати подоходный налог с зарплаты работников за ноябрь 2026");
    expect(ask("Взносы в ФСЗН за работников за ноябрь 2026", "fszn")).toBe("Заплати взносы в ФСЗН за работников за ноябрь 2026");
  });

  it("сокращение в начале остаётся прописным; без названия — слово вида платежа", () => {
    expect(ask("ФСЗН за ноябрь 2026", "fszn")).toBe("Заплати ФСЗН за ноябрь 2026");
    expect(ask("")).toBe("Заплати подоходный налог");
  });
});
