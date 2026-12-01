import { describe, expect, it } from "vitest";
import { firstSentence, type Part } from "./ReadView";

// Сборщик, 01.12.2026: на фразе из двух дел над карточками стояло «Подготовил документов.» — число после двоеточия терялось.
const words = (line: Part[]) => firstSentence(line).line.map((p) => p.text ?? "").join("");

describe("первая фраза над карточкой", () => {
  it.each(["2", "5", "21"])("«Подготовил документов: %s.» — число остаётся, и текстом, и ссылкой на факт", (n) => {
    expect(words([{ text: `Подготовил документов: ${n}. Осталось подписать каждый.` }])).toBe(`Подготовил документов: ${n}.`);
    const parts: Part[] = [{ text: "Подготовил документов: " }, { text: n, fact_id: "f1" }, { text: ". Осталось подписать каждый. Вместе спишется " }, { text: "151,20 BYN", fact_id: "f2" }, { text: "." }];
    expect(words(parts)).toBe(`Подготовил документов: ${n}.`);
    expect(firstSentence(parts)).toMatchObject({ cut: true });
    expect(firstSentence(parts).line[1]).toMatchObject({ fact_id: "f1" });
  });

  it("одна фраза без продолжения — «Подробнее» не нужно", () => {
    expect(firstSentence([{ text: "Подготовил документов: 2." }])).toEqual({ line: [{ text: "Подготовил документов: 2." }], cut: false });
  });

  it("кому и сколько после двоеточия по-прежнему убирается: это есть в карточке", () => {
    expect(words([{ text: "Подготовил платёж: ИП Ковалёв С. М., 800,00 BYN." }])).toBe("Подготовил платёж.");
    expect(words([{ text: "Подготовил платёж: " }, { text: "800,00 BYN", fact_id: "f1" }, { text: ", ИП Ковалёв С. М." }])).toBe("Подготовил платёж.");
    expect(words([{ text: "Подготовил перевод: 800,00 BYN себе на карту." }])).toBe("Подготовил перевод.");
  });
});
