import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { createApi, type Api } from "../api";
import type { ChatTurn } from "../chat/useChat";
import type { StepRecord } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { ShellContext, type ShellValue } from "../shell/ShellContext";
import { t } from "../texts";
import { replacedBy } from "./replacedBy";
import { SignatureCard } from "./SignatureCard";
import { docValues } from "./words";

// Круг 2, п. 15: после поправки («нет, 120») прежние карточки разговора стояли «Черновик» с живой «Подписать платёж».

const step = (brief: string, operation = "cancel_document", status: StepRecord["status"] = "ok"): StepRecord => ({
  id: `s_${brief}`,
  operation,
  brief,
  status,
  event_id: "ev",
  started_at: "2026-11-25T10:00:00+03:00",
});

function turn(key: string, number: string | null, steps: StepRecord[] = []): ChatTurn {
  return {
    key,
    text: "реплика",
    askedAt: "2026-11-25T10:00:00+03:00",
    plan: [],
    steps,
    phase: "done",
    recoverTries: 0,
    answer: {
      kind: "confirmation_required",
      trace_id: `tr_${key}`,
      session_id: "ses",
      summary: "Подготовил платёж.",
      steps,
      pending_action: number ? { document_id: `doc_${number}`, document_number: number, fingerprint: "fp", card_url: `/documents/doc_${number}`, confirmation: "code" } : null,
    },
  };
}

const shell = (turns: ChatTurn[], refreshKey: number): ShellValue => ({
  turns,
  busy: false,
  send: () => undefined,
  ask: () => undefined,
  draft: () => undefined,
  openChat: () => undefined,
  pendingDraft: null,
  takeDraft: () => null,
  overview: { status: "loading" },
  reloadOverview: () => undefined,
  bankChanged: () => undefined,
  refreshKey,
});

async function loggedIn(): Promise<Api> {
  const api = createApi("mock");
  api.mock!.streamDelayMs = 0;
  sessionStorage.clear();
  sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
  return api;
}

const page = (api: Api, value: ShellValue, card: React.ReactNode) => (
  <SessionProvider api={api}>
    <MemoryRouter>
      <ShellContext.Provider value={value}>{card}</ShellContext.Provider>
    </MemoryRouter>
  </SessionProvider>
);

const PAYMENT = docValues({ type: "payment_order" });
const TOKEN = "mock-access-main";

describe("чем заменён документ", () => {
  const doc = { id: "doc_57", number: "57" };

  it("шаг отмены называет этот документ, а ответ несёт новый", () => {
    const turns = [turn("1", "57"), turn("2", "58", [step("Отменил черновик № 57. Деньги не списаны."), step("Подготовил платёж", "create_payment_draft")])];
    expect(replacedBy(turns, doc)).toBe("58");
  });

  it("отменили просто так — замены нет", () => {
    expect(replacedBy([turn("1", "57"), turn("2", null, [step("Отменил черновик № 57. Деньги не списаны.")])], doc)).toBeNull();
    expect(replacedBy([turn("1", "57"), turn("2", "58", [step("Подготовил платёж", "create_payment_draft")])], doc)).toBeNull();
  });

  it("чужой номер, похожий номер и несостоявшаяся отмена — не про этот документ", () => {
    expect(replacedBy([turn("1", "57"), turn("2", "58", [step("Отменил черновик № 571. Деньги не списаны.")])], doc)).toBeNull();
    expect(replacedBy([turn("1", "57"), turn("2", "58", [step("Отменил черновик № 57. Деньги не списаны.", "cancel_document", "error")])], doc)).toBeNull();
  });

  it("цепочка поправок: у каждого — свой преемник", () => {
    const turns = [turn("1", "57"), turn("2", "58", [step("Отменил черновик № 57.")]), turn("3", "59", [step("Отменил черновик № 58.")])];
    expect(replacedBy(turns, doc)).toBe("58");
    expect(replacedBy(turns, { id: "doc_58", number: "58" })).toBe("59");
    expect(replacedBy(turns, { id: "doc_59", number: "59" })).toBeNull();
  });
});

