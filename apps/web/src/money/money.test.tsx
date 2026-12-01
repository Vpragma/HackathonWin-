import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "../App";
import { createApi, type Api } from "../api";
import { isBankFileUrl } from "../api/money";
import { TurnView } from "../chat/TurnView";
import type { ChatTurn } from "../chat/useChat";
import type { AgentResponse } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { SessionProvider } from "../session/SessionProvider";
import { upcomingRows } from "../home/Dashboard";
import { detailRows } from "../sign/DocDetails";
import { t } from "../texts";
import { firstAmount } from "./LoansScreen";
import { kop, monthBounds, monthsBack } from "./num";

async function openScreen(path: string, api: Api = createApi("mock"), tab?: string) {
  const user = userEvent.setup();
  render(
    <SessionProvider api={api}>
      <MemoryRouter initialEntries={["/"]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
  await user.click(screen.getByRole("button", { name: t("login.demo_button") }));
  const nav = await screen.findByRole("navigation", { name: t("nav.main") });
  await user.click(within(nav).getByRole("link", { name: new RegExp(path) }));
  if (tab) await user.click(await screen.findByRole("tab", { name: tab }));
  return user;
}

describe("числа для рисования и периоды", () => {
  it("сумма строкой превращается в копейки только для длины столбца", () => {
    expect(kop("1240.50")).toBe(124050);
    expect(kop("0.07")).toBe(7);
    expect(kop("-15.5")).toBe(-1550);
    expect(kop("не число")).toBe(0);
  });

  it("«три месяца» — текущий месяц и два предыдущих, год переходит назад", () => {
    expect(monthsBack("2026-11-25", 3)).toBe("2026-09-01");
    expect(monthsBack("2026-01-10", 3)).toBe("2025-11-01");
    expect(monthsBack("2026-11-25", 12)).toBe("2025-12-01");
    expect(monthBounds("2026-02")).toEqual({ from: "2026-02-01", to: "2026-02-28" });
    expect(monthBounds("2024-02").to).toBe("2024-02-29");
  });

  it("файл скачивается только со своего адреса банка", () => {
    expect(isBankFileUrl("/bank/api/v1/accounts/acc_1/statement-file?format=pdf&date_from=2026-09-01&q=Evolution")).toBe(true);
    expect(isBankFileUrl("/bank/api/v1/documents/doc_1/certificate")).toBe(true);
    expect(isBankFileUrl("https://evil.example/bank/api/v1/x")).toBe(false);
    expect(isBankFileUrl("//evil.example/bank/api/v1/x")).toBe(false);
    expect(isBankFileUrl("/agent/api/v1/chat")).toBe(false);
    expect(isBankFileUrl("javascript:alert(1)")).toBe(false);
  });
});

describe("расчёт досрочного погашения", () => {
  it("открывается с суммой, которая подходит под договор: 2 000, а если долг меньше — половина долга, не меньше минимума", () => {
    expect(firstAmount({ balance: "7500.00", min_early: "100.00" })).toBe("2000");
    expect(firstAmount({ balance: "600.00", min_early: "100.00" })).toBe("300");
    expect(firstAmount({ balance: "150.00", min_early: "100.00" })).toBe("100");
    expect(firstAmount({ balance: "2000.00", min_early: "99.50" })).toBe("1000");
  });
});

// периоды экранов считаются от сегодня, а операции заглушки — на 25.11.2026: без этого числа теста менялись бы в полночь
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-11-25T10:00:00+03:00") });
});
afterEach(() => {
  vi.useRealTimers();
});

