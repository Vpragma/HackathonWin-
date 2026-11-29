import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "../App";
import { createApi, type Api } from "../api";
import type { Capabilities, CapabilityOperation } from "../api/agent";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { bySection, countByRisk } from "./CapabilitiesScreen";

// BACKLOG 3.10: «Что умеет помощник» — экран строится из реестра операций помощника, а не из текста.

function op(no: number, risk: "READ" | "DRAFT", section: string, extra: Partial<CapabilityOperation> = {}): CapabilityOperation {
  return { name: `op_${no}`, catalog_no: no, title: `Операция ${no}`, section, risk, wave: 1, enabled: true, example: `Пример ${no}`, ...extra };
}

async function openScreen(api: Api) {
  const user = userEvent.setup();
  render(
    <SessionProvider api={api}>
      <MemoryRouter initialEntries={["/"]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
  await user.click(screen.getByRole("button", { name: t("login.demo_button") }));
  await user.click(await screen.findByRole("button", { name: t("v2.client_menu") }));
  await user.click(screen.getByRole("menuitem", { name: t("nav.capabilities") }));
  await screen.findByRole("heading", { level: 1, name: t("capabilities.title") });
  return user;
}

describe("что умеет помощник", () => {
  it("операции собираются по разделам каталога в порядке номеров", () => {
    const groups = bySection([op(9, "DRAFT", "Платежи"), op(2, "READ", "Счета и деньги"), op(1, "READ", "Счета и деньги"), op(40, "READ", "")]);
    expect(groups.map((g) => g.section)).toEqual(["Счета и деньги", "Платежи", t("capabilities.other_section")]);
    expect(groups[0].rows.map((r) => r.catalog_no)).toEqual([1, 2]);
  });

  it("счётчик «отправляют деньги сами» — всё, что не чтение и не черновик", () => {
    expect(countByRisk([op(1, "READ", "a"), op(2, "READ", "a"), op(9, "DRAFT", "b")])).toEqual({ total: 3, read: 2, draft: 1, execute: 0 });
    const odd = { ...op(99, "READ", "a"), risk: "EXECUTE" } as unknown as CapabilityOperation;
    expect(countByRisk([op(1, "READ", "a"), odd]).execute).toBe(1);
  });

  it("экран показывает то, что вернул помощник: счётчики, оба банка, операции; пример уходит в чат", async () => {
    const api = createApi("mock");
    const caps: Capabilities = {
      operations: [op(1, "READ", "Счета и деньги", { title: "Остатки по счетам", example: "Сколько у меня денег?" }), op(9, "DRAFT", "Платежи", { title: "Платёж контрагенту" }), op(24, "DRAFT", "Платежи", { enabled: false })],
      channels: ["web"],
      banks: [
        { id: "a", name: "Банк Вежа", active: true },
        { id: "b", name: "Учебный банк Б", active: false },
      ],
      models: [{ id: "stub-rules", active: true }],
    };
    api.agent.capabilities = async () => caps;
    const user = await openScreen(api);

    const counts = screen.getByRole("region", { name: t("capabilities.counts_label") });
    expect(within(counts).getByText(t("capabilities.count_total")).nextElementSibling).toHaveTextContent("3");
    expect(within(counts).getByText(t("capabilities.count_read")).nextElementSibling).toHaveTextContent("1");
    expect(within(counts).getByText(t("capabilities.count_draft")).nextElementSibling).toHaveTextContent("2");
    expect(within(counts).getByText(t("capabilities.count_execute")).nextElementSibling).toHaveTextContent("0");

    const works = screen.getByRole("region", { name: t("capabilities.works_with") });
    expect(within(works).getByText("Банк Вежа").closest("li")).toHaveAttribute("data-active", "true");
    expect(within(works).getByText("Учебный банк Б").closest("li")).not.toHaveAttribute("data-active");
    expect(within(works).getByText(t("capabilities.models.stub-rules"))).toBeInTheDocument();
    expect(within(works).getByText(t("capabilities.channels.web"))).toBeInTheDocument();

    const payments = screen.getByRole("region", { name: "Платежи" });
    expect(within(payments).getByText("Платёж контрагенту")).toBeInTheDocument();
    expect(within(payments).getAllByText(new RegExp(t("capabilities.kind_draft")))).toHaveLength(2);
    expect(within(payments).getByText(new RegExp(t("capabilities.disabled")))).toBeInTheDocument();

    // пример — кнопка: фраза уходит помощнику, открывается разговор
    await user.click(screen.getByRole("button", { name: "Сколько у меня денег?" }));
    const turn = await screen.findByRole("article");
    expect(turn).toHaveTextContent("Сколько у меня денег?");
  });

  it("на заглушке экран открывается и показывает первую волну операций", async () => {
    await openScreen(createApi("mock"));
    const counts = screen.getByRole("region", { name: t("capabilities.counts_label") });
    expect(within(counts).getByText(t("capabilities.count_execute")).nextElementSibling).toHaveTextContent("0");
    expect(screen.getByText("Остатки по счетам")).toBeInTheDocument();
  });
});
