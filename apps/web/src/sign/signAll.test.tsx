import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import { AppRoutes } from "../App";
import { SessionProvider } from "../session/SessionProvider";

// Круг 3 проверяющих, А10: «Ждут подписи» — сколько останется, если подписать все. Число готовое, с сервера.

const LINE = "Если подписать все: на счёте останется 4 049,50 BYN";

async function open(numbers: string[], lines: { text: string; tone: "calm" | "warn" }[] | Error) {
  const api = createApi("mock");
  sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
  const docs = api.mock!.data.main.documents;
  const first = docs.find((d) => d.id === "doc_57")!;
  for (const d of docs) if (d.id !== "doc_57" && (d.status === "DRAFT" || d.status === "AWAITING_SIGNATURE")) d.status = "CANCELLED";
  for (const number of numbers) docs.push({ ...structuredClone(first), id: `doc_${number}`, number, fingerprint: `fp_${number}_v1` });
  const toSign = vi.fn(async () => {
    if (lines instanceof Error) throw lines;
    return { documents: numbers.length + 1, lines };
  });
  const real = api.agent;
  api.agent = new Proxy(real, { get: (target, prop) => (prop === "toSign" ? toSign : Reflect.get(target, prop)) });
  render(
    <SessionProvider api={api}>
      <MemoryRouter initialEntries={["/sign"]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
  await screen.findByRole("heading", { level: 1 });
  await waitFor(() => expect(document.querySelector(".sign-card")).toBeTruthy(), { timeout: 5000 });
  return toSign;
}

beforeEach(() => sessionStorage.clear());

describe("«Если подписать все»", () => {
  it("несколько документов — строка с сервера над списком", async () => {
    await open(["58", "59"], [{ text: LINE, tone: "calm" }]);
    const line = await screen.findByText(LINE);
    const list = document.querySelector(".rows4")!;
    expect(line.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("один документ — строки нет и запроса нет: его остаток на карточке", async () => {
    const toSign = await open([], [{ text: LINE, tone: "calm" }]);
    expect(toSign).not.toHaveBeenCalled();
    expect(screen.queryByText(LINE)).not.toBeInTheDocument();
  });

  it("не хватает — строка сообщением; сервер не ответил — просто нет строки", async () => {
    await open(["58"], [{ text: "Если подписать все: не хватит 250,00 BYN", tone: "warn" }]);
    expect((await screen.findByText(/не хватит/)).closest("p")).toHaveAttribute("role", "status");
  });

  it("сервер не ответил — списка это не касается", async () => {
    const toSign = await open(["58"], new Error("сеть"));
    await waitFor(() => expect(toSign).toHaveBeenCalled());
    expect(screen.queryByText(/Если подписать все/)).not.toBeInTheDocument();
    expect(document.querySelectorAll(".rows4 .row4")).toHaveLength(2);
  });
});
