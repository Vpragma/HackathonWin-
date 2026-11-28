/**
 * Направление дизайна. Владелец — designer. Решения — work/DESIGN.md.
 *
 * Подключение — одна строка в main.tsx после tokens.css и base.css:  import "./design/theme";
 * Проба на живом экране: ?theme=chernila | sverka | marshrut | neutral. Без параметра — направление
 * по умолчанию. Экраны не меняются: направление — это только значения токенов (themes.css).
 */
import "./fonts.css";
import "./themes.css";

export const DESIGN_THEMES = ["chernila", "sverka", "marshrut"] as const;
export type DesignTheme = (typeof DESIGN_THEMES)[number];

/** Предварительный выбор по макетам: «Маршрут» (work/DESIGN.md, раздел 4). */
export const DEFAULT_THEME: DesignTheme | null = "marshrut";

/** Какое направление показать по строке адреса. «neutral» — стартовая тема без направления. */
export function pickTheme(search: string): DesignTheme | null {
  const asked = new URLSearchParams(search).get("theme");
  if (asked === "neutral") return null;
  const known = (DESIGN_THEMES as readonly string[]).includes(asked ?? "");
  return known ? (asked as DesignTheme) : DEFAULT_THEME;
}

/** Ставит направление атрибутом data-theme на корень документа. */
export function applyTheme(theme: DesignTheme | null, root: HTMLElement = document.documentElement): void {
  if (theme) root.dataset.theme = theme;
  else delete root.dataset.theme;
}

applyTheme(pickTheme(window.location.search));
