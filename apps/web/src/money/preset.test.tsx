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

  // круг 2 проверяющих, находки 44–46: ноль на месте того, что не показано, — неправда; «Вся выписка» — вся
  it.each<BankId>(["a", "b"])("банк %s: «Вся выписка» снимает и направление, и слово, и сумму", async (bank) => {
    const user = userEvent.setup();
    await open(bank, "from=2026-11-01&to=2026-11-25&dir=credit&q=%D0%BC%D0%B5%D0%B1%D0%B5%D0%BB%D1%8C&amount=800.00");
    await user.click(await screen.findByRole("button", { name: t("money.statement.preset_all") }, { timeout: 4000 }));
    expect(screen.getByRole("button", { name: t("money.statement.direction.all") })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText(t("money.statement.word_label"))).toHaveValue("");
    await waitFor(() => expect(screen.queryByText(t("money.statement.not_shown"))).not.toBeInTheDocument(), { timeout: 4000 });
    const rows = bank === "a" ? () => Number(screen.getByTestId("statement-count").textContent) : () => document.querySelectorAll(".bb-move").length;
    await waitFor(() => expect(rows()).toBeGreaterThan(3), { timeout: 4000 });
  });

  it.each([
    ["credit", "preset_credit", "statement-debit", "statement-credit"],
    ["debit", "preset_debit", "statement-credit", "statement-debit"],
  ] as const)("отбор «%s»: сказано словами, а на месте спрятанного — «не показано», не 0,00", async (dir, words, gone, shown) => {
    await open("a", `from=2026-09-01&to=2026-11-25&dir=${dir}`);
    expect(await screen.findByText(new RegExp(`Отбор из ответа помощника: .*${t(`money.statement.${words}`)}`), undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(await screen.findByTestId(gone, undefined, { timeout: 4000 })).toHaveTextContent(t("money.statement.not_shown"));
    expect(screen.getByTestId(shown)).toHaveTextContent(/BYN/);
    expect(screen.queryByText(/^0,00/)).not.toBeInTheDocument();
  });

  it("сменил направление руками — в строке отбора новое, а не то, что было в ссылке", async () => {
    const user = userEvent.setup();
    await open("a", "from=2026-09-01&to=2026-11-25&dir=credit");
    await screen.findByText(new RegExp(t("money.statement.preset_credit")), undefined, { timeout: 4000 });
    await user.click(screen.getByRole("button", { name: t("money.statement.direction.debit") }));
    expect(await screen.findByText(new RegExp(t("money.statement.preset_debit")), undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.queryByText(new RegExp(t("money.statement.preset_credit")))).not.toBeInTheDocument();
  });

  it("банк Б: при отборе «Списания» — «не показано» на месте поступлений", async () => {
    await open("b", "from=2026-09-01&to=2026-11-25&dir=debit");
    const strip = await screen.findByLabelText(t("money.statement.totals_label"), undefined, { timeout: 4000 });
    expect(strip).toHaveTextContent(`${t("bankb.movements.credit")}${t("money.statement.not_shown")}`);
  });

  it.each<[BankId, "pdf" | "csv"]>([
    ["a", "pdf"],
    ["a", "csv"],
    ["b", "csv"],
  ])("банк %s: файл %s скачан — видно имя", async (bank, format) => {
    const user = userEvent.setup();
    URL.createObjectURL ??= () => "blob:test";
    URL.revokeObjectURL ??= () => undefined;
    await open(bank, "from=2026-11-01&to=2026-11-25&dir=credit");
    await user.click(await screen.findByRole("button", { name: t(`money.statement.download_${format}`) }, { timeout: 4000 }));
    expect(await screen.findByText(t("money.file_saved", { name: `statement_20261101_20261125.${format}` }), undefined, { timeout: 4000 })).toBeInTheDocument();
  });
});
