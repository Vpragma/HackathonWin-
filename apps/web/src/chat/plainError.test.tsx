import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { AgentResponse } from "../contracts/agent_response";
import { tAgent } from "../texts";
import { ErrorBlock } from "./Answer";

const answer = (code: string): AgentResponse =>
  ({
    kind: "error", trace_id: "tr", session_id: "s", summary: "", facts: [],
    error: {
      code, what: "Не нашёл контрагента по запросу «Петров».", why: "Искал в справочнике контрагентов: совпадений нет.", done: ["Ничего не изменено."],
      next: [{ id: "show_all", label: "Показать список" }], next_text: "Уточните название, УНП или номер.", field: null,
    },
  }) as unknown as AgentResponse;

describe("простая ошибка «не нашёл» (круг живых проверяющих, раздел В)", () => {
  it("одна-две строки и кнопки: без «Что я уже сделал» и без повтора", async () => {
    const choose = vi.fn();
    const { container } = render(<ErrorBlock answer={answer("NOT_FOUND")} disabled={false} onChoose={choose} />);
    expect(container.querySelectorAll("p")).toHaveLength(2);
    expect(container.querySelectorAll("h4")).toHaveLength(0);
    expect(screen.queryByText(tAgent("error_parts.done"))).not.toBeInTheDocument();
    expect(screen.queryByText("Ничего не изменено.")).not.toBeInTheDocument();
    expect(screen.getByText("Уточните название, УНП или номер.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Показать список" }));
    expect(choose).toHaveBeenCalledWith(expect.objectContaining({ id: "show_all" }));
  });

  it("настоящая ошибка банка — разбор по пунктам, как прежде", () => {
    render(<ErrorBlock answer={answer("INSUFFICIENT_FUNDS")} disabled={false} onChoose={vi.fn()} />);
    expect(screen.getByText(tAgent("error_parts.done"))).toBeInTheDocument();
    expect(screen.getByText("Ничего не изменено.")).toBeInTheDocument();
  });
});
