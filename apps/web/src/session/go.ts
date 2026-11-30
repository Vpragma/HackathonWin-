/** Перейти на адрес с перезагрузкой страницы: у другого банка всё своё, прежнее состояние экрана ему не годится. */
export function go(path: string): void {
  window.location.assign(path);
}
