import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import { AppRoutes } from "../App";
import { chooseBank, type BankId } from "../bankChoice";
import { spokenMonth } from "../money/num";
import type { SpendingReport } from "../contracts/bank_money";
import { SessionProvider } from "../session/SessionProvider";
import { HomeRows } from "./HomeSheet";

/** Главная первого числа: операций месяца ещё нет — строка говорит о прошлом и ведёт в аналитику за него же. */
const row = (today: string, days: string[]) => {
  const spoken = spokenMonth(today, days.map((booked_at) => ({ booked_at })));
  render(
    <MemoryRouter>
      <HomeRows accounts={[]} spend={null} spoken={spoken} onFile={() => undefined} />
    </MemoryRouter>,
  );
  return screen.getByRole("link", { name: /Траты/ });
};

describe("«Траты» на главной", () => {
  it.each([
    ["01.12 без операций", "2026-12-01", ["2026-11-30"], "ноябре", "/analytics?from=2026-11-01&to=2026-11-30"],
    ["01.12 с операцией", "2026-12-01", ["2026-12-01"], "декабре", "/analytics?from=2026-12-01&to=2026-12-01"],
    ["25.11", "2026-11-25", ["2026-11-24"], "ноябре", "/analytics?from=2026-11-01&to=2026-11-25"],
  ] as const)("%s", (_name, today, days, month, href) => {
    const link = row(today, [...days]);
    expect(link).toHaveTextContent(new RegExp(`Траты\\sв\\s${month}`));
    expect(link).toHaveAttribute("href", href);
  });

  it("название, сумма и ссылка — из одного отчёта банка", () => {
    const report = { count: 3, currency: "BYN", date_from: "2026-11-01", date_to: "2026-11-30", group_by: "category", total: "567.10" } as SpendingReport;
    render(
      <MemoryRouter>
        <HomeRows accounts={[]} spend={report} spoken={spokenMonth("2026-12-01", [{ booked_at: "2026-12-01" }])} onFile={() => undefined} />
      </MemoryRouter>,
    );
    const link = screen.getByRole("link", { name: /Траты/ });
    expect(link).toHaveTextContent(/Траты\sв\sноябре\s*567,10/);
    expect(link).toHaveAttribute("href", "/analytics?from=2026-11-01&to=2026-11-30");
  });
});

describe("аналитика открывается за тот же месяц в обоих банках", () => {
  afterEach(() => {
    chooseBank("a");
    sessionStorage.clear();
  });

  it.each<BankId>(["a", "b"])("банк %s", async (bank) => {
    chooseBank(bank);
    const api = createApi("mock");
    sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
    // у заглушки два банка за одним именем: подмена стоит перед обоими и зовёт настоящую
    const spending = vi.fn();
    const real = api.money;
    api.money = new Proxy(real, {
      get: (target, prop) =>
        prop === "spending"
          ? (...args: Parameters<typeof real.spending>) => {
              spending(...args);
              return real.spending(...args);
            }
          : Reflect.get(target, prop),
    });
    render(
      <SessionProvider api={api}>
        <MemoryRouter initialEntries={["/analytics?from=2026-11-01&to=2026-11-30"]}>
          <AppRoutes />
        </MemoryRouter>
      </SessionProvider>,
    );
    await waitFor(() => expect(spending).toHaveBeenCalledWith(expect.anything(), "2026-11-01", "2026-11-30", "category"), { timeout: 8000 });
    await waitFor(() => expect(document.querySelector(".statement__preset")?.textContent?.replace(/ /g, " ")).toContain("с 01.11.2026 по 30.11.2026"));
  });
});
