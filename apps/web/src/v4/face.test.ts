import { describe, expect, it } from "vitest";
import { t } from "../texts";
import { assistantName, currentFace, DEFAULT_FACE, FACE_KEY, faceOf, FACES, pickFace, setFace } from "./face";

describe("лицо помощника (12.16)", () => {
  it("лиц три: у каждого своё имя, знак и рисунок без плитки", () => {
    expect(FACES.map((f) => f.id)).toEqual([1, 2, 3]);
    expect(new Set(FACES.map((f) => f.mark)).size).toBe(3);
    expect(new Set(FACES.map((f) => f.glyph)).size).toBe(3);
    expect(new Set(FACES.map((f) => t(`v6.face.${f.id}.name`))).size).toBe(3);
  });

  it("адрес главнее выбора человека, мусор — лицо по умолчанию", () => {
    expect(pickFace("?face=1", "3")).toBe(1);
    expect(pickFace("", "3")).toBe(3);
    expect(pickFace("", null)).toBe(DEFAULT_FACE);
    for (const bad of ["?face=0", "?face=4", "?face=<script>", "?face="]) expect(pickFace(bad, "palette")).toBe(DEFAULT_FACE);
  });

  it("выбор — сразу на экране, во вкладке браузера и в памяти", () => {
    setFace(3);
    expect(document.documentElement.dataset.face).toBe("3");
    expect(window.localStorage.getItem(FACE_KEY)).toBe("3");
    expect(currentFace()).toBe(faceOf(3));
    expect(assistantName()).toBe(t("v6.face.3.name"));
    expect(document.querySelector<HTMLLinkElement>("link[rel='icon']")?.getAttribute("href")).toBe(faceOf(3).mark);
    setFace(DEFAULT_FACE);
    window.localStorage.removeItem(FACE_KEY);
  });
});
