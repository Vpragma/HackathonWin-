import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { createApi, type Api } from "../api";
import { AppRoutes } from "../App";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { readPreset } from "./preset";

// Круг 2, п. 7 и 74: «Открыть аналитику» и «Выписка» под ответом открывают то, о чём ответ, а не всё подряд.

async function at(path: string, spy: (api: Api) => void): Promise<void> {
  const api = createApi("mock");
  spy(api);
  sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
  render(
    <SessionProvider api={api}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
}

beforeEach(() => sessionStorage.clear());

describe("отбор из ссылки ответа", () => {
  it("категория берётся, чужое и кривое — нет", () => {
    const read = (q: string) => readPreset(new URLSearchParams(q))?.category;
    expect(read("from=2026-11-01&to=2026-11-30&category=tax")).toBe("tax");
    expect(read("from=2026-11-01&to=2026-11-30&category=<b>")).toBe("");
    expect(read("from=2026-11-01&to=2026-11-30")).toBe("");
  });

  it("аналитика: период и категория из ссылки, «Вся аналитика» их снимает", async () => {
    const user = userEvent.setup();
    let spending = vi.fn();
    await at("/analytics?from=2026-11-01&to=2026-11-25&category=rent", (api) => {
      spending = vi.spyOn(api.money, "spending") as never;
    });
    const all = await screen.findByRole("button", { name: t("money.analytics.preset_all") }, { timeout: 8000 });
    await waitFor(() => expect(spending).toHaveBeenCalledWith(expect.anything(), "2026-11-01", "2026-11-25", "category"));
    expect(document.querySelector(".statement__preset")?.textContent?.replace(/\u00a0/g, " ")).toContain("с 01.11.2026 по 25.11.2026, Аренда");
    await user.click(all);
    expect(document.querySelector(".statement__preset")).toBeNull();
  });

  it("операции: категория уходит банку и названа словом ответа", async () => {
    let statement = vi.fn();
    await at("/statement?from=2026-01-01&to=2026-11-25&dir=debit&category=tax", (api) => {
      statement = vi.spyOn(api.money, "statement") as never;
    });
    await waitFor(() => expect(statement).toHaveBeenCalledWith(expect.anything(), expect.anything(), expect.objectContaining({ category: "tax", direction: "debit" })), { timeout: 8000 });
    expect((await screen.findByText(/Отбор из ответа помощника/)).textContent).toContain("категория «Налоги»");
  });
});