describe("экраны «Деньги под контролем»", () => {
  it("«Аналитика»: категории графиком и таблицей, нажатие на строку открывает операции", async () => {
    const user = await openScreen(t("nav.analytics"));
    const cat = await screen.findByRole("region", { name: t("money.analytics.by_category") });
    // итог — в центре кольца (над графиком категорий он больше не повторяется), строки графика — по категориям
    // сразу видны главные категории, остальные — по кнопке: месяцы помещаются на первый экран
    await user.click(await within(cat).findByRole("button", { name: /Ещё категории/ }));
    expect(await within(cat).findByText("412,00 BYN")).toBeInTheDocument();
    await user.click(within(cat).getByRole("button", { name: /Поездки/ }));
    const ops = await screen.findByRole("region", { name: t("money.operations_of", { name: "Поездки" }) });
    expect(within(ops).getByText("Авиакасса «Крыло»")).toBeInTheDocument();
    expect(within(ops).getByText(/MCC 4511/)).toBeInTheDocument();
    await user.click(within(cat).getByRole("button", { name: t("money.view_table") }));
    expect(within(cat).getByRole("table", { name: t("money.analytics.by_category") })).toBeInTheDocument();
    expect(within(cat).getByRole("rowheader", { name: "Поездки" })).toBeInTheDocument();
    expect(within(cat).getByText(/16.515,70.BYN/)).toBeInTheDocument(); // «Итого» таблицы
    // находки экономии: кнопка действия ведёт в чат
    const save = screen.getByRole("region", { name: t("money.savings.title") });
    expect(await within(save).findByText("≈ 279,68 BYN в год")).toBeInTheDocument();
    expect(within(save).getByRole("button", { name: t("money.savings.actions.switch_plan", { plan: "Лёгкий" }) })).toBeInTheDocument();
  });

  it("«Выписка»: отбор по слову меняет итоги, файлы скачиваются кнопками", async () => {
    const api = createApi("mock");
    const spy = vi.spyOn(api.money, "statementFile");
    const user = await openScreen(t("nav.operations"), api);
    expect(await screen.findByTestId("statement-count")).toBeInTheDocument();
    await user.type(screen.getByLabelText(t("money.statement.word_label")), "Evolution");
    await user.click(screen.getByRole("button", { name: t("money.statement.apply") }));
    expect(await screen.findByText(/только со словом «Evolution»/)).toBeInTheDocument();
    expect(screen.getByTestId("statement-credit").textContent).toMatch(/2\s400,00\sBYN/);
    expect(screen.getByTestId("statement-count").textContent).toBe("1");
    URL.createObjectURL = vi.fn(() => "blob:mock");
    URL.revokeObjectURL = vi.fn();
    await user.click(screen.getByRole("button", { name: t("money.statement.download_pdf") }));
    expect(spy).toHaveBeenCalledWith(expect.any(String), expect.any(String), expect.objectContaining({ word: "Evolution" }), "pdf");
  });

  it("«Карты»: сравнение и расчёт по категориям, «Оформить» уходит помощнику", async () => {
    const user = await openScreen(t("nav.products"), undefined, t("v2.products.cards"));
    const best = await screen.findByRole("region", { name: "Бизнес-карта «Поездки»" });
    expect(within(best).getByText(t("money.cards.best"))).toBeInTheDocument();
    expect(within(best).getByText(t("money.cards.net_label"))).toBeInTheDocument();
    expect(screen.queryByText(t("money.cards.unreliable"))).toBeNull();
    await user.click(within(best).getByRole("button", { name: t("money.cards.order") }));
    // фраза ушла в разговор на главном экране
    expect(await screen.findByText("Оформи карту «Поездки»")).toBeInTheDocument();
  });

  it("«Карты»: расчёт ненадёжный — так и сказано, и ни одна карта не названа выгоднее", async () => {
    const api = createApi("mock");
    const real = api.money.cashback.bind(api.money);
    api.money.cashback = async (token, months) => ({ ...(await real(token, months)), reliable: false });
    await openScreen(t("nav.products"), api, t("v2.products.cards"));
    expect(await screen.findByText(t("money.cards.unreliable"))).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Бизнес-карта «Поездки»" })).toBeInTheDocument();
    expect(screen.queryByText(t("money.cards.best"))).toBeNull();
    expect(screen.getByText(t("v6.voice.cards_none"), { exact: false })).toBeInTheDocument();
  });

  it("«Карты»: дневной лимит не похож на остаток — сначала слова, потом числа", async () => {
    await openScreen(t("nav.products"), undefined, t("v2.products.cards"));
    expect(await screen.findByText(/Лимит на день: потрачено/)).toBeInTheDocument();
    expect(document.querySelector(".product--card .big-money")).toBeNull();
  });

  it("«Кредит»: график сходится, расчёт досрочного платежа — от банка, подготовка — через помощника", async () => {
    const user = await openScreen(t("nav.products"), undefined, t("v2.products.credit"));
    expect(await screen.findByText("Кредит на пополнение оборотных средств")).toBeInTheDocument();
    const schedule = screen.getByRole("table", { name: t("money.loans.schedule_title") });
    expect(within(schedule).getAllByRole("row")).toHaveLength(5);
    const input = screen.getByLabelText(t("money.loans.calc_amount"));
    await user.clear(input);
    await user.type(input, "300");
    const modes = await screen.findByRole("radiogroup", { name: t("money.loans.calc_modes_label") });
    expect(within(modes).getAllByRole("radio")).toHaveLength(2);
    expect(within(modes).getAllByText(/Экономия на процентах 12,00 BYN/)).toHaveLength(2);
    await user.click(screen.getByRole("button", { name: t("money.loans.prepare") }));
    expect(await screen.findByText("Внеси досрочно 300 по кредиту, сократи срок")).toBeInTheDocument();
  });
});

