import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { t } from "../texts";
import { CodeCells } from "./CodeCells";
import { Autograph, Stamp } from "./Seal";

afterEach(cleanup);

function Field({ start = "" }: { start?: string }) {
  const [code, setCode] = useState(start);
  return (
    <>
      <label htmlFor="code">{t("sign.code_step.label")}</label>
      <CodeCells id="code" inputRef={null} value={code} invalid={false} disabled={false} onChange={setCode} />
    </>
  );
}
const cells = () => Array.from(document.querySelectorAll(".code-cells__cell")).map((c) => c.textContent);

describe("код из SMS ячейками", () => {
  it("шесть ячеек показывают набранное; буквы и пробелы из вставки не попадают", () => {
    render(<Field />);
    expect(cells()).toEqual(["", "", "", "", "", ""]);
    const input = screen.getByLabelText(t("sign.code_step.label"));
    fireEvent.change(input, { target: { value: "код 666 726" } });
    expect(input).toHaveValue("666726");
    expect(cells()).toEqual(["6", "6", "6", "7", "2", "6"]);
  });

  it("следующая ячейка отмечена; код длиннее шести цифр не теряется", () => {
    const { unmount } = render(<Field start="12" />);
    expect(document.querySelectorAll('[data-next="true"]')).toHaveLength(1);
    expect(cells().indexOf("")).toBe(2);
    unmount();
    render(<Field start="12345678" />);
    expect(cells().join("")).toBe("12345678");
  });

  it("настоящее поле одно: цифры, подсказка кода из SMS", () => {
    render(<Field />);
    const inputs = document.querySelectorAll("input");
    expect(inputs).toHaveLength(1);
    expect(inputs[0]).toHaveAttribute("autocomplete", "one-time-code");
    expect(inputs[0]).toHaveAttribute("inputmode", "numeric");
  });
});

describe("подпись и штамп на документе", () => {
  it("росчерк рисуется, когда подписали сейчас; открыли позже — просто стоит", () => {
    const { rerender } = render(<Autograph name="ИП Кравченко О. Н." at="2026-11-25T10:01:00+03:00" draw />);
    expect(document.querySelector(".autograph__stroke")).toHaveAttribute("data-draw", "true");
    expect(document.querySelector(".autograph")?.textContent).toContain("ИП Кравченко О. Н.");
    expect(document.querySelector(".autograph")?.textContent).toContain("25.11.2026, 10:01");
    rerender(<Autograph name="ИП Кравченко О. Н." />);
    expect(document.querySelector(".autograph__stroke")).not.toHaveAttribute("data-draw");
  });

  it("подтвердили кнопкой, без кода — росчерка нет, кто и когда остаются", () => {
    render(<Autograph name="ИП Кравченко О. Н." at="2026-11-25T10:01:00+03:00" flourish={false} />);
    expect(document.querySelector(".autograph__stroke")).toBeNull();
    expect(document.querySelector(".autograph")?.textContent).toContain("ИП Кравченко О. Н.");
  });

  it("штамп называет статус словом банка и ставит дату", () => {
    render(<Stamp status="EXECUTED" at="2026-10-28T12:00:00+03:00" />);
    expect(document.querySelector(".stamp")?.textContent).toMatch(/Исполнен.*28\.10\.2026/);
  });
});
