import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { at } from "./text";
import type { Overview } from "./types";
import { DeskProvider, type Desk } from "./ui";
import { OverviewSection } from "./Watch";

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
