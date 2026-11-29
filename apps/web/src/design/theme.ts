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

export const THEMES = ["dark", "light"] as const;
export type Theme = (typeof THEMES)[number];
export const DEFAULT_THEME: Theme = "dark";
export const THEME_KEY = "veza.theme";

const FONTS = ["manrope", "onest", "rubik"] as const;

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

// На случай, если theme-init.js не загрузился: тема всё равно встанет до первого кадра приложения.
applyTheme(pickTheme(window.location.search, storage()?.getItem(THEME_KEY) ?? null));
/** Примерка нейтрального тёмного фона: ?bg=b | c (work/DESIGN-V2.md, раздел 6, п. 4). */
export function pickBg(search: string): string | null {
  const asked = new URLSearchParams(search).get("bg");
  return asked === "b" || asked === "c" ? asked : null;
}

const bg = pickBg(window.location.search);
if (bg) document.documentElement.dataset.bg = bg;
const font = pickFont(window.location.search);
if (font) document.documentElement.dataset.font = font;
