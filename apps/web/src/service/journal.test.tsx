import { beforeEach, describe, expect, it } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi, type Api } from "../api";
import { plainLabels } from "../format/labels";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { plainBrief, TraceJournal } from "./TracePanels";

// Журнал запроса у клиента — человеческими словами (пробное жюри 01.12): служебное не пропало, оно под «Показать как есть».

const event = (n: number, over: object) => ({
  event_id: `e${n}`, seq: n, ts: `2026-12-01T10:00:0${n}+03:00`, trace_id: "t", session_id: "s", user: "u", actor: "bank", event: "bank_response", status: "ok", ...over,
});

const EVENTS = [
  event(1, { event: "user_message", actor: "user", result_brief: null }),
  event(2, { tool: "list_accounts", result_brief: "записей: 1; [id=acc_main_byn, kind=current, iban=[СЧЁТ_1]]" }),
  event(3, { tool: "create_document", result_brief: "ok" }),
  event(4, { tool: "search_counterparties", result_brief: "записей: 0" }),
  event(5, { event: "policy_check", actor: "policy", tool: "payee_registry", result_brief: "уровень green, записей: 0" }),
  event(6, { event: "document_status", actor: "bank", result_brief: "статус SIGNED" }),
  event(7, { event: "verification", actor: "system", status: "warning", result_brief: "шаблон длиннее предела: строк 5 при 3; в список под ответом — строк: 2" }),
  event(8, { event: "answer", actor: "agent", result_brief: "confirmation_required: Подготовил платёж: получатель [КОНТРАГЕНТ_1]." }),
  event(9, { tool: "get_document", status: "error", result_brief: "" }),
];

async function open() {
  const api: Api = createApi("mock");
  sessionStorage.setItem("hw.session.v1", JSON.stringify(await api.bank.demoLogin("main")));
  api.agent.turnWords = async () => ({ text: "заплати Ковалёву" });
  api.agent.getTrace = async () => EVENTS as never;
  const { container } = render(
    <SessionProvider api={api}>
      <MemoryRouter>
        <TraceJournal traceId="tr_1" />
      </MemoryRouter>
    </SessionProvider>,
  );
  await screen.findByText("заплати Ковалёву");
  return container;
}

const results = (box: HTMLElement) => [...box.querySelectorAll("tbody tr")].map((tr) => tr.querySelector(".journal__result")!.textContent);

beforeEach(() => sessionStorage.clear());

describe("журнал запроса: словами", () => {
  it("строк «Ответ банка» без содержания нет, остальное на месте", async () => {
    expect(results(await open())).toEqual([
      "заплати Ковалёву", "записей: 0", "Нет замечаний", "Подписан", t("journal.long_answer_list"), "Подготовил платёж: получатель.", "",
    ]);
  });

  it("сбой банка виден и без слов: строку с ошибкой не прячем", async () => {
    const box = await open();
    expect(box.querySelectorAll('tr[data-event-status="error"]')).toHaveLength(1);
  });

  it("длина ответа — не «Внимание» для человека", async () => {
    const box = await open();
    const row = screen.getByText(t("journal.long_answer_list")).closest("tr") as HTMLElement;
    expect(within(row).getByText(t("journal.statuses.ok"))).toBeInTheDocument();
    expect(box.querySelectorAll('tr[data-event-status="warning"]')).toHaveLength(0);
  });

  it("«Показать как есть» возвращает все записи дословно — и обратно", async () => {
    const box = await open();
    fireEvent.click(screen.getByRole("button", { name: t("v6.raw_show") }));
    await waitFor(() => expect(results(box)).toHaveLength(EVENTS.length));
    expect(box).toHaveTextContent("уровень green, записей: 0");
    expect(box).toHaveTextContent("статус SIGNED");
    expect(box).toHaveTextContent("шаблон длиннее предела: строк 5 при 3");
    expect(box.querySelectorAll('tr[data-event-status="warning"]')).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: t("v6.raw_hide") }));
    await waitFor(() => expect(box).not.toHaveTextContent("SIGNED"));
  });
});

describe("слова записи", () => {
  it.each([
    ["статус EXECUTED", "Исполнен"],
    ["статус НЕЧТО", "статус НЕЧТО"],
    ["уровень red, записей: 2", "Серьёзные замечания"],
    ["answer: Доступно 100,00 BYN.", "Доступно 100,00 BYN."],
    ["шаблон длиннее предела: строк 5 при 3", t("journal.long_answer")],
    ["текст модели длиннее предела: взят шаблон", t("journal.long_model")],
    ["числа сверены", "числа сверены"],
  ])("«%s» → «%s»", (brief, words) => expect(plainBrief(brief)).toBe(words));

  it.each([
    ["платёж: получатель [КОНТРАГЕНТ_1]", "платёж: получатель"],
    ["Получатель [КОНТРАГЕНТ_1] и получатель [КОНТРАГЕНТ_2]", "Получатель 1 и получатель 2"],
    ["для получателя [КОНТРАГЕНТ_1] со счёта [СЧЁТ_2]", "для получателя со счёта"],
    ["УНП [УНП_1]", "УНП"],
    ["карты [КАРТА_1]", "карты"],
    ["счётчик [СЧЁТ_1]", "счётчик счёт"],
  ])("«%s» → «%s»", (text, words) => expect(plainLabels(text)).toBe(words));
});
