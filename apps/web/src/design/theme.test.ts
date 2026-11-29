import { describe, expect, it } from "vitest";
import { applyTheme, currentTheme, DEFAULT_THEME, pickFont, pickTheme, setTheme, THEME_KEY, toggleTheme } from "./theme";

describe("тема оформления", () => {
  it("при первом входе — тёмная", () => {
    expect(DEFAULT_THEME).toBe("dark");
    expect(pickTheme("", null)).toBe("dark");
  });

  it("запомненный выбор человека — главнее значения по умолчанию", () => {
    expect(pickTheme("", "light")).toBe("light");
    expect(pickTheme("", "dark")).toBe("dark");
  });

  it("тема из адреса — для снимков: главнее запомненной, мусор не принимается", () => {
    expect(pickTheme("?theme=light", "dark")).toBe("light");
    expect(pickTheme("?theme=dark", "light")).toBe("dark");
    expect(pickTheme("?theme=<script>", "light")).toBe("light");
    expect(pickTheme("?theme=chernila", null)).toBe("dark");
  });

  it("смена темы — сразу атрибутом на корне и в памяти браузера", () => {
    setTheme("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(window.localStorage.getItem(THEME_KEY)).toBe("light");
    expect(toggleTheme()).toBe("dark");
    expect(currentTheme()).toBe("dark");
    expect(window.localStorage.getItem(THEME_KEY)).toBe("dark");
  });

  it("неизвестное значение атрибута читается как тёмная", () => {
    const root = document.createElement("html");
    root.dataset.theme = "sverka";
    expect(currentTheme(root)).toBe("dark");
    applyTheme("light", root);
    expect(currentTheme(root)).toBe("light");
  });

  it("примерка шрифта — только из списка", () => {
    expect(pickFont("?font=manrope")).toBe("manrope");
    expect(pickFont("?font=rubik")).toBe("rubik");
    expect(pickFont("?font=onest")).toBeNull(); // выбранная гарнитура — по умолчанию, без пометки
    expect(pickFont("?font=comic")).toBeNull();
  });
});
