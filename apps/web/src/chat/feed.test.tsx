import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AgentResponse, Option } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { rememberDocument } from "../sign/SignatureCard";
import { Clarification } from "./Answer";
import { stripTop } from "./ChatPanel";
import { PastPaper } from "./PastPaper";
import { isBrief } from "./TurnView";

const ask = (options: Option[], more: Partial<AgentResponse> = {}): AgentResponse => ({ kind: "clarification", trace_id: "tr", session_id: "s", summary: "Кому перевести?", options, ...more });
const payee = (n: number): Option => ({ id: `cp${n}`, label: `ИП Вымышленный ${n}`, hint: `УНП 99100000${n}`, payload: { counterparty_id: `c${n}` } });
const other: Option = { id: "other", label: "Напишу сам", payload: { action: "other" } };

describe("вопрос с вариантами", () => {
  it("видно, какую графу заполняет ответ, и варианты — кнопки", () => {
    const onChoose = vi.fn();
    const { container } = render(<Clarification answer={ask([payee(1), payee(2), other])} disabled={false} onChoose={onChoose} />);
    expect(container.querySelector(".clarification__ask")?.textContent).toContain("Получатель");
    fireEvent.click(screen.getByRole("button", { name: /ИП Вымышленный 2/ }));
    expect(onChoose).toHaveBeenCalledWith(payee(2));
    expect(screen.getByRole("button", { name: "Напишу сам" })).toBeEnabled();
  });

  it("шесть получателей: поиск по имени и УНП; «Напишу сам» остаётся и когда никто не нашёлся", () => {
    render(<Clarification answer={ask([1, 2, 3, 4, 5, 6].map(payee).concat(other))} disabled={false} onChoose={vi.fn()} />);
    expect(screen.getAllByRole("button")).toHaveLength(7);
    const field = screen.getByRole("searchbox");
    fireEvent.change(field, { target: { value: "991000004" } });
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual([expect.stringContaining("Вымышленный 4"), "Напишу сам"]);
    fireEvent.change(field, { target: { value: "никого такого" } });
    expect(screen.getByRole("status")).toBeVisible();
    expect(screen.getByRole("button", { name: "Напишу сам" })).toBeVisible();
  });

  it("«Напишу сам» — в самой графе и один раз; второго курсора на бланке нет, нажатие уходит как обычный вариант", () => {
    const onChoose = vi.fn();
    const { container } = render(<Clarification answer={ask([payee(1), other])} disabled={false} onChoose={onChoose} />);
    const write = within(container.querySelector<HTMLElement>(".clarification__ask")!).getByRole("button", { name: "Напишу сам" });
    expect(screen.getAllByRole("button", { name: "Напишу сам" })).toHaveLength(1);
    expect(container.querySelector(".p7-caret")).toBeNull();
    fireEvent.click(write);
    expect(onChoose).toHaveBeenCalledWith(other);
  });

  it("сказанное человеком стоит в своих графах", () => {
    const { container } = render(
      <Clarification
        answer={ask([payee(1)], { facts: [{ id: "f1", label: "Сумма", value: "800,00", raw: "800.00", unit: "BYN", kind: "money", source: "user" }, { id: "f2", label: "Остаток", value: "3 870,40", raw: "3870.40", unit: "BYN", kind: "money", source: "bank" }] })}
        disabled={false}
        onChoose={vi.fn()}
      />,
    );
    const said = container.querySelector<HTMLElement>(".clarification__said");
    expect(said?.textContent).toContain("800,00");
    expect(said?.textContent).not.toContain("3 870,40");
  });
});

