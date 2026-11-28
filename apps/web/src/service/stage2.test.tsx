import { describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { createApi, type Api } from "../api";
import type { AgentResponse } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { SessionProvider } from "../session/SessionProvider";
import { changedFields } from "../sign/SignatureCard";
import { WhyDetails } from "../chat/Why";
import { t } from "../texts";
import { FaultConsole } from "./FaultConsole";
import { PanelProvider } from "./ServicePanel";

async function loggedIn(): Promise<Api> {
  const api = createApi("mock");
  sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
  return api;
}

function wrap(api: Api, node: React.ReactNode) {
  return render(
    <SessionProvider api={api}>
      <PanelProvider>
        <MemoryRouter>{node}</MemoryRouter>
      </PanelProvider>
    </SessionProvider>,
  );
}

describe("этап 2", () => {
  it("после подмены карточка называет изменившиеся поля", () => {
    const before = { id: "d", number: "1", fingerprint: "a", amount: "800.00", fee: "0.00", status: "DRAFT", created_at: "", payee: { id: "p", name: "ИП", iban: "BY1", bic: "", bank_name: "" } } as Document;
    const after = { ...before, fingerprint: "b", amount: "900.00" } as Document;
    expect(changedFields(before, after)).toEqual(["sign.fields.amount"]);
    expect(changedFields(before, { ...before })).toEqual([]);
    expect(changedFields(null, after)).toEqual([]);
  });

  it("пульт: включить сбой — он в списке, снять — список пуст", async () => {
    const api = await loggedIn();
    const user = userEvent.setup();
    wrap(api, <FaultConsole onChanged={() => undefined} />);
    expect(await screen.findByText(t("faults.empty"))).toBeInTheDocument();
    await user.click(screen.getByLabelText(new RegExp(t("faults.types.unavailable.label"))));
    await user.click(screen.getByRole("button", { name: t("faults.enable") }));
    expect(await screen.findByRole("button", { name: t("faults.disable") })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("faults.disable") }));
    expect(await screen.findByText(t("faults.empty"))).toBeInTheDocument();
  });

  it("пульт: отключить помощника — чат отвечает отказом assistant_disabled, включить — отвечает снова", async () => {
    const api = await loggedIn();
    const user = userEvent.setup();
    const token = JSON.parse(sessionStorage.getItem("hw.session.v1") ?? "{}").access_token as string;
    wrap(api, <FaultConsole onChanged={() => undefined} />);
    expect(await screen.findByText(t("faults.assistant.on"))).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("faults.assistant.disable") }));
    expect(await screen.findByText(t("faults.assistant.off"))).toBeInTheDocument();
    api.mock!.streamDelayMs = 0;
    const ask = async (): Promise<AgentResponse | undefined> => {
      let answer: AgentResponse | undefined;
      await api.agent.streamChat(token, { message: "Сколько у меня денег?" }, (e) => {
        if (e.type === "answer") answer = e.data;
      });
      return answer;
    };
    const off = await ask();
    expect(off?.kind).toBe("refusal");
    expect(off?.refusal?.code).toBe("assistant_disabled");
    await user.click(screen.getByRole("button", { name: t("faults.assistant.enable") }));
    expect(await screen.findByText(t("faults.assistant.on"))).toBeInTheDocument();
    expect((await ask())?.kind).toBe("answer");
  });

  it("«Не так» у допущения кладёт фразу в поле ввода, а не отправляет", async () => {
    const user = userEvent.setup();
    let prefilled = "";
    const answer: AgentResponse = { kind: "answer", trace_id: "t", session_id: "s", summary: "", assumptions: [{ kind: "period", text: "«в прошлом месяце» — октябрь" }] };
    render(<WhyDetails answer={answer} onNotSo={(x) => (prefilled = x)} />);
    await user.click(screen.getByRole("button", { name: t("why.not_so") }));
    expect(prefilled).toBe(t("why.not_so_prefill", { text: "«в прошлом месяце» — октябрь" }));
  });

  it("пульт закрыт у банка — кнопки пульта нет", async () => {
    const api = await loggedIn();
    api.service.faults = async () => null;
    const { HomeScreen } = await import("../screens/HomeScreen");
    wrap(api, <HomeScreen />);
    await screen.findAllByText("ИП Кравченко О. Н.");
    await waitFor(() => expect(screen.queryByRole("button", { name: t("faults.title") })).toBeNull());
  });
});
