// Переход «окно ⇄ экран» (запись человека 02.12 11:15): окно плавно вырастает в полный экран из своего места и так же
// возвращается обратно в то же окно, разговор — на том же месте. Общий элемент через View Transitions; кривая и длительность
// — как у переходов «Вежи» (design/tokens.css: --ease-out). «Уменьшить движение» или браузер без переходов — сразу.
import { flushSync } from "react-dom";

const NAME = "tz-morph";
let opened: HTMLElement | null = null; // окно, из которого раскрыт экран
let returning = false; // разговор возвращается к окну: не прокручивать его в конец

type ViewDoc = Document & { startViewTransition?: (cb: () => void) => { finished: Promise<void> } };

export function reducedMotion(): boolean {
  return Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
}

function screenEl(): HTMLElement | null {
  // экран раздела — первый видимый ребёнок рамки, кроме разговора и служебных полос
  return document.querySelector<HTMLElement>(".tz-frame > :not(.tz-chat):not(.tz-backbar):not(.tz-toast):not(.tz-veil)");
}

function morph(from: HTMLElement | null, run: () => void, to: () => HTMLElement | null): void {
  const doc = document as ViewDoc;
  if (!from || reducedMotion() || !doc.startViewTransition) {
    run();
    return;
  }
  from.style.viewTransitionName = NAME;
  let target: HTMLElement | null = null;
  const t = doc.startViewTransition(() => {
    from.style.viewTransitionName = "";
    flushSync(run);
    target = to();
    if (target) target.style.viewTransitionName = NAME;
  });
  void t.finished.finally(() => {
    from.style.viewTransitionName = "";
    if (target) target.style.viewTransitionName = "";
  });
}

/** Окно в ответе → полный экран раздела. */
export function openWindow(win: HTMLElement | null, go: () => void): void {
  opened = win;
  morph(win, go, screenEl);
}

/** Экран раздела → назад в разговор, в то же окно. */
export function backToWindow(go: () => void): void {
  returning = true;
  morph(screenEl(), go, () => {
    const win = opened && document.contains(opened) ? opened : null;
    win?.scrollIntoView({ block: "center" });
    return win;
  });
  window.setTimeout(() => {
    returning = false;
  }, 600);
}

/** Разговор возвращается к окну — свою прокрутку в конец он не делает. */
export function isReturning(): boolean {
  return returning;
}
