// Заглушка экрана «Два банка»: два отдельных учебных банка и помощник-правила, те же, что у заглушки интерфейса.
import { createMockAgentApi } from "../api/mock/agent";
import { createMockBankApi, MockBankState } from "../api/mock/bank";
import { REPORT } from "../api/mock/twoBanks";
import type { BankId } from "../bankChoice";
import { ApiError } from "../api/errors";
import type { AgentResponse } from "../contracts/agent_response";
import type { TwoBanksClient } from "./client";

export function createMockTwoBanks(): TwoBanksClient {
  const states: Record<BankId, MockBankState> = { a: new MockBankState("a"), b: new MockBankState("b") };
  const banks = { a: createMockBankApi(states.a), b: createMockBankApi(states.b) };
  const agents = { a: createMockAgentApi(states.a), b: createMockAgentApi(states.b) };
  return {
    async mode() {
      return "home";
    },
    async enter(bank) {
      const got = await banks[bank].demoLogin("main");
      return { bank, token: got.access_token, client: got.client.short_name };
    },
    leave() {},
    capabilities: (side) => banks[side.bank].capabilities(side.token),
    async ask(side, text, onStep) {
      let answer: AgentResponse | null = null;
      await agents[side.bank].streamChat(side.token, { message: text }, (ev) => {
        if (ev.type === "step" && ev.data.step.title) onStep(ev.data.step.title);
        if (ev.type === "answer") answer = ev.data;
      });
      if (!answer) throw new ApiError(0, null, "no_answer");
      return answer;
    },
    document: (side, id) => banks[side.bank].getDocument(side.token, id),
    async cancel(side, id) {
      await banks[side.bank].cancelDocument(side.token, id, `two-${id}`);
    },
    async wire(side, traceId) {
      return states[side.bank].wires.get(traceId) ?? null;
    },
    async report() {
      return structuredClone(REPORT);
    },
  };
}
