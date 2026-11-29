/**
 * Тема оформления (docs/12-design-v2.md, раздел 2): тёмная — главная и по умолчанию, светлая — своя.
 *
 * До первой отрисовки тему ставит public/theme-init.js (атрибут data-theme на <html>), поэтому страница не мигает.
 * Здесь — выбор человека: переключатель в шапке меняет атрибут мгновенно и запоминает выбор в localStorage.
 * ?theme=dark|light в адресе — для снимков экрана: показывает тему, но выбор человека не трогает.
 * ?font=onest|rubik — примерка шрифтов (work/DESIGN-V2.md, раздел 2), тоже без запоминания.
 */
import { useSyncExternalStore } from "react";
import "./fonts.css";
import "./themes.css";
import "./palettes.css";

export const THEMES = ["dark", "light"] as const;
export type Theme = (typeof THEMES)[number];
export const DEFAULT_THEME: Theme = "dark";
export const THEME_KEY = "veza.theme";

const FONTS = ["manrope", "onest", "rubik", "inter", "plex"] as const;

function isTheme(value: unknown): value is Theme {
  return typeof value === "string" && (THEMES as readonly string[]).includes(value);
}

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null; // частный режим или запрет хранилища — тема просто не запоминается
  }
}

/** Какую тему показать: адрес (для снимков) → выбор человека → тёмная. */
export function pickTheme(search: string, saved: string | null): Theme {
  const asked = new URLSearchParams(search).get("theme");
  if (isTheme(asked)) return asked;
  if (isTheme(saved)) return saved;
  return DEFAULT_THEME;
}

/** Ставит тему атрибутом data-theme на корень документа. */
export function applyTheme(theme: Theme, root: HTMLElement = document.documentElement): void {
  root.dataset.theme = theme;
}

/** Текущая тема — из атрибута: его ставит theme-init.js ещё до загрузки приложения. */
export function currentTheme(root: HTMLElement = document.documentElement): Theme {
  return isTheme(root.dataset.theme) ? root.dataset.theme : DEFAULT_THEME;
}

const listeners = new Set<() => void>();

/** Выбор человека: сразу на экране и запомнен для следующего входа. */
export function setTheme(theme: Theme): void {
  applyTheme(theme);
  storage()?.setItem(THEME_KEY, theme);
  for (const fn of listeners) fn();
}

export function toggleTheme(): Theme {
  const next: Theme = currentTheme() === "dark" ? "light" : "dark";
  setTheme(next);
  return next;
}

function subscribe(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Тема для компонентов: перерисовка при смене, без своего состояния. */
export function useTheme(): Theme {
  return useSyncExternalStore(subscribe, () => currentTheme(), () => DEFAULT_THEME);
}

/** Примерка шрифта по адресу: ?font=onest | rubik. Выбранный шрифт — в tokens.css. */
export function pickFont(search: string): string | null {
  const asked = new URLSearchParams(search).get("font");
  return asked && (FONTS as readonly string[]).includes(asked) && asked !== "onest" ? asked : null;
}

/* ---------- Цветовая система (docs/16-design-v3.md, шаг 2): A «Ультрамарин», B «Пуща», C «Вишня» ---------- */

export const PALETTES = ["v", "a", "b", "c"] as const;
export type Palette = (typeof PALETTES)[number];
export const DEFAULT_PALETTE: Palette = "v";
export const PALETTE_KEY = "veza.palette";

function isPalette(value: unknown): value is Palette {
  return typeof value === "string" && (PALETTES as readonly string[]).includes(value);
}

/** Какую систему показать: адрес ?palette=… (для снимков и сравнения) → выбор человека → «Вишня». */
export function pickPalette(search: string, saved: string | null): Palette {
  const asked = new URLSearchParams(search).get("palette");
  if (isPalette(asked)) return asked;
  if (isPalette(saved)) return saved;
  return DEFAULT_PALETTE;
}

export function currentPalette(root: HTMLElement = document.documentElement): Palette {
  return isPalette(root.dataset.palette) ? root.dataset.palette : DEFAULT_PALETTE;
}

/** Выбор человека в меню «Палитра»: сразу на экране и запомнен, как тема. */
export function setPalette(palette: Palette): void {
  document.documentElement.dataset.palette = palette;
  storage()?.setItem(PALETTE_KEY, palette);
  for (const fn of listeners) fn();
}

export function usePalette(): Palette {
  return useSyncExternalStore(subscribe, () => currentPalette(), () => DEFAULT_PALETTE);
}

// На случай, если theme-init.js не загрузился: тема и система всё равно встанут до первого кадра приложения.
applyTheme(pickTheme(window.location.search, storage()?.getItem(THEME_KEY) ?? null));
document.documentElement.dataset.palette = pickPalette(window.location.search, storage()?.getItem(PALETTE_KEY) ?? null);
const font = pickFont(window.location.search);
if (font) document.documentElement.dataset.font = font;
