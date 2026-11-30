import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { ProcessLine } from "./Route";

// docs/13, раздел 1, «Быстро»: при ожидании дольше секунды видно, что идёт работа (пункт 8.10)
describe("ожидание ответа видно сразу", () => {
  it("до первого шага — «Работаю: …» со значком ожидания, объявляется читалке экрана", () => {
    render(<ProcessLine stops={[]} working open={false} onToggle={() => {}} />);
    expect(screen.getByRole("status").textContent).toMatch(/^Работаю: /);
    expect(document.querySelector('.proc[data-state="running"] .spinner')).not.toBeNull();
  });

  it("идёт шаг — назван этот шаг", () => {
    render(
      <ProcessLine
        stops={[{ id: "s1", title: "Ищу получателя", state: "running" }]}
        working
        open={false}
        onToggle={() => {}}
      />,
    );
    expect(screen.getByRole("status").textContent).toBe("Работаю: Ищу получателя");
  });
});
