import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { FraudAssessment } from "../contracts/agent_response";
import { t, tAgent } from "../texts";
import { FraudStop } from "./FraudStop";
import { docValues } from "./words";

// Слепая проверка вида 2, п. 4: «Положите трубку» было сказано дважды, вызова человека не было, а у платежа «на безопасный
// счёт» стояло назначение, которого человек не называл.
const signal = (code: string) => ({ code, title: code, text: tAgent(`fraud.signals.${code}.text` as never), weight: 2, fact_ids: [] });
const fraud = { level: 2, signals: [signal("safe_account"), signal("authority")], advice: tAgent("fraud.advice.safe_account"), pause_s: 60 } as unknown as FraudAssessment;

function show(over: Partial<Parameters<typeof FraudStop>[0]> = {}) {
  const call = vi.fn();
  const cancel = vi.fn();
  const view = render(
    <FraudStop fraud={fraud} hold={null} payment words={docValues({ type: "payment_order" })} number="58" title="Платёжное поручение № 58" payee="ИП Ковалёв С. М." amount="300.00" currency="BYN" onCancel={cancel} onCallHuman={call} onAnswer={async () => undefined} onReleased={() => undefined} {...over} />,
  );
  return { call, cancel, text: () => (view.container.textContent ?? "").replace(/\s+/g, " ") };
}

describe("«стоп»: что делать", () => {
  it("приказ и звонок в банк — одной фразой, приказ не повторяется", () => {
    const { text } = show();
    expect(text()).toContain("Положите трубку и позвоните в банк по номеру на карте.");
    expect(text().match(/Положите трубку/g)).toHaveLength(1);
  });

  it("сотрудник банка — вторая кнопка, подпись на паузе не трогает", async () => {
    const { call, cancel } = show();
    await userEvent.click(screen.getByRole("button", { name: t("v7_sign.call_human") }));
    expect(call).toHaveBeenCalledTimes(1);
    expect(cancel).not.toHaveBeenCalled();
  });

  it("назначение — только с пометкой, откуда оно; нет — строки нет", () => {
    expect(show({ purpose: "Аренда помещения" }).text()).toContain(`Аренда помещения${t("v7_sign.purpose_past")}`);
    expect(show({ purpose: null }).text()).not.toContain(t("v7_sign.purpose_past"));
  });

  it("признаки и «Всё равно продолжить» остаются на экране", () => {
    const { text } = show();
    for (const s of fraud.signals ?? []) expect(text()).toContain(s.text);
    expect(screen.getByRole("button", { name: t("sign.fraud.continue") })).toBeInTheDocument();
  });
});
