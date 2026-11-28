import { describe, expect, it } from "vitest";
import { applyTheme, DEFAULT_THEME, DESIGN_THEMES, pickTheme } from "./theme";

describe("направление дизайна", () => {
  it("берёт направление из адреса", () => {
    for (const theme of DESIGN_THEMES) expect(pickTheme(`?theme=${theme}`)).toBe(theme);
  });

  it("без параметра и с неизвестным значением — направление по умолчанию", () => {
    expect(pickTheme("")).toBe(DEFAULT_THEME);
    expect(pickTheme("?theme=<script>")).toBe(DEFAULT_THEME);
  });

  it("neutral — стартовая тема без атрибута", () => {
    expect(pickTheme("?theme=neutral")).toBeNull();
    const root = document.createElement("html");
    applyTheme("sverka", root);
    expect(root.dataset.theme).toBe("sverka");
    applyTheme(null, root);
    expect(root.dataset.theme).toBeUndefined();
  });
});