describe("прошлый лист строкой", () => {
  const doc = { id: "d57", number: "57", type: "payment_order", status: "SIGNED", amount: "1251.20", currency: "BYN", payee: { name: "ООО «Белмебельторг»" } } as unknown as Document;
  const pending = { type: "sign_document", document_id: "d57", document_number: "57", fingerprint: "ab" } as unknown as NonNullable<AgentResponse["pending_action"]>;
  beforeEach(() => rememberDocument(doc));

  it("в последней реплике — карточка целиком; в прошлой — строка с номером, суммой и статусом, карточка раскрывается", () => {
    const card = <p>карточка подписи</p>;
    const { rerender } = render(<PastPaper past={false} pending={pending}>{card}</PastPaper>);
    expect(screen.getByText("карточка подписи")).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
    rerender(<PastPaper past pending={pending}>{card}</PastPaper>);
    const row = screen.getByRole("button", { expanded: false });
    expect(row.textContent?.replace(/\s/g, " ")).toMatch(/Белмебельторг.*№ 57 · подписан.*1 251,20/);
    expect(screen.getByText("карточка подписи")).not.toBeVisible();
    fireEvent.click(row);
    expect(screen.getByText("карточка подписи")).toBeVisible();
  });

  it("пока человек вводит код, лист не сворачивается", () => {
    const card = <input autoComplete="one-time-code" aria-label="Код" />;
    const { rerender, container } = render(<PastPaper past={false} pending={pending}>{card}</PastPaper>);
    rerender(<PastPaper past pending={pending}>{card}</PastPaper>);
    expect(within(container).getByLabelText("Код")).toBeVisible();
  });
});

describe("рука Писаря", () => {
  it("курсив — только короткая фраза без чисел", () => {
    expect(isBrief("Кому перевести?")).toBe(true);
    expect(isBrief("Нашёл 10 платежей")).toBe(false);
    expect(isBrief("Сначала проверю остаток, потом получателя и повтор, и только после этого отвечу вам")).toBe(false);
  });
});

describe("лента и полоса действия", () => {
  const box = (el: Element, top: number, bottom: number) => vi.spyOn(el, "getBoundingClientRect").mockReturnValue({ top, bottom, left: 0, right: 0, width: 0, height: bottom - top, x: 0, y: top, toJSON: () => "" } as DOMRect);
  const scene = (sheetTop: number, stripBottom: number) => {
    const feed = document.createElement("div");
    feed.innerHTML = '<article class="turn"><section class="sign-card"><button class="p7-strip"></button></section></article>';
    Object.defineProperty(feed, "clientHeight", { value: 672 });
    box(feed, 56, 728);
    box(feed.querySelector(".sign-card")!, sheetTop, stripBottom);
    box(feed.querySelector(".p7-strip")!, stripBottom - 60, stripBottom);
    return stripTop(feed, feed.querySelector<HTMLElement>(".turn")!);
  };
  it("полоса под краем — докручивается до неё; видна — лента не трогается; лист выше экрана — не дальше его верха", () => {
    expect(scene(180, 800)).toBe(80);
    expect(scene(180, 700)).toBeLessThanOrEqual(0);
    expect(scene(180, 1400)).toBe(116);
  });

  // Шаг с кодом: под кнопкой «Подписать» стоят «Прислать код ещё раз» и «Назад». Лента держала на виду только кнопку,
  // карточка подписи — всю форму; кто из двоих прокрутил последним, зависело от скорости машины, и на низком телефоне
  // (390×664) нижние ссылки формы уходили под край (полный прогон 01.12). Теперь цель у обоих одна — вся форма кода.
  const codeScene = (sheetTop: number, stripBottom: number, formBottom: number) => {
    const feed = document.createElement("div");
    feed.innerHTML =
      '<article class="turn"><section class="sign-card"><form class="code-entry"><button class="p7-strip"></button><button class="button"></button></form></section></article>';
    Object.defineProperty(feed, "clientHeight", { value: 672 });
    box(feed, 56, 728);
    box(feed.querySelector(".sign-card")!, sheetTop, formBottom);
    box(feed.querySelector(".code-entry")!, stripBottom - 200, formBottom);
    box(feed.querySelector(".p7-strip")!, stripBottom - 60, stripBottom);
    return stripTop(feed, feed.querySelector<HTMLElement>(".turn")!);
  };
  it("шаг с кодом — на виду вся форма кода, до последней ссылки под кнопкой", () => {
    expect(codeScene(180, 700, 780)).toBe(60); // кнопка видна, ссылки под ней — нет: докручиваем до низа формы
    expect(codeScene(180, 600, 660)).toBeLessThanOrEqual(0); // форма видна целиком — лента не трогается
    expect(codeScene(180, 1320, 1400)).toBe(680); // лист выше экрана: код важнее верха листа
  });
});
