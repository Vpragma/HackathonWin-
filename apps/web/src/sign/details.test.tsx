import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import type { Document } from "../contracts/bank";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { orderName } from "../bankb/docs";
import { detailRows } from "./DocDetails";
import { SignatureCard } from "./SignatureCard";

// Круг 2, п. 38 и 34: подписывали продажу долларов и не видели ни курса, ни сколько поступит; перевод себе выглядел чужим.

const doc = (over: Partial<Document>): Document =>
  ({ id: "doc_1", number: "177", status: "DRAFT", currency: "BYN", created_at: "2026-11-30T10:00:00+03:00", fingerprint: "fp", status_history: [], ...over }) as Document;

const FX = doc({
  type: "fx_order",
  title: "Заявка на конвертацию",
  amount: "200.00",
  total_debit: "200.00",
  fee: "0.00",
  currency: "USD",
  details: { amount_side: "sell", rate: "2.9600", rate_kind: "buy", sell_amount: "200.00", sell_currency: "USD", buy_amount: "592.00", buy_currency: "BYN" },
  payee: { id: "x", name: "Индивидуальный предприниматель Гость 3", unp: "995000030", iban: "BY97XUCB30130000000100010001", verified: true } as unknown as Document["payee"],
});
const DEPOSIT = doc({
  type: "deposit_order",
  title: "Заявка на депозит",
  amount: "1000.00",
  total_debit: "1000.00",
  details: { offer_id: "o", title: "Срочный", rate_percent: "9.5", term_days: 90, end_on: "2027-02-28", income: "23.42" },
  payee: { id: "x", name: "Индивидуальный предприниматель Гость 3", unp: "995000030", iban: "", verified: true } as unknown as Document["payee"],
});
const CARD = doc({
  type: "own_transfer",
  amount: "300.00",
  total_debit: "300.00",
  details: { kind: "personal_income" },
  payee: { id: "x", name: "Гость 3 (личная карта)", unp: "", iban: "BY97XUCB30140000000100010022", verified: true } as unknown as Document["payee"],
});
const LOAN = doc({
  type: "loan_repayment",
  amount: "2000.00",
  total_debit: "2000.00",
  details: { loan_id: "l1", mode: "reduce_payment", contract: "КР-118/25", payment_before: "587.56", payment_after: "312.40", saved: "182.93", balance_after: "2430.48" },
});

const text = (d: Document, kinds: (string | undefined)[]) =>
  detailRows(d)
    .filter(([, , kind]) => kinds.includes(kind))
    .map(([label, value]) => `${label}: ${value}`.replace(/[  ]/g, " "));

