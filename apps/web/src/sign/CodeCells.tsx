import type { Ref } from "react";

const CELLS = 6;

interface CodeCellsProps {
  id: string;
  inputRef: Ref<HTMLInputElement>;
  value: string;
  invalid: boolean;
  disabled: boolean;
  onChange: (digits: string) => void;
}

/**
 * Код из SMS — шесть ячеек, между тройками просвет: так же он стоит в SMS. Настоящее поле одно и лежит поверх ячеек: вставка,
 * подсказка кода над клавиатурой и чтение вслух работают как у обычного поля, ячейки только показывают набранное.
 */
export function CodeCells({ id, inputRef, value, invalid, disabled, onChange }: CodeCellsProps) {
  const count = Math.max(CELLS, value.length);
  return (
    <div className="code-cells" data-invalid={invalid ? "true" : undefined} data-disabled={disabled ? "true" : undefined}>
      <input
        id={id}
        ref={inputRef}
        className="code-cells__input"
        inputMode="numeric"
        autoComplete="one-time-code"
        pattern="[0-9]*"
        maxLength={8}
        value={value}
        aria-invalid={invalid ? true : undefined}
        onChange={(e) => onChange(e.target.value.replace(/\D/g, ""))}
        disabled={disabled}
      />
      <span className="code-cells__row" aria-hidden="true">
        {Array.from({ length: count }, (_, i) => (
          <span key={i} className="code-cells__cell num" data-next={i === value.length ? "true" : undefined}>
            {value[i] ?? ""}
          </span>
        ))}
      </span>
    </div>
  );
}
