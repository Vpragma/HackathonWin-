import { afterEach, describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import { searchMatch } from "../api/mock/search";
import { AppRoutes } from "../App";
import { chooseBank, type BankId } from "../bankChoice";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { readPreset } from "./preset";

// Ссылка «Выписка» из ответа помощника открывает ровно те операции (круг живых проверяющих, А6); поиск — по словам и
// формам, служебные слова не мешают (А7).

const preset = (query: string) => readPreset(new URLSearchParams(query));

describe("отбор из ссылки", () => {
  it("период, слово, направление, сумма, получатель и счёт", () => {
    expect(preset("from=2026-09-01&to=2026-11-30&q=аренда&dir=debit&amount=800.00&payee=cp_kovalev&account=acc_1")).toEqual({
      from: "2026-09-01", to: "2026-11-30", word: "аренда", direction: "debit", amount: "800.00", payee: "cp_kovalev", account: "acc_1",
    });
  });

  it("периода нет или он кривой — отбора нет; чужое в адресе не берётся", () => {
    expect(preset("q=аренда")).toBeNull();
    expect(preset("from=2026-11-30&to=2026-09-01")).toBeNull();
    expect(preset("from=вчера&to=2026-09-01")).toBeNull();
    expect(preset("from=2026-09-01&to=2026-11-30&dir=sideways&amount=1e9&payee=../../x&account=<b>")).toMatchObject({ direction: "all", amount: "", payee: "", account: "" });
  });
});

describe("поиск по словам", () => {
  it.each([
    ["аренда", true],
    ["оплата за аренду", true],
    ["за аренду Ковалёву", true],
    ["аренда такси", false],
    ["оплата", true],
    ["", true],
  ])("«%s» → %s", (query, found) => {
    expect(searchMatch(query, "ИП Ковалёв Сергей", "Оплата: аренда помещения по договору № 12-А")).toBe(found);
  });

  it("«личные траты» — переводы на личную карту", () => {
    expect(searchMatch("личные траты", "Кравченко Ольга", "Перевод собственных средств на личную карту")).toBe(true);
    expect(searchMatch("личные траты", "Столовая «Обед»", "Оплата картой")).toBe(false);
  });
});

async function open(bank: BankId, query: string): Promise<number> {
  chooseBank(bank);
  const api = createApi("mock");
  const login = await api.bank.demoLogin("main");
  sessionStorage.setItem("hw.session.v1", JSON.stringify(login));
  const accounts = await api.bank.listAccounts(login.access_token);
  const p = preset(query)!;
  const account = accounts.find((a) => a.id === p.account) ?? accounts.find((a) => a.is_default) ?? accounts[0];
  const st = await api.money.statement(login.access_token, account.id, { from: p.from, to: p.to, word: p.word || undefined, direction: p.direction === "all" ? undefined : p.direction, amount: p.amount || undefined, payee: p.payee || undefined });
  render(
    <SessionProvider api={api}>
      <MemoryRouter initialEntries={[`/statement?${query}`]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
  return st.count;
}

describe("страница операций по ссылке из ответа", () => {
  afterEach(() => {
    chooseBank("a");
    sessionStorage.clear();
  });

  it.each<[BankId, string]>([
    ["a", "from=2026-09-01&to=2026-11-25&dir=debit"],
    ["a", "from=2026-11-01&to=2026-11-25&amount=800.00"],
    ["b", "from=2026-09-01&to=2026-11-25&q=%D0%93%D1%83%D1%80%D0%BA%D0%BE"],
    ["b", "from=2026-11-01&to=2026-11-25&dir=credit"],
  ])("банк %s, «%s»: столько же строк, сколько в отборе", async (bank, query) => {
    const count = await open(bank, query);
    await screen.findByText(/Отбор из ответа помощника/, undefined, { timeout: 4000 });
    if (bank === "a") await waitFor(() => expect(screen.getByTestId("statement-count")).toHaveTextContent(String(count)), { timeout: 4000 });
    else await waitFor(() => expect(document.querySelectorAll(".bb-move")).toHaveLength(count), { timeout: 4000 });
  });

  it("«Вся выписка» снимает отбор", async () => {
    await open("a", "from=2026-11-01&to=2026-11-25&amount=800.00");
    await userEvent.click(await screen.findByRole("button", { name: t("money.statement.preset_all") }, { timeout: 4000 }));
    expect(screen.queryByText(/Отбор из ответа помощника/)).not.toBeInTheDocument();
  });
});
