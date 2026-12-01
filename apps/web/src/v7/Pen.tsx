import type { CSSProperties } from "react";
import { useFace } from "../v4/face";

/** Знак помощника на столе: рисунок его лица без плитки, цветом текста. */
export function Pen({ size = 32 }: { size?: number }) {
  const face = useFace();
  return <span className="p7-pen" aria-hidden="true" style={{ width: size, height: size, "--glyph": `url("${face.glyph}")` } as CSSProperties} />;
}