describe("график и карточки в ответе помощника (Р-48: только ссылки на факты)", () => {
  const answer: AgentResponse = {
    kind: "answer",
    trace_id: "tr",
    session_id: "s",
    summary: "На поездки — 2 072,02 BYN, на продукты — 944,32 BYN: на поездки больше на 1 127,70 BYN.",
    facts: [
      { id: "f1", label: "Поездки: расходы", value: "2 072,02", raw: "2072.02", unit: "BYN", kind: "money", source: "bank" },
      { id: "f2", label: "Продукты: расходы", value: "944,32", raw: "944.32", unit: "BYN", kind: "money", source: "bank" },
      { id: "f3", label: "Экономия на пакете услуг за год", value: "279,68", raw: "279.68", unit: "BYN", kind: "money", source: "bank" },
      { id: "f4", label: "Стоимость на другом пакете", value: "99,39", raw: "99.39", unit: "BYN", kind: "money", source: "bank" },
    ],
    view: {
      chart: { kind: "compare", title_text: "Расходы за полгода", bars: [{ key: "travel", bar_label: "Поездки", fact_id: "f1", tone: "neutral" }, { key: "groceries", bar_label: "Продукты", fact_id: "f2", tone: "neutral" }] },
      items: [{ key: "tariff_plan", title_text: "Пакет услуг", fact_id: "f3", kind: "per_year", detail_fact_ids: ["f4"], action_label: "Перейти на «Лёгкий»", action_text: "Смени пакет услуг на «Лёгкий»" }],
      files: [
        { file_label: "Скачать PDF", file_url: "/bank/api/v1/accounts/acc_1/statement-file?format=pdf", file_name: "statement.pdf" },
        { file_label: "Чужой файл", file_url: "https://evil.example/x.pdf", file_name: "x.pdf" },
      ],
      link_url: "/analytics",
      link_label: "Открыть аналитику",
    },
  };

  function renderTurn(onAsk: (text: string) => void) {
    const turn: ChatTurn = { key: "t1", text: "Куда я трачу больше?", askedAt: "2026-11-25T10:00:00+03:00", plan: [], steps: [], answer, phase: "done", recoverTries: 0 };
    return render(
      <SessionProvider api={createApi("mock")}>
        <MemoryRouter>
          <TurnView turn={turn} busy={false} onChoose={() => undefined} onAsk={onAsk} onPrefill={() => undefined} onBankChanged={() => undefined} onRetry={() => undefined} />
        </MemoryRouter>
      </SessionProvider>,
    );
  }

  it("столбцы берут числа из фактов, кнопка карточки отправляет фразу, чужой файл не показывается", async () => {
    const onAsk = vi.fn();
    const user = userEvent.setup();
    renderTurn(onAsk);
    const chart = screen.getByRole("list", { name: "Расходы за полгода" });
    expect(within(chart).getByRole("button", { name: /Поездки.*2 072,02 BYN/ })).toBeInTheDocument();
    expect(within(chart).getByRole("button", { name: /Продукты.*944,32 BYN/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /≈ 279,68 BYN в год|Экономия на пакете услуг/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Перейти на «Лёгкий»" }));
    expect(onAsk).toHaveBeenCalledWith("Смени пакет услуг на «Лёгкий»");
    expect(screen.getByRole("button", { name: /Скачать PDF/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Чужой файл/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Открыть аналитику/ })).toHaveAttribute("href", "/analytics");
    // итог текстом остаётся: график его не заменяет
    expect(screen.getByText(/на поездки больше на/)).toBeInTheDocument();
  });
});

describe("главный экран: платёж по кредиту в «Ближайших платежах»", () => {
  it("кредит и обязательные платежи — одной лентой по датам; закрытый кредит и оплаченное не показываются", () => {
    const obligations = [
      { id: "o1", kind: "tax", title: "Подоходный налог", amount: "325.00", currency: "BYN", due_date: "2026-12-07", recipient_id: "cp", status: "upcoming" },
      { id: "o2", kind: "fszn", title: "Взносы в ФСЗН", amount: "875.00", currency: "BYN", due_date: "2026-12-25", recipient_id: "cp", status: "upcoming" },
      { id: "o3", kind: "tax", title: "Уже оплачено", amount: "1.00", currency: "BYN", due_date: "2026-12-01", recipient_id: "cp", status: "paid" },
    ] as never[];
    const loan = { id: "loan_1", status: "active", overdue: false, next_payment: { n: 17, due: "2026-12-15", payment: "587.56", principal: "528.49", interest: "59.07", balance: "3901.99", paid: false } };
    const rows = upcomingRows(obligations, [loan, { ...loan, id: "loan_2", status: "closed" }] as never[]);
    expect(rows.map((r) => r.id)).toEqual(["o1", "loan_1", "o2"]);
    expect(rows[1]).toMatchObject({ title: t("dash.upcoming_loan"), amount: "587.56", loan: true });
  });
});

describe("карточка подписи: строки документов «денег»", () => {
  const doc = (over: Partial<Document>): Document => ({ id: "doc_1", number: "167", status: "DRAFT", currency: "BYN", created_at: "2026-11-25T10:00:00+03:00", fingerprint: "fp", ...over }) as Document;

  it("досрочное погашение: что изменится и сколько сэкономится — из документа", () => {
    const rows = detailRows(doc({ type: "loan_repayment", amount: "2000.00", details: { loan_id: "l1", mode: "reduce_term", contract: "КР-118/25", saved: "182.93", last_due_before: "2027-07-15", last_due_after: "2027-04-15", balance_after: "2430.48" } }));
    const text = rows.map(([label, value]) => `${label}: ${value}`).join("\n").replace(/ /g, " ");
    expect(text).toContain("договор № КР-118/25");
    expect(text).toContain("Сократится срок");
    expect(text).toContain("15.04.2027 вместо 15.07.2027");
    expect(text).toContain("182,93 BYN");
  });

  it("справка: вид, язык и дата; заявка на карту и пакет — название от банка", () => {
    const cert = detailRows(doc({ type: "request", details: { kind: "certificate_balance", language: "en", as_of: "2026-11-25", fee: "5.00" } }));
    expect(cert.map((r) => r[1].replace(/ /g, " "))).toEqual(["Об остатке на счёте", "25.11.2026", "Английский", "5,00 BYN"]);
    expect(detailRows(doc({ type: "request", details: { kind: "card_order", product_id: "cardp_trip", title: "Бизнес-карта «Поездки»" } }))[0][1]).toBe("Бизнес-карта «Поездки»");
    expect(detailRows(doc({ type: "request", details: { kind: "operator" } }))).toEqual([]);
    expect(detailRows(doc({ type: "payment_order" }))).toEqual([]);
  });
});
