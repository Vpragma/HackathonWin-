import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { ApiError, createApi, type Api } from "../api";
import type { AgentResponse } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { TurnView } from "../chat/TurnView";
import type { ChatTurn } from "../chat/useChat";
import { t } from "../texts";
import { SignatureCard } from "./SignatureCard";
import { docValues } from "./words";

const PAYMENT = docValues({ type: "payment_order" });

async function loggedIn(): Promise<Api> {
  const api = createApi("mock");
  api.mock!.streamDelayMs = 0;
  sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
  return api;
}

function wrap(api: Api, node: React.ReactNode) {
  return render(
    <SessionProvider api={api}>
      <MemoryRouter>{node}</MemoryRouter>
    </SessionProvider>,
  );
}

function turnWith(summary: string, amountText: string): ChatTurn {
  const answer: AgentResponse = {
    kind: "confirmation_required",
    trace_id: "tr_x",
    session_id: "ses_x",
    // Текст модели говорит одно, а карточка обязана показать то, что вернул банк.
    summary,
    summary_parts: [{ text: summary }],
    facts: [{ id: "f1", label: "Сумма", value: amountText, raw: "99999.00", unit: "BYN", kind: "money", source: "user" }],
    pending_action: { document_id: "doc_57", document_number: "57", fingerprint: "fp_57_v1", card_url: "/documents/doc_57", confirmation: "code" },
  };
  return { key: "t1", text: "Оплати счёт", askedAt: "2026-11-25T10:00:00+03:00", plan: [], steps: [], answer, phase: "done", recoverTries: 0 };
}

const noop = () => undefined;

