import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { cleanup, render, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import { AppRoutes } from "../App";
import type { Document } from "../contracts/bank";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { mainMoney } from "./money";

// Круг 3 проверяющих, А14: справка. На одной карточке «Деньги не списываются» и «Плата 5,00 BYN» — и пять рублей сняли.

const CERTIFICATE = { type: "request", title: "Заявка", payee: null, payer: null, amount: null, total_debit: null, fields: null, fee: "5.00", details: { kind: "certificate_balance", as_of: "2026-12-01", language: "ru", fee: "5.00", account_iban: "BY76XUCB30138000000000010003" } };
const FREE = { ...CERTIFICATE, fee: "0.00", details: { ...CERTIFICATE.details, kind: "certificate_turnover", fee: "0.00" } };

async function open(path: string, over: Partial<Document> | object) {
  const api = createApi("mock");
  sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
  const docs = api.mock!.data.main.documents;
  Object.assign(docs.find((d) => d.id === "doc_57")!, over);
  docs.push({ ...structuredClone(docs.find((d) => d.id === "doc_57")!), id: "doc_99", number: "99", fingerprint: "fp_99_v1" });
  render(
    <SessionProvider api={api}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
  // карточка прочитана из банка: в ней уже стоит вид справки
  await waitFor(() => expect(document.querySelector(".sign-card")?.textContent).toContain(t("sign.details.certificate")), { timeout: 4000 });
  return document.querySelector<HTMLElement>(".sign-card")!;
}

const plain = (x: string | null | undefined) => (x ?? "").replace(/\u00a0/g, " ");

beforeEach(() => sessionStorage.clear());
afterEach(cleanup);

describe("плата за справку", () => {
  it.each([
    [{ amount: "228.50", fee: "1.20", total_debit: "229.70" }, { amount: "229.70", fee: false }],
    [{ amount: null, fee: "5.00", total_debit: null }, { amount: "5.00", fee: true }],
    [{ amount: "0.00", fee: "3.50", total_debit: null }, { amount: "3.50", fee: true }],
    [{ amount: null, fee: "0.00", total_debit: null }, null],
    [{ amount: null, fee: null, total_debit: null }, null],
  ])("%o → %o", (doc, main) => {
    expect(mainMoney(doc as never)).toEqual(main);
  });

  it("«Подпись»: главным числом — плата, «Деньги не списываются» нет; в списке плата стоит суммой", async () => {
    const card = await open("/sign?doc=doc_57", CERTIFICATE);
    expect(card).toBeTruthy();
    expect(plain(card.textContent)).toContain("5,00");
    expect(card.textContent).not.toContain(t("sign.card.no_debit"));
    expect(plain(card.querySelector(".sign-card__total")?.textContent)).toContain("5,00");
    const row = document.querySelector<HTMLElement>(".rows4 .row4")!;
    expect(plain(within(row).getByText(/5,00/).textContent)).toContain("5,00");
  });

  it("платы нет — так и сказано, числа нет", async () => {
    const card = await open("/sign?doc=doc_57", FREE);
    expect(card.textContent).toContain(t("sign.card.no_debit"));
    expect(card.querySelector(".sign-card__total")).toBeNull();
  });
});
