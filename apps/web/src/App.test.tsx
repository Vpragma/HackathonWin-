import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "./App";
import { SessionProvider } from "./session/SessionProvider";
import { createApi, ApiError, type Api } from "./api";
import { t } from "./texts";
import { docTitle } from "./components/docTitle";
import { TransactionsList } from "./components/TransactionsList";

function renderApp(api: Api = createApi("mock"), path = "/") {
  return render(
    <SessionProvider api={api}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
}

// Testing Library сводит неразрывные пробелы к обычным, поэтому в ожиданиях — обычные пробелы.
describe("вход и главный экран", () => {
  it("без входа нет ни главного экрана, ни чата", () => {
    renderApp();
    expect(screen.getByRole("heading", { name: t("login.title") })).toBeInTheDocument();
    expect(screen.queryByLabelText(t("chat.input_label"))).not.toBeInTheDocument();
  });

  it("демо-ИП входит и видит свои счета, операции, документы и помощника", async () => {
    const user = userEvent.setup();
    renderApp();
    await user.click(screen.getByRole("button", { name: t("login.demo_button") }));

    expect((await screen.findAllByText("ИП Кравченко О. Н.")).length).toBeGreaterThan(0);
    const accounts = await screen.findByRole("region", { name: t("home.accounts_title") });
    expect(within(accounts).getByText("•• 0001")).toBeInTheDocument();
    expect(within(accounts).getAllByText("3 870,40 BYN").length).toBeGreaterThan(0);
    expect(screen.getByText(docTitle({ type: "payment_order", number: "57" }))).toBeInTheDocument();
    expect(screen.getByLabelText(t("chat.input_label"))).toBeInTheDocument();
  });

  it("второй ИП видит только свои данные", async () => {
    const user = userEvent.setup();
    renderApp();
    await user.click(screen.getByRole("button", { name: t("login.demo_second_button") }));

    expect((await screen.findAllByText("ИП Мельник Д. А.")).length).toBeGreaterThan(0);
    expect((await screen.findAllByText("512,75 BYN")).length).toBeGreaterThan(0);
    expect(screen.queryByText("ИП Кравченко О. Н.")).not.toBeInTheDocument();
    expect(screen.queryByText(/Белмебельторг/)).not.toBeInTheDocument();
    expect(screen.getAllByText(t("home.documents_empty")).length).toBeGreaterThan(0);
  });

  it("истёкший пропуск возвращает на вход с объяснением", async () => {
    const api = createApi("mock");
    const user = userEvent.setup();
    api.bank.listAccounts = async () => {
      throw new ApiError(401, { code: "UNAUTHORIZED" as never, message: "Пропуск истёк" });
    };
    renderApp(api);
    await user.click(screen.getByRole("button", { name: t("login.demo_button") }));
    expect(await screen.findByText(t("login.errors.session_expired"))).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: t("login.title") })).toBeInTheDocument();
  });

  it("банк не ответил — экран говорит, что случилось, и предлагает повторить", async () => {
    const api = createApi("mock");
    const user = userEvent.setup();
    let calls = 0;
    const original = api.bank.listAccounts;
    api.bank.listAccounts = async (token) => {
      calls += 1;
      if (calls === 1) throw new ApiError(503, { code: "BANK_UNAVAILABLE", message: "Банк недоступен" });
      return original(token);
    };
    renderApp(api);
    await user.click(screen.getByRole("button", { name: t("login.demo_button") }));
    expect(await screen.findByText(t("home.load_error"))).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("actions.retry") }));
    expect((await screen.findAllByText("ИП Кравченко О. Н.")).length).toBeGreaterThan(0);
    expect(await screen.findByRole("region", { name: t("home.accounts_title") })).toBeInTheDocument();
  });

  it("выход гасит сессию и возвращает на экран входа", async () => {
    const user = userEvent.setup();
    renderApp();
    await user.click(screen.getByRole("button", { name: t("login.demo_button") }));
    await user.click((await screen.findAllByRole("button", { name: t("actions.logout") }))[0]);
    expect(screen.getByRole("heading", { name: t("login.title") })).toBeInTheDocument();
    expect(sessionStorage.getItem("hw.session.v1")).toBeNull();
  });

  it("пропуски живут только во вкладке: localStorage пуст", async () => {
    const user = userEvent.setup();
    localStorage.clear();
    renderApp();
    await user.click(screen.getByRole("button", { name: t("login.demo_button") }));
    await screen.findByRole("region", { name: t("home.accounts_title") });
    expect(localStorage.length).toBe(0);
  });

  it("название контрагента и назначение с HTML выводятся текстом, а не разметкой", async () => {
    const api = createApi("mock");
    const user = userEvent.setup();
    const original = api.bank.listTransactions;
    api.bank.listTransactions = async (token, id, limit) => {
      const items = await original(token, id, limit);
      return [
        {
          ...items[0],
          id: "tr_html",
          counterparty_name: '<img src=x onerror="window.__pwned=1">ООО «Ловушка»',
          purpose: "<script>window.__pwned=2</script>Оплата",
        },
        ...items,
      ];
    };
    const { container } = renderApp(api);
    await user.click(screen.getByRole("button", { name: t("login.demo_button") }));
    expect(await screen.findByText('<img src=x onerror="window.__pwned=1">ООО «Ловушка»')).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect((window as unknown as { __pwned?: number }).__pwned).toBeUndefined();
  });

  it("текст банка при неудачном входе человеку не показывается — только текст из texts/", async () => {
    const api = createApi("mock");
    const user = userEvent.setup();
    api.bank.demoLogin = async () => {
      throw new ApiError(404, { code: "NOT_FOUND", message: "Нет такого демо-клиента" });
    };
    renderApp(api);
    await user.click(screen.getByRole("button", { name: t("login.demo_button") }));
    expect(await screen.findByText(t("login.errors.demo_unavailable"))).toBeInTheDocument();
    expect(screen.queryByText(/Нет такого демо-клиента/)).toBeNull();
  });

  it("название банка на экране входа — один раз", () => {
    renderApp();
    expect(screen.getAllByText(new RegExp(t("app.bank_name")))).toHaveLength(1);
  });

  it("выписка: назначение платежа с HTML — текстом", () => {
    const { container } = render(
      <MemoryRouter>
        <TransactionsList
          items={[
            { id: "x", account_id: "a", booked_at: "2026-11-24", direction: "credit", amount: "1.00", currency: "BYN", counterparty_name: "ИП Тест", purpose: "<script>window.__pwned=2</script>Оплата" },
          ]}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText("<script>window.__pwned=2</script>Оплата")).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
  });
});
