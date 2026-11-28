import { revealHidden } from "../format/text";

/** Текст из данных банка: только как текст, скрытые символы — видимой меткой. */
export function BankText({ value, className }: { value: string | null | undefined; className?: string }) {
  const { text, hidden } = revealHidden(value ?? "");
  return (
    <span className={className} data-hidden-chars={hidden > 0 ? hidden : undefined}>
      {text}
    </span>
  );
}