describe("условия, которые подписывают, — на короткой карточке", () => {
  it("конвертация: сколько поступит, курс банка и куда", () => {
    expect(text(FX, ["key"])).toEqual(["Поступит: 592,00 BYN", "Курс банка: 2,9600 BYN за один USD", "Куда: Ваш счёт BY97 •• 0001"]);
  });

  it("покупка валюты: курс — за единицу валюты, а не за рубль", () => {
    const buy = { ...FX, currency: "BYN", details: { ...FX.details, sell_currency: "BYN", sell_amount: "301.00", buy_currency: "USD", buy_amount: "100.00", rate: "3.0100" } } as Document;
    expect(text(buy, ["key"]).slice(0, 2)).toEqual(["Поступит: 100,00 USD", "Курс банка: 3,0100 BYN за один USD"]);
  });

  it("депозит: ставка, срок и доход", () => {
    expect(text(DEPOSIT, ["main", "key"])).toEqual(["Депозит: Срочный", "Ставка: 9,5 % годовых", "Срок: до 28.02.2027, 90 дн.", "Доход за срок: 23,42 BYN"]);
  });

  it("погашение кредита: что изменится и новый платёж", () => {
    expect(text(LOAN, ["key"])).toEqual(["Что изменится: Уменьшится платёж, срок прежний", "Ежемесячный платёж: 312,40 BYN вместо 587,56 BYN", "Экономия на процентах: 182,93 BYN"]);
  });

  it("перевод себе: куда — словами «ваша», а не именем чужого", () => {
    expect(text(CARD, ["key"])).toEqual(["Куда: Ваша личная карта, счёт BY97 •• 0022"]);
    expect(text({ ...CARD, details: { kind: "between_accounts" } } as Document, ["key"])).toEqual(["Куда: Ваш счёт BY97 •• 0022"]);
  });

  it("старый черновик без новых полей — без пустых строк", () => {
    expect(text({ ...FX, details: {}, payee: null } as Document, ["main", "key", undefined])).toEqual([]);
    expect(text({ ...DEPOSIT, details: { title: "Срочный", rate_percent: "9.5", term_days: 90 } } as Document, ["main", "key"])).toEqual(["Депозит: Срочный", "Ставка: 9,5 % годовых"]);
  });

  it("строка списка называет дело, а не имя самого человека; условия в неё не попадают", () => {
    expect(orderName(FX)).toBe("Заявка на конвертацию");
    expect(orderName({ ...FX, payee: null } as Document)).toBe("Заявка на конвертацию");
    expect(orderName(DEPOSIT)).toBe("Депозит: Срочный");
  });

  it("заявка на карту и пакет: цена на короткой карточке (круг 2, п. 84)", () => {
    expect(text(doc({ type: "request", details: { kind: "card_order", title: "Бизнес-карта «Поездки»", monthly_fee: "12.00" } }), ["main", "key"])).toEqual([
      "Карта: Бизнес-карта «Поездки»",
      "Обслуживание: 12,00 BYN в месяц",
    ]);
    expect(text(doc({ type: "request", details: { kind: "tariff_change", title: "Лёгкий", monthly_fee: "15.00" } }), ["main", "key"])).toEqual(["Пакет услуг: Лёгкий", "Плата за пакет: 15,00 BYN в месяц"]);
  });
});

describe("карточка подписи", () => {
  async function card(d: Document) {
    const api = createApi("mock");
    sessionStorage.clear();
    sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
    api.bank.getDocument = async () => d;
    render(
      <SessionProvider api={api}>
        <MemoryRouter>
          <SignatureCard documentId={d.id} inChat />
        </MemoryRouter>
      </SessionProvider>,
    );
    return screen.findByRole("region", { name: new RegExp(`№\\s*${d.number}`) });
  }

  it.each([
    ["конвертация", FX, ["200,00", "592,00", "2,9600"]],
    ["депозит", DEPOSIT, ["9,5 %", "28.02.2027", "23,42"]],
    ["погашение кредита", LOAN, ["Уменьшится платёж", "312,40"]],
    ["перевод себе", CARD, ["Ваша личная карта"]],
  ] as const)("%s: условия видны, своё имя получателем не названо", async (_name, d, parts) => {
    const region = await card(d);
    const keys = [...region.querySelectorAll(".fields__row--main, .fields__row--key, .sign-card__sum")].map((el) => el.textContent?.replace(/[  ]/g, " ")).join(" | ");
    for (const part of parts) expect(keys).toContain(part);
    expect(keys).not.toContain("Гость 3");
    expect(within(region).queryByText(t("sign.fields.recipient"))).toBeNull();
  });

  it("у заявки без суммы «Комиссия банка 0,00» не пишется — она читалась как «бесплатно»", async () => {
    const region = await card(doc({ type: "request", title: "Заявка на карту", fee: "0.00", details: { kind: "card_order", title: "Бизнес-карта «Поездки»", monthly_fee: "12.00" } }));
    expect(within(region).queryByText(t("sign.fields.fee"))).toBeNull();
    expect(region.textContent?.replace(/[\u00a0\u202f]/g, " ")).toContain("12,00 BYN в месяц");
  });
});