describe("карточка подписи", () => {
  it("поля берутся у банка по номеру документа, а не из ответа помощника", async () => {
    const api = await loggedIn();
    const props = { busy: false, showLegend: false, onChoose: noop, onAsk: noop, onPrefill: noop, onBankChanged: noop, onRetry: noop };
    const { rerender } = wrap(api, <TurnView turn={turnWith("Платёж ООО «Подставная фирма» на 99 999,00 BYN", "99 999,00")} {...props} />);

    const card = await screen.findByRole("region", { name: /Платёжное поручение № 57/ });
    const before = card.textContent;
    expect(within(card).getByText("ООО «Белмебельторг»")).toBeInTheDocument();
    expect(within(card).getAllByText("1 251,20 BYN").length).toBeGreaterThan(0);
    expect(card.textContent).not.toContain("Подставная");
    expect(card.textContent).not.toContain("99 999");

    rerender(
      <SessionProvider api={api}>
        <MemoryRouter>
          <TurnView turn={turnWith("Платёж ИП Другой на 1,00 BYN", "1,00")} {...props} />
        </MemoryRouter>
      </SessionProvider>,
    );
    const after = await screen.findByRole("region", { name: /Платёжное поручение № 57/ });
    expect(after.textContent).toBe(before);
  });

  it("отпечаток не совпал с pending_action — подпись заблокирована, пока человек не проверил поля", async () => {
    const api = await loggedIn();
    const user = userEvent.setup();
    wrap(api, <SignatureCard documentId="doc_57" documentNumber="57" expectedFingerprint="fp_57_old" />);
    expect(await screen.findByText(t("sign.card.fingerprint_mismatch"))).toBeInTheDocument();
    const sign = await screen.findByRole("button", { name: t("actions.sign_payment") });
    await waitFor(() => expect(sign).toBeDisabled());
    await user.click(screen.getByRole("button", { name: t("sign.card.fingerprint_seen") }));
    await waitFor(() => expect(screen.getByRole("button", { name: t("actions.sign_payment") })).toBeEnabled());
  });

  it("двойное нажатие «Подписать» — один запрос кода", async () => {
    const api = await loggedIn();
    const spy = vi.spyOn(api.agent, "confirmCode");
    wrap(api, <SignatureCard documentId="doc_57" expectedFingerprint="fp_57_v1" />);
    const sign = await screen.findByRole("button", { name: t("actions.sign_payment") });
    await waitFor(() => expect(sign).toBeEnabled());
    fireEvent.click(sign);
    fireEvent.click(sign);
    await screen.findByLabelText(t("sign.code_step.label"));
    expect(spy).toHaveBeenCalledTimes(1);
    // В модуль подтверждения уходит sign_token и отпечаток, показанный на карточке.
    expect(spy).toHaveBeenCalledWith("mock-sign-main", "doc_57", "fp_57_v1", expect.any(String));
  });

  it("код человек вводит сам: поле пустое, хотя в «телефоне» код уже есть; неверный код — понятное сообщение", async () => {
    const api = await loggedIn();
    const user = userEvent.setup();
    wrap(api, <SignatureCard documentId="doc_57" expectedFingerprint="fp_57_v1" />);
    const sign = await screen.findByRole("button", { name: t("actions.sign_payment") });
    await waitFor(() => expect(sign).toBeEnabled());
    await user.click(sign);
    const input = await screen.findByLabelText(t("sign.code_step.label"));
    expect(api.mock!.data.main.phone).toHaveLength(1);
    expect(input).toHaveValue("");

    await user.type(input, "000000");
    await user.click(screen.getByRole("button", { name: t("actions.sign_payment") }));
    expect(await screen.findByText(t("sign.errors.wrong_code", { ...PAYMENT, attempts: "2" }))).toBeInTheDocument();
  });

  it("попытки закончились — одна главная кнопка «Получить новый код», поля больше нет; новый код возвращает ввод", async () => {
    const api = await loggedIn();
    const user = userEvent.setup();
    const asked = vi.spyOn(api.agent, "confirmCode");
    wrap(api, <SignatureCard documentId="doc_57" expectedFingerprint="fp_57_v1" />);
    const sign = await screen.findByRole("button", { name: t("actions.sign_payment") });
    await waitFor(() => expect(sign).toBeEnabled());
    await user.click(sign);
    for (let i = 0; i < 3; i += 1) {
      const input = await screen.findByLabelText(t("sign.code_step.label"));
      await user.clear(input);
      await user.type(input, "000000");
      await user.click(screen.getByRole("button", { name: t("actions.sign_payment") }));
      await waitFor(() => expect(screen.queryByText(t("sign.card.signing"))).not.toBeInTheDocument());
    }
    expect(await screen.findByText(t("sign.card.attempts_exceeded", PAYMENT))).toBeInTheDocument();
    expect(screen.queryByLabelText(t("sign.code_step.label"))).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("sign.code_step.resend") })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("sign.card.new_code") }));
    expect(await screen.findByLabelText(t("sign.code_step.label"))).toHaveValue("");
    expect(screen.queryByText(t("sign.card.attempts_exceeded", PAYMENT))).not.toBeInTheDocument();
    expect(asked).toHaveBeenCalledTimes(2);
  });

  it("верный код → подпись → путь документа до «исполнен» по опросу статуса", async () => {
    const api = await loggedIn();
    const user = userEvent.setup();
    const status = vi.spyOn(api.agent, "confirmStatus");
    wrap(api, <SignatureCard documentId="doc_57" expectedFingerprint="fp_57_v1" pollMs={5} />);
    const sign = await screen.findByRole("button", { name: t("actions.sign_payment") });
    await waitFor(() => expect(sign).toBeEnabled());
    await user.click(sign);
    const input = await screen.findByLabelText(t("sign.code_step.label"));
    await user.type(input, api.mock!.data.main.phone[0].code!);
    await user.click(screen.getByRole("button", { name: t("actions.sign_payment") }));
    expect(await screen.findByText(t("sign.path_title"))).toBeInTheDocument();
    // Банк «обрабатывает» мгновенно: сдвигаем момент подписи в прошлое — дальше путь идёт по опросу.
    api.mock!.signedAt.set("doc_57", Date.now() - 10_000);
    await waitFor(() => expect(screen.getByRole("status").textContent).toMatch(/исполнил/));
    expect(status).toHaveBeenCalledWith("mock-sign-main", "doc_57");
  });

  it("банк не отдал документ — поля из ответа помощника не подставляются, подписать нельзя", async () => {
    const api = await loggedIn();
    api.bank.getDocument = async () => {
      throw new Error("bank down");
    };
    wrap(api, <SignatureCard documentId="doc_57" documentNumber="57" expectedFingerprint="fp_57_v1" />);
    expect(await screen.findByText(t("sign.card.load_failed", { doc_number: "57" }))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("actions.sign_payment") })).toBeNull();
  });

  it("банк замолчал после того, как документ уже был получен, — последнее состояние с пометкой и «Повторить», подписать нельзя", async () => {
    // переписка человека 16:00, замечание 6: заявка исполнена, банк остановили — карточка не говорит о подписи
    const api = await loggedIn();
    sessionStorage.removeItem("hw.signcard.known.v1");
    const first = wrap(api, <SignatureCard documentId="doc_57" documentNumber="57" expectedFingerprint="fp_57_v1" />);
    expect(await screen.findByRole("button", { name: t("actions.sign_payment") })).toBeInTheDocument();
    first.unmount();
    api.bank.getDocument = async () => {
      throw new Error("bank down");
    };
    wrap(api, <SignatureCard documentId="doc_57" documentNumber="57" expectedFingerprint="fp_57_v1" />);
    expect(await screen.findByText(/Банк сейчас не отвечает/)).toBeInTheDocument();
    expect(screen.queryByText(/подписать нельзя/)).toBeNull();
    expect(screen.queryByRole("button", { name: t("actions.sign_payment") })).toBeNull();
    expect(screen.getByRole("button", { name: t("actions.retry") })).toBeInTheDocument();
  });

  it("документ создан не в чате (у помощника нет проверок) — честная строка, подписать можно", async () => {
    const api = await loggedIn();
    api.agent.getDocumentChecks = async () => {
      throw new ApiError(404, { code: "NOT_FOUND", message: "" });
    };
    // Документ создан человеком в интернет-банке, не помощником.
    api.mock!.data.main.documents.find((d) => d.id === "doc_57")!.created_via = "web";
    wrap(api, <SignatureCard documentId="doc_57" />);
    expect(await screen.findByText(t("sign.card.checks_none"))).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: t("actions.sign_payment") })).toBeEnabled());
  });

  it("документ по файлу счёта: «из счёта» у суммы и назначения, неуверенное поле выделено (docs/14)", async () => {
    const api = await loggedIn();
    api.agent.getDocumentChecks = async () => ({
      document_id: "doc_57",
      fingerprint: "fp_57_v1",
      checks: [],
      facts: [],
      stale: false,
      file_fields: ["amount", "purpose"],
      uncertain_fields: ["amount"],
      attachment_id: null,
    });
    wrap(api, <SignatureCard documentId="doc_57" />);
    expect(await screen.findByText(t("sign.file.from_file"))).toBeInTheDocument();
    expect(screen.getByText(t("sign.file.unsure"))).toBeInTheDocument();
    const unsure = document.querySelectorAll('.fields__row[data-unsure="true"]');
    expect(unsure.length).toBe(1);
  });
});
