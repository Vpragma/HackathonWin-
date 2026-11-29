import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { requestJson } from "./api/http";
import { bankBAvailable, bankHeaders, bankName, bankUrl, chooseBank, currentBank } from "./bankChoice";
import { config } from "./config";

// Пункт 3.8: банков на стенде два. Выбор банка только направляет запросы — в адрес банка и заголовком помощнику.

function okFetch() {
  return vi.fn(async () => new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } }));
}

describe("выбор банка", () => {
  beforeEach(() => sessionStorage.clear());
  afterEach(() => {
    sessionStorage.clear();
    vi.unstubAllGlobals();
  });

  it("по умолчанию — первый банк: адреса и заголовки не меняются", () => {
    expect(currentBank()).toBe("a");
    expect(bankName()).toBe(config.bankName);
    expect(bankUrl("/bank/api/v1/accounts")).toBe("/bank/api/v1/accounts");
    expect(bankHeaders("/agent/api/v1/chat")).toEqual({});
  });

  it("второй банк: адрес банка другой, помощнику уходит заголовок, имя банка другое", () => {
    chooseBank("b");
    expect(currentBank()).toBe("b");
    expect(bankName()).toBe(config.bankBName);
    expect(document.title).toBe(config.bankBName);
    expect(bankUrl("/bank/api/v1/accounts?limit=5")).toBe("/bank-b/api/v1/accounts?limit=5");
    expect(bankUrl("/bank/api")).toBe("/bank-b/api");
    expect(bankHeaders("/agent/api/v1/chat")).toEqual({ "X-Bank": "b" });
    // чужие адреса не трогаем и заголовок банку не шлём
    expect(bankUrl("/bank/apiary")).toBe("/bank/apiary");
    expect(bankUrl("/agent/api/v1/chat")).toBe("/agent/api/v1/chat");
    expect(bankUrl("https://example.invalid/bank/api/v1")).toBe("https://example.invalid/bank/api/v1");
    expect(bankHeaders("/bank-b/api/v1/accounts")).toEqual({});
    chooseBank("a");
    expect(currentBank()).toBe("a");
    expect(document.title).toBe(config.bankName);
  });

  it("запросы интерфейса идут в выбранный банк, а помощник узнаёт банк из заголовка", async () => {
    const fetchMock = okFetch();
    vi.stubGlobal("fetch", fetchMock);
    chooseBank("b");
    await requestJson("/bank/api/v1", "/accounts", { token: "t" });
    await requestJson("/agent/api/v1", "/capabilities", { token: "t" });
    const [bankCall, agentCall] = fetchMock.mock.calls as unknown as [string, RequestInit][];
    expect(bankCall[0]).toBe("/bank-b/api/v1/accounts");
    expect((bankCall[1].headers as Record<string, string>)["X-Bank"]).toBeUndefined();
    expect(agentCall[0]).toBe("/agent/api/v1/capabilities");
    expect((agentCall[1].headers as Record<string, string>)["X-Bank"]).toBe("b");

    chooseBank("a");
    await requestJson("/bank/api/v1", "/accounts", { token: "t" });
    await requestJson("/agent/api/v1", "/capabilities", { token: "t" });
    const [, , bankA, agentA] = fetchMock.mock.calls as unknown as [string, RequestInit][];
    expect(bankA[0]).toBe("/bank/api/v1/accounts");
    expect((agentA[1].headers as Record<string, string>)["X-Bank"]).toBeUndefined();
  });

  it("второй банк предлагается, только если он отвечает", async () => {
    vi.stubGlobal("fetch", okFetch());
    expect(await bankBAvailable()).toBe(config.apiMode === "http");
    vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 502 })));
    expect(await bankBAvailable()).toBe(false);
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("нет связи"))));
    expect(await bankBAvailable()).toBe(false);
  });
});
