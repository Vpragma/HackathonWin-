import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "../App";
import { createApi, type Api } from "../api";
import type { Transaction } from "../contracts/bank";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { spokenMonth } from "./num";

const op = (booked_at: string) => ({ booked_at });

describe("о каком месяце речь: «Обзор» и главная", () => {
  it("01.12, операций в декабре ещё нет — ноябрь целиком", () => {
    expect(spokenMonth("2026-12-01", [op("2026-11-30T09:00:00+03:00"), op("2026-11-24")])).toEqual({
      key: "2026-11",
      index: 10,
      from: "2026-11-01",
      to: "2026-11-30",
    });
  });

  it("01.12, операция в декабре есть — декабрь по сегодня", () => {
    expect(spokenMonth("2026-12-01", [op("2026-12-01T10:15:00+03:00"), op("2026-11-30")])).toEqual({
      key: "2026-12",
      index: 11,
      from: "2026-12-01",
      to: "2026-12-01",
    });
  });

  it("25.11 — ноябрь по сегодня, как было", () => {
    expect(spokenMonth("2026-11-25", [op("2026-11-24"), op("2026-10-28")])).toEqual({
      key: "2026-11",
      index: 10,
      from: "2026-11-01",
      to: "2026-11-25",
    });
  });

  it("1 января прошлый месяц — декабрь прошлого года", () => {
    expect(spokenMonth("2027-01-01", [op("2026-12-31")])).toEqual({ key: "2026-12", index: 11, from: "2026-12-01", to: "2026-12-31" });
  });

  it("нет операций и в прошлом месяце (новый счёт) — остаётся текущий", () => {
    expect(spokenMonth("2026-12-01", []).key).toBe("2026-12");
    expect(spokenMonth("2026-12-01", [op("2026-10-28")]).key).toBe("2026-12");
  });
});

describe("«Обзор» говорит о том же месяце, что и его числа", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  /** «Обзор» на этот день; операции заглушки кончаются 24.11.2026. */
  async function openOverview(day: string, extra: Transaction[] = []): Promise<Api> {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(`${day}T10:00:00+03:00`) });
    const api = createApi("mock");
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

  it("01.12 без операций: «Пришло в ноябре», «Траты в ноябре» — и траты спрошены за ноябрь", async () => {
    const api = await openOverview("2026-12-01");
    expect(await screen.findByText(t("v7.bank.came", { month: "ноябре" }))).toBeInTheDocument();
    expect(screen.getByText(t("v7.bank.went", { month: "ноябре" }))).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: t("v2.tile.spending", { month: "ноябре" }) })).toBeInTheDocument();
    expect(screen.queryByText(new RegExp(t("v7.bank.quiet", { month: "декабре" })))).toBeNull();
    expect(api.money.spending).toHaveBeenCalledWith(expect.anything(), "2026-11-01", "2026-11-30", "category");
  });

  it("01.12 с операцией: речь о декабре", async () => {
    const api = await openOverview("2026-12-01", [
      { id: "tr_dec", account_id: "acc_byn_main", booked_at: "2026-12-01T09:30:00+03:00", direction: "debit", amount: "45.00", currency: "BYN", purpose: "Комиссия за обслуживание счёта" } as Transaction,
    ]);
    expect(await screen.findByRole("heading", { name: t("v2.tile.spending", { month: "декабре" }) })).toBeInTheDocument();
    expect(api.money.spending).toHaveBeenCalledWith(expect.anything(), "2026-12-01", "2026-12-01", "category");
    expect(api.money.spending).not.toHaveBeenCalledWith(expect.anything(), "2026-11-01", "2026-11-30", "category");
  });

  it("25.11: как было — ноябрь по сегодня", async () => {
    const api = await openOverview("2026-11-25");
    expect(await screen.findByText(t("v7.bank.came", { month: "ноябре" }))).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: t("v2.tile.spending", { month: "ноябре" }) })).toBeInTheDocument();
    expect(api.money.spending).toHaveBeenCalledWith(expect.anything(), "2026-11-01", "2026-11-25", "category");
  });
});
