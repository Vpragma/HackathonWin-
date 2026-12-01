import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "../App";
import { createApi, type Api } from "../api";
import type { Transaction } from "../contracts/bank";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { SPOKEN_FROM, spokenMonth } from "./num";

/** Столько-то операций в месяце: «2026-11» × 3. */
const ops = (month: string, count: number) => Array.from({ length: count }, (_, i) => ({ booked_at: `${month}-01T0${i}:15:00+03:00` }));
const november = ops("2026-11", 6);
const wholeNovember = { key: "2026-11", index: 10, from: "2026-11-01", to: "2026-11-30" };

describe("о каком месяце речь: «Обзор» и главная", () => {
  it("порог — пять операций", () => {
    expect(SPOKEN_FROM).toBe(5);
  });

  it("01.12, операций в декабре ещё нет — ноябрь целиком", () => {
    expect(spokenMonth("2026-12-01", november)).toEqual(wholeNovember);
  });

  it("четыре операции в декабре — всё ещё ноябрь, пять — декабрь по сегодня", () => {
    expect(spokenMonth("2026-12-04", [...ops("2026-12", 4), ...november])).toEqual(wholeNovember);
    expect(spokenMonth("2026-12-04", [...ops("2026-12", 5), ...november])).toEqual({ key: "2026-12", index: 11, from: "2026-12-01", to: "2026-12-04" });
  });

  // операции основного счёта в исходных данных банка (apps/mockbank/seed.py) на эти дни, свежие сверху
  it.each([
    ["2026-12-01", ["2026-11-30T08:30:00+03:00", "2026-11-30T07:45:00+03:00", "2026-11-27T16:40:00+03:00"]],
    ["2026-12-02", ["2026-12-01T08:30:00+03:00", "2026-12-01T07:45:00+03:00", "2026-11-30T07:45:00+03:00", "2026-11-27T16:40:00+03:00"]],
    ["2026-12-03", ["2026-12-02T08:30:00+03:00", "2026-12-02T07:45:00+03:00", "2026-12-01T07:45:00+03:00", "2026-11-30T07:45:00+03:00"]],
  ])("день показа %s по исходным данным — ноябрь", (today, booked) => {
    expect(spokenMonth(today, booked.map((booked_at) => ({ booked_at })))).toEqual(wholeNovember);
  });

  it("25.11 — ноябрь по сегодня, как было", () => {
    expect(spokenMonth("2026-11-25", [...november, ...ops("2026-10", 6)])).toEqual({ key: "2026-11", index: 10, from: "2026-11-01", to: "2026-11-25" });
  });

  it("в январе прошлый месяц — декабрь прошлого года", () => {
    const december = ops("2026-12", 6);
    const last = { key: "2026-12", index: 11, from: "2026-12-01", to: "2026-12-31" };
    expect(spokenMonth("2027-01-01", december)).toEqual(last);
    expect(spokenMonth("2027-01-03", [...ops("2027-01", 4), ...december])).toEqual(last);
    expect(spokenMonth("2027-01-03", [...ops("2027-01", 5), ...december])).toEqual({ key: "2027-01", index: 0, from: "2027-01-01", to: "2027-01-03" });
  });

  it("счёт новый, в прошлом месяце операций нет — остаётся текущий", () => {
    expect(spokenMonth("2026-12-01", []).key).toBe("2026-12");
    expect(spokenMonth("2026-12-02", ops("2026-12", 2)).key).toBe("2026-12");
    expect(spokenMonth("2026-12-02", [...ops("2026-12", 2), ...ops("2026-10", 6)]).key).toBe("2026-12");
  });
});

describe("«Обзор» говорит о том же месяце, что и его числа", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  /** «Обзор» на этот день; операции заглушки кончаются 24.11.2026, свежие — сверху. */
  async function openOverview(day: string, fresh = 0): Promise<Api> {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(`${day}T10:00:00+03:00`) });
    const api = createApi("mock");
    const extra = Array.from({ length: fresh }, (_, i) => ({
      id: `tr_new_${i}`, account_id: "acc_byn_main", booked_at: `${day}T0${i}:30:00+03:00`, direction: "debit", amount: "45.00", currency: "BYN", purpose: "Комиссия за обслуживание счёта",
    })) as Transaction[]; // prettier-ignore
    const list = api.bank.listTransactions.bind(api.bank);
    api.bank.listTransactions = async (...args) => [...extra, ...(await list(...args))];
    vi.spyOn(api.money, "spending");
    const user = userEvent.setup();
    render(
      <SessionProvider api={api}>
        <MemoryRouter initialEntries={["/"]}>
          <AppRoutes />
        </MemoryRouter>
      </SessionProvider>,
    );
    await user.click(screen.getByRole("button", { name: t("login.demo_button") }));
    await user.click(await screen.findByRole("link", { name: t("v4.nav.overview") }));
    return api;
  }

  it.each([
    ["2026-12-01", 0],
    ["2026-12-03", 4],
  ])("%s, операций в декабре %i: «Пришло в ноябре», «Траты в ноябре» — и траты спрошены за ноябрь", async (day, fresh) => {
    const api = await openOverview(day, fresh);
    expect(await screen.findByText(t("v7.bank.came", { month: "ноябре" }))).toBeInTheDocument();
    expect(screen.getByText(t("v7.bank.went", { month: "ноябре" }))).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: t("v2.tile.spending", { month: "ноябре" }) })).toBeInTheDocument();
    expect(screen.queryByText(new RegExp(t("v7.bank.quiet", { month: "декабре" })))).toBeNull();
    expect(api.money.spending).toHaveBeenCalledWith(expect.anything(), "2026-11-01", "2026-11-30", "category");
  });

  it("03.12, пять операций: речь о декабре", async () => {
    const api = await openOverview("2026-12-03", 5);
    expect(await screen.findByRole("heading", { name: t("v2.tile.spending", { month: "декабре" }) })).toBeInTheDocument();
    expect(api.money.spending).toHaveBeenCalledWith(expect.anything(), "2026-12-01", "2026-12-03", "category");
    expect(api.money.spending).not.toHaveBeenCalledWith(expect.anything(), "2026-11-01", "2026-11-30", "category");
  });

  it("25.11: как было — ноябрь по сегодня", async () => {
    const api = await openOverview("2026-11-25");
    expect(await screen.findByText(t("v7.bank.came", { month: "ноябре" }))).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: t("v2.tile.spending", { month: "ноябре" }) })).toBeInTheDocument();
    expect(api.money.spending).toHaveBeenCalledWith(expect.anything(), "2026-11-01", "2026-11-25", "category");
  });
});
