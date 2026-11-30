import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import type { Document } from "../contracts/bank";
import { t } from "../texts";
import { assistantName } from "../v4/face";
import { HomeSheet } from "./HomeSheet";

const doc = (created_via: Document["created_via"]): Document =>
  ({ id: "d1", number: "57", type: "payment_order", status: "AWAITING_SIGNATURE", amount: "1250.00", total_debit: "1251.20", currency: "BYN", created_at: "2026-11-25T10:00:00+03:00", created_via, payee: { name: "ООО «Белмебельторг»" } }) as unknown as Document;

const show = (created_via: Document["created_via"]) => {
  render(
    <MemoryRouter>
      <HomeSheet accounts={[]} waiting={[doc(created_via)]} due={null} today="2026-11-25" onAsk={() => undefined} onDraft={() => undefined} />
    </MemoryRouter>,
  );
  return document.querySelector(".p7-place__by")!;
};

/** Кто подготовил — из документа: чужую работу помощник себе не приписывает и его рукой она не подписана. */
describe("лист главной: кто подготовил", () => {
  it.each(["agent", undefined] as const)("%s — подписан рукой помощника", (via) => {
    expect(show(via as Document["created_via"]).querySelector(".p7-hand")).toHaveTextContent(assistantName());
  });

  it.each(["web", "mcp", "telegram"] as const)("%s — названо, кто, и не рукой помощника", (via) => {
    const by = show(via);
    expect(by).toHaveTextContent(t(`sign.card.prepared_by.${via}`));
    expect(by.querySelector(".p7-hand")).toBeNull();
    expect(screen.getByText(t("v7.prepared"))).toBeInTheDocument();
  });
});
