import { beforeEach, describe, expect, it } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { createApi, type Api } from "../api";
import { AppRoutes } from "../App";
import type { Document } from "../contracts/bank";
import { recent } from "../screens/useBankOverview";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";

// «Ждут подписи» (круг живых проверяющих, А3): после подписи — ясный итог, список не пустеет, счётчик равен числу строк.

async function at(path: string, prepare: (api: Api) => void = () => undefined): Promise<Api> {
  const api = createApi("mock");
  api.mock!.streamDelayMs = 0;
  prepare(api);
  sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
  render(
    <SessionProvider api={api}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
  return api;
}

/** Ещё документы, которые ждут подписи: копии первого под своими номерами. */
function more(api: Api, ...numbers: string[]): void {
  const docs = api.mock!.data.main.documents;
  const first = docs.find((d) => d.id === "doc_57")!;
  for (const number of numbers) docs.push({ ...structuredClone(first), id: `doc_${number}`, number, fingerprint: `fp_${number}_v1` });
}

const main = () => within(screen.getByRole("main"));
const card = () => document.querySelector<HTMLElement>(".sign-card");
const badge = () => document.querySelector(".page4__head .count-badge")?.textContent ?? "";

async function sign(api: Api): Promise<void> {
  const user = userEvent.setup();
  const button = await waitFor(() => {
    const el = within(card()!).getByRole("button", { name: t("actions.sign_payment") });
    expect(el).toBeEnabled();
    return el;
  });
  await user.click(button);
  const input = await screen.findByLabelText(t("sign.code_step.label"));
  await user.type(input, api.mock!.data.main.phone[api.mock!.data.main.phone.length - 1].code!);
  await user.click(within(card()!).getByRole("button", { name: t("actions.sign_payment") }));
}

beforeEach(() => sessionStorage.clear());

describe("страница «Ждут подписи»", () => {
  it("подписали документ из списка — итог остаётся на экране, счётчик равен строкам, есть кнопка к следующему", async () => {
    const api = await at("/sign?doc=doc_57", (x) => more(x, "58", "59"));
    await screen.findByRole("list", { name: t("v4.tabs.sign_long") });
    expect(badge()).toBe("3");
    await sign(api);
    await waitFor(() => expect(card()).toHaveClass("sign-card--done"), { timeout: 4000 });
    expect(card()).toHaveTextContent(/Подписано/);
    await waitFor(() => expect(badge()).toBe("2"), { timeout: 4000 });
    const list = screen.getByRole("list", { name: t("v4.tabs.sign_long") });
    expect(within(list).getAllByRole("button")).toHaveLength(2);
    await userEvent.click(main().getByRole("button", { name: /^Следующий: / }));
    await waitFor(() => expect(card()).not.toHaveClass("sign-card--done"));
  });

  it("подписали последний — не пустая страница, а итог и «больше ничего не ждёт»", async () => {
    const api = await at("/sign");
    await waitFor(() => expect(card()).not.toBeNull());
    expect(badge()).toBe("1");
    await sign(api);
    await waitFor(() => expect(main().getByText(t("v4.sign_done_all"))).toBeInTheDocument(), { timeout: 4000 });
    expect(card()).toHaveTextContent(/Подписано/);
    expect(badge()).toBe("");
    // окно «телефон» свернулось: итог под ним не спрятан
    await waitFor(() => expect(document.querySelector(".phone")?.getAttribute("data-open") ?? null).toBeNull());
  });

  it("ссылка на уже подписанный документ, а ждёт другой — карточка с итогом и строка второго, не пустота со счётчиком «1»", async () => {
    await at("/sign?doc=doc_old", (api) => {
      more(api, "old");
      api.mock!.data.main.documents.find((d) => d.id === "doc_old")!.status = "EXECUTED";
    });
    await waitFor(() => expect(card()).toHaveClass("sign-card--done"), { timeout: 4000 });
    expect(badge()).toBe("1");
    expect(within(screen.getByRole("list", { name: t("v4.tabs.sign_long") })).getAllByRole("button")).toHaveLength(1);
  });

  it("платёж на паузе антимошенника — отдельным списком, в счётчик не входит", async () => {
    await at("/sign", (api) => {
      more(api, "58", "60");
      const paused = api.mock!.data.main.documents.find((d) => d.id === "doc_60")!;
      paused.fraud_hold = { reason: "подозрение", pause_s: 60, until: null, can_sign: false } as never;
    });
    const list = await screen.findByRole("list", { name: t("v4.tabs.sign_long") });
    expect(badge()).toBe(String(within(list).getAllByRole("button").length));
    expect(badge()).toBe("2");
    expect(within(screen.getByRole("list", { name: t("v4.on_hold") })).getAllByRole("button")).toHaveLength(1);
  });

  it("старый черновик не пропадает: после него могло быть сколько угодно других документов", () => {
    const doc = (n: number, status: Document["status"]): Document => ({ id: `d${n}`, number: String(n), status, type: "payment_order", title: "", created_at: "", fingerprint: "" }) as Document;
    const all = [...Array.from({ length: 30 }, (_, i) => doc(100 - i, "EXECUTED")), doc(5, "AWAITING_SIGNATURE"), doc(4, "EXECUTED")];
    const shown = recent(all);
    expect(shown).toHaveLength(21);
    expect(shown[20].id).toBe("d5");
  });
});
