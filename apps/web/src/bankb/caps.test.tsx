import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { ApiError, createApi, type Api } from "../api";
import { AppRoutes } from "../App";
import { chooseBank } from "../bankChoice";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { AccountCard } from "./parts";
import { PAUSES_MS } from "./useBankCaps";

// Банк не ответил — экран не выдумывает: ни пропавших навсегда разделов, ни чисел, которых банк не называл.

beforeEach(() => chooseBank("b"));
afterEach(() => {
  chooseBank("a");
  sessionStorage.clear();
});

describe("второй банк, когда он молчит", () => {
  it("возможности не пришли с первого раза — раздел «Овердрафт» появляется сам, без перезагрузки", async () => {
    const api = createApi("mock");
    let calls = 0;
    const bank: Api["bank"] = new Proxy(api.bank, {
      get: (target, prop) =>
        prop === "capabilities"
          ? (token: string) => (++calls === 1 ? Promise.reject(new ApiError(502, null, "")) : target.capabilities(token))
          : Reflect.get(target, prop),
    });
    sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
    render(
      <SessionProvider api={{ ...api, bank }}>
        <MemoryRouter initialEntries={["/"]}>
          <AppRoutes />
        </MemoryRouter>
      </SessionProvider>,
    );
    expect(await screen.findByRole("link", { name: t("bankb.nav.orders") })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("bankb.nav.overdraft") })).not.toBeInTheDocument();
    expect(await screen.findByRole("link", { name: t("bankb.nav.overdraft") }, { timeout: PAUSES_MS[0] + 4000 })).toBeInTheDocument();
    expect(calls).toBe(2);
  }, 15_000);

  it("сколько занято из овердрафта, банк не сказал — в карточке счёта только лимит, а не «использовано 0,00»", async () => {
    const api = createApi("mock");
    const { access_token } = await api.bank.demoLogin("main");
    const [account] = await api.bank.listAccounts(access_token);
    const balance = await api.bank.getBalance(access_token, account.id);
    const card = (overdraft: Parameters<typeof AccountCard>[0]["overdraft"]) => (
      <MemoryRouter>
        <AccountCard item={{ account, balance }} overdraft={overdraft} />
      </MemoryRouter>
    );
    const view = render(card(null));
    expect(screen.getByText("Овердрафт: лимит 3 000,00 BYN")).toBeInTheDocument();
    expect(screen.queryByText(/использовано/)).not.toBeInTheDocument();
    view.rerender(card(await api.bank.overdraft(access_token)));
    expect(screen.getByText("Овердрафт: использовано 0,00 из 3 000,00 BYN")).toBeInTheDocument();
  });
});
