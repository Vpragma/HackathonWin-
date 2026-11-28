import { afterEach, describe, expect, it, vi } from "vitest";
import { createHttpBankApi } from "./bank";

interface Call {
  url: string;
  method: string;
  auth: string | null;
}

function stubFetch(): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const headers = new Headers(init.headers);
    calls.push({ url, method: init.method ?? "GET", auth: headers.get("Authorization") });
    const body = url.includes("demo-login")
      ? { access_token: "A", sign_token: "S", phone_token: "P", client: { id: "c", name: "n", short_name: "n", unp: "991000016" }, expires_at: "" }
      : url.endsWith("/balance") || url.endsWith("/client") || /\/documents\/[^?]+$/.test(url)
        ? {}
        : { items: [], next_cursor: null };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  return calls;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("клиент банка", () => {
  it("ходит только на свой адрес с префиксом /bank/api/v1", async () => {
    const calls = stubFetch();
    const bank = createHttpBankApi();
    await bank.demoLogin("main");
    await bank.listAccounts("A");
    await bank.listTransactions("A", "acc 1", 5);
    await bank.getDocument("A", "doc_57");
    await bank.phoneMessages("P", "sms_1");
    expect(calls.map((c) => c.url)).toEqual([
      "/bank/api/v1/auth/demo-login",
      "/bank/api/v1/accounts",
      "/bank/api/v1/accounts/acc%201/transactions?limit=5",
      "/bank/api/v1/documents/doc_57",
      "/bank/api/v1/phone/messages?after=sms_1",
    ]);
  });

  it("phone_token уходит только в /phone/messages, вход — без пропуска", async () => {
    const calls = stubFetch();
    const bank = createHttpBankApi();
    const login = await bank.demoLogin("main");
    await bank.getClient(login.access_token);
    await bank.listAccounts(login.access_token);
    await bank.getBalance(login.access_token, "acc_1");
    await bank.listDocuments(login.access_token);
    await bank.phoneMessages(login.phone_token);
    expect(calls[0]).toMatchObject({ url: "/bank/api/v1/auth/demo-login", auth: null });
    for (const call of calls.slice(1)) {
      const isPhone = call.url.includes("/phone/messages");
      expect(call.auth).toBe(isPhone ? "Bearer P" : "Bearer A");
    }
    // sign_token банку из интерфейса не отправляется вовсе: подпись идёт через модуль подтверждения.
    expect(calls.some((c) => c.auth === "Bearer S")).toBe(false);
  });
});
