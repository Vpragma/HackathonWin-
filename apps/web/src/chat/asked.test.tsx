import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import type { AgentResponse, Option } from "../contracts/agent_response";
import { Clarification } from "./Answer";
import { askedOf, nameAndUnp } from "./asked";

// Экран вопроса на настоящем сайте (сборщик, 01.12.2026): крупно — только вопрос, причина не повторяется, УНП — под именем.
const options = [{ id: "o1" }];
const REASON = "Получателя вы не назвали, а угадывать я не буду.";

describe("вопрос крупно", () => {
  it("один вопрос — как есть", () => {
    expect(askedOf({ summary: "Кому платим?", options })).toBeNull();
    expect(askedOf({ summary: "Получателя вы не назвали. Кому платим?" })).toBeNull(); // вариантов нет — это не вопрос на листе
  });

  it("две фразы: причина на листе — первая не повторяется; причины нет — мелко под вопросом", () => {
    expect(askedOf({ summary: "Получателя вы не назвали. Кому платим?", clarification_reason: REASON, options })).toEqual({ question: "Кому платим?", before: "", onSheet: "Получателя вы не назвали." });
    expect(askedOf({ summary: "Сумму вы не назвали. Сколько перевести?", options })).toEqual({ question: "Сколько перевести?", before: "Сумму вы не назвали.", onSheet: "" });
  });

  it("встречный ответ виден всегда, крупно — вопрос", () => {
    const reminder = "Можно выбрать вариант ниже или сказать своими словами.";
    expect(askedOf({ summary: reminder + " Сколько перевести?", clarification_reason: REASON, options })?.before).toBe(reminder);
    const a = askedOf({ summary: "Сегодня вторник. Вернёмся к делу. Кому платим?", clarification_reason: REASON, options });
    expect(a).toMatchObject({ question: "Кому платим?", before: "Сегодня вторник. Вернёмся к делу." });
    expect(askedOf({ summary: "Доступно 4 870,40 BYN. Кому платим?", clarification_reason: REASON, options })?.before).toBe("Доступно 4 870,40 BYN.");
  });

  it("инициалы и числа-ссылки не режутся", () => {
    expect(askedOf({ summary: "Платим Ковалёву С. М.?", options })).toBeNull();
    expect(askedOf({ summary: "Доступно 100,00 BYN. Сколько?", summary_parts: [{ text: "Доступно " }, { text: "100,00 BYN", fact_id: "f1" }], options })).toBeNull();
  });
});

describe("вариант: имя и УНП", () => {
  it("УНП — под именем вместе с подсказкой; другое не трогаем", () => {
    expect(nameAndUnp("ИП Ковалёв Сергей Михайлович, УНП 993000023", "последний платёж — 05.11.2026")).toEqual({ name: "ИП Ковалёв Сергей Михайлович", hint: "УНП 993000023 · последний платёж 05.11.2026" });
    expect(nameAndUnp("ООО «Бухгалтер-Профи», УНП 993000115")).toEqual({ name: "ООО «Бухгалтер-Профи»", hint: "УНП 993000115" });
    expect(nameAndUnp("Аренда, 2305", "код назначения")).toEqual({ name: "Аренда, 2305", hint: "код назначения" });
  });

  it("для читалки и для сервера вариант прежний", () => {
    const onChoose = vi.fn();
    const option = { id: "o1", label: "ИП Ковалёв Сергей Михайлович, УНП 993000023", hint: "последний платёж — 05.11.2026", payload: {} } as Option;
    render(<Clarification answer={{ kind: "clarification", trace_id: "t", session_id: "s", summary: "Кому платим?", options: [option] } as AgentResponse} disabled={false} onChoose={onChoose} />);
    screen.getByRole("button", { name: "ИП Ковалёв Сергей Михайлович, УНП 993000023 последний платёж — 05.11.2026" }).click();
    expect(onChoose).toHaveBeenCalledWith(option);
    expect(screen.getByText(/УНП.993000023 · последний платёж 05\.11\.2026/)).toBeInTheDocument();
  });
});