describe("карточка после нового ответа", () => {
  it("заменённый документ сворачивается в строку «Заменён платежом № 58»: кнопки подписи нет", async () => {
    const api = await loggedIn();
    const card = <SignatureCard documentId="doc_57" inChat />;
    const { rerender } = render(page(api, shell([turn("1", "57")], 0), card));
    expect(await screen.findByRole("button", { name: t("actions.sign_payment") })).toBeInTheDocument();

    await api.bank.cancelDocument(TOKEN, "doc_57", "k1");
    const turns = [turn("1", "57"), turn("2", "58", [step("Отменил черновик № 57. Деньги не списаны.")])];
    rerender(page(api, shell(turns, 1), card));

    const row = await screen.findByText(t("sign.outcome.replaced_by", { ...PAYMENT, doc_number: "58" }));
    expect(row.textContent).toBe("Заменён платежом № 58");
    expect(screen.queryByRole("button", { name: t("actions.sign_payment") })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("sign.card.prepare_again") })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /№ 57/ })).toHaveAttribute("href", "/documents/doc_57");
  });

  it("отменили словами, замены нет — «Отменено, деньги не списаны», можно подготовить заново", async () => {
    const api = await loggedIn();
    const user = userEvent.setup();
    const ask = vi.fn();
    const card = <SignatureCard documentId="doc_57" inChat onAsk={ask} />;
    const { rerender } = render(page(api, shell([turn("1", "57")], 0), card));
    await screen.findByRole("button", { name: t("actions.sign_payment") });
    await api.bank.cancelDocument(TOKEN, "doc_57", "k2");
    rerender(page(api, shell([turn("1", "57"), turn("2", null, [step("Отменил черновик № 57.")])], 1), card));

    const region = await screen.findByText(t("sign.outcome.CANCELLED"));
    expect(region).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("actions.sign_payment") })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("sign.card.prepare_again") }));
    expect(ask).toHaveBeenCalledWith(t("sign.card.prepare_again_message", { ...PAYMENT, doc_number: "57" }));
  });

  it("документ цел — карточка прежняя, запрос к банку один и только о неподписанном", async () => {
    const api = await loggedIn();
    const spy = vi.spyOn(api.bank, "getDocument");
    const card = <SignatureCard documentId="doc_57" inChat />;
    const { rerender } = render(page(api, shell([], 0), card));
    const sign = await screen.findByRole("button", { name: t("actions.sign_payment") });
    expect(spy).toHaveBeenCalledTimes(1);
    rerender(page(api, shell([], 1), card));
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(2));
    expect(sign).toBeInTheDocument();

    await api.bank.cancelDocument(TOKEN, "doc_57", "k3");
    rerender(page(api, shell([], 2), card));
    await screen.findByText(t("sign.outcome.CANCELLED"));
    const calls = spy.mock.calls.length;
    rerender(page(api, shell([], 3), card));
    await new Promise((r) => setTimeout(r, 30));
    expect(spy).toHaveBeenCalledTimes(calls); // отменённый больше не спрашиваем
  });

  it("банк не ответил на обновление — карточка остаётся как была", async () => {
    const api = await loggedIn();
    const card = <SignatureCard documentId="doc_57" inChat />;
    const { rerender } = render(page(api, shell([], 0), card));
    const sign = await screen.findByRole("button", { name: t("actions.sign_payment") });
    const spy = vi.spyOn(api.bank, "getDocument").mockRejectedValue(new Error("нет связи"));
    rerender(page(api, shell([], 1), card));
    await waitFor(() => expect(spy).toHaveBeenCalled());
    expect(sign).toBeInTheDocument();
    expect(screen.queryByText(t("sign.outcome.CANCELLED"))).not.toBeInTheDocument();
  });

  it("ждали код, а документ заменили — поле кода закрывается", async () => {
    const api = await loggedIn();
    const user = userEvent.setup();
    const card = <SignatureCard documentId="doc_57" inChat />;
    const { rerender } = render(page(api, shell([turn("1", "57")], 0), card));
    const sign = await screen.findByRole("button", { name: t("actions.sign_payment") });
    await waitFor(() => expect(sign).toBeEnabled());
    await user.click(sign);
    await screen.findByLabelText(t("sign.code_step.label"));
    await api.bank.cancelDocument(TOKEN, "doc_57", "k4");
    rerender(page(api, shell([turn("1", "57"), turn("2", "58", [step("Отменил черновик № 57.")])], 1), card));
    await screen.findByText(t("sign.outcome.replaced_by", { ...PAYMENT, doc_number: "58" }));
    expect(screen.queryByLabelText(t("sign.code_step.label"))).not.toBeInTheDocument();
  });

  it("отменили кнопкой этой карточки — итог целиком, а не строкой", async () => {
    const api = await loggedIn();
    const user = userEvent.setup();
    render(page(api, shell([turn("1", "57")], 0), <SignatureCard documentId="doc_57" inChat />));
    await screen.findByRole("button", { name: t("actions.sign_payment") });
    await user.click(screen.getByRole("button", { name: t("actions.cancel_doc", PAYMENT) }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: t("sign.result.cancel_confirm_yes", PAYMENT) }));
    const outcome = await screen.findByText(t("sign.outcome.CANCELLED"));
    expect(outcome.closest(".sign-card--done")).not.toBeNull();
  });
});

describe("подписал, а документа уже нет: плашка говорит настоящее состояние", () => {
  const cases = [
    ["CANCELLED", "already_cancelled", "Платёж уже отменён"],
    ["EXECUTED", "already_signed", "Платёж уже подписан"],
    ["REJECTED", "already_rejected", "Платёж уже отклонён банком"],
    ["EXPIRED", "already_expired", "Срок подписи истёк"],
  ] as const;

  it.each(cases)("%s", async (status, key, start) => {
    const api = await loggedIn();
    const user = userEvent.setup();
    render(page(api, shell([], 0), <SignatureCard documentId="doc_57" />));
    const sign = await screen.findByRole("button", { name: t("actions.sign_payment") });
    await waitFor(() => expect(sign).toBeEnabled());
    api.mock!.setStatus(api.mock!.data.main.documents.find((x) => x.id === "doc_57")!, status);
    await user.click(sign);
    const words = { ...PAYMENT };
    const note = await screen.findByText(t(`sign.errors.${key}`, words));
    expect(note.textContent?.startsWith(start)).toBe(true);
    expect(within(document.body).queryByText(/уже обработан банком/)).not.toBeInTheDocument();
  });
});
