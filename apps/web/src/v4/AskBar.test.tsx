import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "../App";
import { createApi } from "../api";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";

/** Поле помощника на экранах банка (12.15): написал на «Платежах» — открылся разговор с этими словами. */
describe("поле «Напишите, что нужно» на экранах банка", () => {
  it("слова уходят помощнику, и открывается разговор; в самом разговоре поле одно", async () => {
    const user = userEvent.setup();
    render(
      <SessionProvider api={createApi("mock")}>
        <MemoryRouter initialEntries={["/"]}>
          <AppRoutes />
        </MemoryRouter>
      </SessionProvider>,
    );
    await user.click(screen.getByRole("button", { name: t("login.demo_button") }));
    expect(screen.queryByLabelText(t("actions.ask_assistant"))).toBeNull();

    for (const section of [t("v4.nav.payments"), t("v4.nav.analytics"), t("v4.nav.operations"), t("v4.nav.products"), t("v4.nav.overview")]) {
      await user.click(await screen.findByRole("link", { name: section }));
      expect(screen.getByLabelText(t("actions.ask_assistant"))).toBeInTheDocument();
    }

    await user.type(screen.getByLabelText(t("actions.ask_assistant")), "Сколько у меня денег?{Enter}");
    expect(await screen.findByText("Сколько у меня денег?", { selector: "blockquote *, blockquote" })).toBeInTheDocument();
    expect(screen.getByLabelText(t("chat.input_label"))).toBeInTheDocument();
    expect(screen.queryByLabelText(t("actions.ask_assistant"))).toBeNull();
  });
});
