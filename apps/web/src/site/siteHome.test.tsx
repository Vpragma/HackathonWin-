import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "../App";
import { createApi } from "../api";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { config } from "../config";

// Запись человека 02.12 07:40, Г: на сайте корневой адрес — три банка отдельными входами; вход в «Вежу» и «Браму» —
// свой экран «Войти как» со списком клиентов, а не одна общая кнопка.

function renderSite(path = "/") {
  return render(
    <SessionProvider api={createApi("mock")}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
}

describe("сайт: три банка", () => {
  beforeEach(() => {
    sessionStorage.clear();
    sessionStorage.setItem("hw.mock.site", "1");
    // режим сайта — как на сервере: /_serve/config отвечает «сайт по ссылке»
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ public: true, staff: true }), { headers: { "Content-Type": "application/json" } })));
  });

  it("корневой адрес — банк из ТЗ первым и крупно, ниже «Вежа» и «Брама», ссылка «Два банка»", async () => {
    renderSite();
    const main = await screen.findByRole("link", { name: /Банк из задания хакатона/ });
    expect(main).toHaveAttribute("href", "/tz");
    expect(screen.getByRole("button", { name: new RegExp(config.bankName) })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: new RegExp(config.bankBName) })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Два банка — один помощник/ })).toHaveAttribute("href", "/two-banks");
    expect(screen.queryByRole("button", { name: t("login.guest_button") })).not.toBeInTheDocument();
  });

  it("«Вежа» → экран «Войти как» со списком клиентов → вход выбранным клиентом", async () => {
    const user = userEvent.setup();
    renderSite();
    await user.click(await screen.findByRole("button", { name: new RegExp(config.bankName) }));
    expect(await screen.findByRole("heading", { name: t("login.as_title") })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("login.guest_button") })).not.toBeInTheDocument();
    const clients = screen.getAllByRole("button", { name: /ИП/ });
    expect(clients.length).toBeGreaterThanOrEqual(2);
    await user.click(clients[0]);
    await waitFor(() => expect(screen.queryByRole("heading", { name: t("login.as_title") })).not.toBeInTheDocument());
    expect(sessionStorage.getItem("hw.session.v1")).toContain("access_token"); // вошёл: пропуск — во вкладке
  });
});
