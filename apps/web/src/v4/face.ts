/**
 * Лицо помощника (этап 12, пункт 12.16): имя, нарисованный знак, вид слов и приветствие. Лиц три; показать —
 * `?face=1|2|3` в адресе, выбрать и запомнить — пункт «Лицо помощника» в меню профиля.
 *
 * Имена — в texts/ui.ru.json (v6.face.<номер>). Третье имя заменено: у «Рады» слова помощника не согласуются («Рада:
 * подготовил платёж»), а «Лад» — порядок и согласие в делах по-белорусски и по-русски — того же рода, что и речь.
 * Задано имя продукта (PRODUCT_NAME) — оно главнее имени лица.
 */
import { useSyncExternalStore } from "react";
import markLad from "../assets/art/mark-rada.svg";
import glyphLad from "../assets/art/mark-rada-glyph.svg";
import markPisar from "../assets/art/mark-pisar-flat.svg";
import glyphPisar from "../assets/art/mark-pisar-flat-glyph.svg";
import markSkarbnik from "../assets/art/mark-skarbnik.svg";
import glyphSkarbnik from "../assets/art/mark-skarbnik-glyph.svg";
import { config } from "../config";
import { t } from "../texts";

export type FaceId = 1 | 2 | 3;

export interface Face {
  id: FaceId;
  /** Знак целиком: плитка с переливом и белый рисунок. */
  mark: string;
  /** Один рисунок без плитки: цвет берёт из currentColor (для мест мельче 20 px). */
  glyph: string;
}

export const FACES: readonly Face[] = [
  { id: 1, mark: markSkarbnik, glyph: glyphSkarbnik },
  { id: 2, mark: markPisar, glyph: glyphPisar },
  { id: 3, mark: markLad, glyph: glyphLad },
];
export const DEFAULT_FACE: FaceId = 2;
export const FACE_KEY = "veza.face";
/** Рабочее имя из настройки: пока оно не заменено, помощника зовут именем лица. */
const WORKING_NAME = "Помощник";

function faceId(value: string | null | undefined): FaceId | null {
  return value === "1" || value === "2" || value === "3" ? (Number(value) as FaceId) : null;
}

/** Какое лицо показать: адрес (для снимков, не запоминается) → выбор человека → лицо по умолчанию. */
export function pickFace(search: string, saved: string | null): FaceId {
  return faceId(new URLSearchParams(search).get("face")) ?? faceId(saved) ?? DEFAULT_FACE;
}

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null; // хранилище закрыто — лицо просто не запоминается
  }
}

export function faceOf(id: FaceId): Face {
  return FACES.find((f) => f.id === id) ?? FACES[0];
}

let current: FaceId = pickFace(window.location.search, storage()?.getItem(FACE_KEY) ?? null);
const listeners = new Set<() => void>();

/** Знак лица — и во вкладке браузера. */
function applyFace(id: FaceId): void {
  document.documentElement.dataset.face = String(id);
  let icon = document.querySelector<HTMLLinkElement>("link[rel='icon']");
  if (!icon) {
    icon = document.createElement("link");
    icon.rel = "icon";
    icon.type = "image/svg+xml";
    document.head.append(icon);
  }
  icon.href = faceOf(id).mark;
}

export function currentFace(): Face {
  return faceOf(current);
}

/** Выбор человека: сразу на экране и запомнен для следующего входа. */
export function setFace(id: FaceId): void {
  current = id;
  storage()?.setItem(FACE_KEY, String(id));
  applyFace(id);
  for (const fn of listeners) fn();
}

/** Имя помощника: настройка продукта, если её задали, иначе имя лица. */
export function assistantName(id: FaceId = current): string {
  return config.productName === WORKING_NAME ? t(`v6.face.${id}.name`) : config.productName;
}

function subscribe(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Лицо для компонентов: перерисовка при смене. */
export function useFace(): Face {
  const id = useSyncExternalStore(
    subscribe,
    () => current,
    () => DEFAULT_FACE,
  );
  return faceOf(id);
}

applyFace(current);
