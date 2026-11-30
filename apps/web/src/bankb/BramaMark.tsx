import brama from "../assets/banks/brama.svg";

/** Знак второго банка: ворота — два столба, свод, замковый камень. Свой рисунок, файлом; одинаков в обеих темах. */
export function BramaMark({ size = 28, className = "" }: { size?: number; className?: string }) {
  return <img className={`brama-mark ${className}`.trim()} src={brama} width={size} height={size} alt="" aria-hidden="true" draggable={false} />;
}
