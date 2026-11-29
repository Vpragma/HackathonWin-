import { describe, expect, it } from "vitest";
import { homeLayout } from "./HomeScreen";

function memory(): Pick<Storage, "getItem" | "setItem"> {
  const data = new Map<string, string>();
  return {
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => void data.set(key, value),
  };
}

describe("раскладка главного экрана для сравнения вариантов", () => {
  it("без параметра — вариант A", () => {
    expect(homeLayout("", memory())).toBe("a");
  });

  it("?home=b живёт до конца вкладки: вход в банк меняет адрес, вариант остаётся", () => {
    const store = memory();
    expect(homeLayout("?home=b", store)).toBe("b");
    expect(homeLayout("", store)).toBe("b");
    expect(homeLayout("?home=a", store)).toBe("a");
    expect(homeLayout("", store)).toBe("a");
  });

  it("чужое значение не принимается", () => {
    expect(homeLayout("?home=<script>", memory())).toBe("a");
  });
});
