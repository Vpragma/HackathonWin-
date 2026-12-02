import { useEffect, useState } from "react";
import { config } from "../config";

/** Где открыт экран: дома (всё как раньше) или на сайте по ссылке (docs/21): вход гостем и по паролю. */
export interface SiteMode {
  public: boolean;
  /** На сайте заданы пароли сотрудников: пульт открыт. */
  staff: boolean;
  /** Режим уже известен: до этого служебное не спрашиваем. */
  ready: boolean;
}

const HOME: SiteMode = { public: false, staff: false, ready: true };
const UNKNOWN: SiteMode = { public: false, staff: false, ready: false };
let known: SiteMode | null = null;

/** Заглушка для проверок вида: ?site=1 — как на сайте. Известно сразу, без ожидания. */
function mockMode(): SiteMode {
  let on = false;
  try {
    if (new URLSearchParams(window.location.search).has("site")) sessionStorage.setItem("hw.mock.site", "1");
    on = sessionStorage.getItem("hw.mock.site") === "1";
  } catch {
    on = false;
  }
  return on ? { public: true, staff: true, ready: true } : HOME;
}

async function load(): Promise<SiteMode> {
  if (known) return known;
  if (config.apiMode === "mock") {
    known = mockMode();
    return known;
  }
  try {
    const res = await fetch("/_serve/config", { credentials: "same-origin" });
    const data = (await res.json()) as { public?: boolean; staff?: boolean };
    known = { public: data.public === true, staff: data.staff === true, ready: true };
  } catch {
    known = HOME; // сервер разработки такого адреса не знает — это дом
  }
  return known;
}

export function useSite(): SiteMode {
  const [mode, setMode] = useState<SiteMode>(() => known ?? (config.apiMode === "mock" ? mockMode() : UNKNOWN));
  useEffect(() => {
    let alive = true;
    void load().then((m) => alive && setMode(m));
    return () => {
      alive = false;
    };
  }, []);
  return mode;
}
