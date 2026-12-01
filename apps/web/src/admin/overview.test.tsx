import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { at } from "./text";
import type { Overview } from "./types";
import { DeskProvider, type Desk } from "./ui";
import { JournalSection, OverviewSection } from "./Watch";

// «Обзор» пульта: «Денег ушло без подписи» — крупно и первым (пробное жюри 01.12, шаг 6 показа).

const period = { turns: 1, conversations: 1, clients: 1, prepared: 1, signed: 1, refusals: 0, fraud_stops: 0, blocked_by_bank: 0, understood_pct: 100, p50_ms: 100, p90_ms: 200, usd: "0", kinds: {} };
const data = (signatures: Overview["signatures"]): Overview => ({ now: "2026-12-01T10:00:00+03:00", today: period, week: period, hours: [], days: [], top_operations: [], signatures }) as unknown as Overview;

async function stat(signatures: Overview["signatures"], label: string) {
  const desk = { api: { overview: async () => data(signatures) }, header: { now: "2026-12-01T10:00:00+03:00", waiting: 0, bad_ratings: 0, me: { rights: [], sections: [] } }, open: vi.fn(), reload: vi.fn() };
  const { container } = render(
    <DeskProvider value={desk as unknown as Desk}>
      <OverviewSection />
    </DeskProvider>,
  );
  await screen.findByText(label);
  return { container, box: screen.getByText(label).closest(".adm-stat") as HTMLElement };
}

describe("обзор: денег ушло без подписи", () => {
  it("ноль — крупным числом, первым на экране, и сказано, откуда он", async () => {
    const { container, box } = await stat({ executed: 548, unsigned_out: 0, silent: 0 }, at("overview.unsigned"));
    expect(container.querySelector(".adm-stat")).toBe(box);
    expect(box.querySelector(".adm-stat__value")).toHaveTextContent(/^0$/);
    expect(box).toHaveTextContent(at("overview.unsigned_note"));
    expect(box).not.toHaveAttribute("data-tone");
  });

  it("рядом — сколько исполнено по подписи человека", async () => {
    const { box } = await stat({ executed: 548, unsigned_out: 0, silent: 0 }, at("overview.by_hand"));
    expect(box.querySelector(".adm-stat__value")).toHaveTextContent(/^548$/);
  });

  it("ушло без подписи — красным, и в «по подписи человека» эти документы не входят", async () => {
    const { container, box } = await stat({ executed: 548, unsigned_out: 2, silent: 0 }, at("overview.unsigned"));
    expect(box).toHaveAttribute("data-tone", "danger");
    expect(container.querySelectorAll(".adm-stat__value")[1]).toHaveTextContent(/^546$/);
  });

  it("банк не ответил — не «0», а прочерк и объяснение", async () => {
    const { box } = await stat(null, at("overview.unsigned"));
    expect(box.querySelector(".adm-stat__value")).toHaveTextContent(/^—$/);
    expect(box).toHaveTextContent(at("overview.unsigned_unknown"));
  });

  it("промолчал один из двух — число есть, но сказано, что неполное", async () => {
    const { box } = await stat({ executed: 382, unsigned_out: 0, silent: 1 }, at("overview.unsigned"));
    expect(box).toHaveTextContent(at("overview.unsigned_part"));
    expect(box).toHaveAttribute("data-tone", "warn");
  });
});

describe("запись разговора: номера по порядку цепочки", () => {
  it("сообщение клиента записано в журнал позже справочника меток — на экране порядок номеров не нарушен", async () => {
    const step = (seq: number, event: string, at_ms: number) => ({
      event_id: `e${seq}`, at_ms, actor: "agent", event, tool: null, title: "", brief: `шаг ${seq}`, status: "ok", error_code: null, duration_ms: null, model: null, seq, hash: "9f00",
    });
    const turn = {
      trace_id: "tr_1", session_id: "s", at: "2026-12-01T10:00:00+03:00", channel: "web", turn: 1, question: "сколько денег", user: "u", client_id: "c", name: "Ольга",
      kind: "answer", answer: "100", operations: [], duration_ms: 1, document: false, signed: false, documents: [], seen_by_model: [], neighbours: [], calls_to_model: 0, calls_to_bank: 0, usd: "0", can_reveal: false,
      steps: [step(685, "user_message", 0), step(681, "answer", 286), step(690, "refusal", 400)],
    };
    const desk = { api: { turn: async () => turn }, header: { now: "2026-12-01T10:00:00+03:00", me: { rights: [], sections: ["journal"] } }, open: vi.fn(), reload: vi.fn() };
    const { container } = render(
      <DeskProvider value={desk as unknown as Desk}>
        <JournalSection query={new URLSearchParams("trace=tr_1")} />
      </DeskProvider>,
    );
    await screen.findByText("шаг 685");
    expect([...container.querySelectorAll(".adm-step__text")].map((el) => el.textContent)).toEqual(["шаг 681", "шаг 685", "шаг 690"]);
  });
});
