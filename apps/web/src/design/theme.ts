/**
 * Направление дизайна. Владелец — designer. Решения — work/DESIGN.md.
 *
 * Подключение — одна строка в main.tsx после tokens.css и base.css:  import "./design/theme";
 * Выбранный «Маршрут» живёт в tokens.css. Для сравнения на защите: ?theme=chernila | sverka — проигравшие
 * направления (themes.css). Экраны не меняются: направление — это только значения токенов.
 */
import "./fonts.css";
import "./themes.css";

export const DESIGN_THEMES = ["chernila", "sverka", "marshrut"] as const;
export type DesignTheme = (typeof DESIGN_THEMES)[number];

/** Выбор по живым экранам: «Маршрут» (work/DESIGN.md, разделы 4 и 7). Его значения — в :root (tokens.css). */
export const DEFAULT_THEME: DesignTheme = "marshrut";

/** Какое направление показать по строке адреса. Неизвестное значение — выбранное направление. */
export function pickTheme(search: string): DesignTheme {
  const asked = new URLSearchParams(search).get("theme");
  const known = (DESIGN_THEMES as readonly string[]).includes(asked ?? "");
  return known ? (asked as DesignTheme) : DEFAULT_THEME;
}

/** Ставит направление атрибутом data-theme на корень документа. */
export function applyTheme(theme: DesignTheme | null, root: HTMLElement = document.documentElement): void {
  if (theme) root.dataset.theme = theme;
  else delete root.dataset.theme;
}

applyTheme(pickTheme(window.location.search));
