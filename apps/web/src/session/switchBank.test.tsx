import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createApi, type Api } from "../api";
import { ApiError } from "../api/errors";
import { chooseBank, currentBank } from "../bankChoice";
import type { LoginResult } from "../contracts/bank";
import { t } from "../texts";
import { BankSwitch } from "../v4/Brand";
import { go } from "./go";
import { savedGuest, saveGuest } from "./guest";
import { SessionProvider, useSession } from "./SessionProvider";

// Смена банка (круг 2 проверяющих, Б-24): туда и обратно — и гость новый, черновик и разговор пропали. Гость прежнего банка
// ждёт до «Выйти»; вернулся — он же, на том же разговоре.

vi.mock("./go", () => ({ go: vi.fn() }));

const SESSION = "hw.session.v1";
const TALK = "hw.chat.session.v1";
let api: Api;
let logout: ReturnType<typeof vi.fn>;

const guest = async (n: number): Promise<LoginResult> => {
  const login = await api.bank.guestLogin();
  return { ...login, client: { ...login.client, id: `cl_guest${n}`, short_name: `Гость ${n}`, name: `Гость ${n}` } };
};
const stored = () => JSON.parse(sessionStorage.getItem(SESSION) ?? "null") as LoginResult | null;

let current: ReturnType<typeof useSession>;
function Peek() {
  current = useSession();
  return null;
}

function open(login: LoginResult) {
  sessionStorage.setItem(SESSION, JSON.stringify(login));
  return render(
    <SessionProvider api={api}>
      <Peek />
      <BankSwitch />
    </SessionProvider>,
  );
}

async function pick(name: RegExp) {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { expanded: false }));
  await user.click(await screen.findByRole("menuitemradio", { name }));
}

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  chooseBank("a");
  api = createApi("mock");
  logout = vi.fn(async () => undefined);
  const real = api.bank;
  api.bank = new Proxy(real, { get: (target, prop) => (prop === "logout" ? logout : Reflect.get(target, prop)) });
  vi.mocked(go).mockClear();
});
afterEach(() => {
  chooseBank("a");
  sessionStorage.clear();
  localStorage.clear();
});

describe("гость меняет банк", () => {
  it("предупреждён; пропуск прежнего банка жив, его вход не отозван", async () => {
    const me = await guest(3);
    saveGuest("a", me);
    sessionStorage.setItem(TALK, "ses_a");
    open(me);
    await userEvent.setup().click(screen.getByRole("button", { expanded: false }));
    expect(screen.getByText(t("v4.connected_hint_guest"))).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("menuitemradio", { checked: false }));
    expect(logout).not.toHaveBeenCalled();
    expect(savedGuest("a")?.client.id).toBe("cl_guest3");
    expect(stored()).toBeNull();
    expect(sessionStorage.getItem(TALK)).toBeNull(); // разговор одного банка в другой не переходит
    expect(currentBank()).toBe("b");
    expect(go).toHaveBeenCalledWith("/login?bank=b");
  });

  it("туда и обратно — тот же гость и тот же разговор, без экрана входа", async () => {
    const mine = await guest(3);
    const there = await guest(8);
    saveGuest("a", mine);
    saveGuest("b", there);
    sessionStorage.setItem(TALK, "ses_a");
    const first = open(mine);
    await act(async () => void (await pick(/Подключить/)));
    expect(stored()?.client.id).toBe("cl_guest8");
    expect(go).toHaveBeenLastCalledWith("/");
    first.unmount();

    sessionStorage.setItem(TALK, "ses_b");
    open(stored()!);
    await act(async () => void (await pick(/Подключить/)));
    expect(currentBank()).toBe("a");
    expect(stored()?.client.id).toBe("cl_guest3");
    expect(sessionStorage.getItem(TALK)).toBe("ses_a");
    expect(go).toHaveBeenLastCalledWith("/");
  });

  it("того гостя больше нет (сутки прошли) — обычный вход, мёртвый пропуск забыт", async () => {
    const mine = await guest(3);
    saveGuest("a", mine);
    saveGuest("b", { ...(await guest(8)), access_token: "мёртвый" });
    open(mine);
    await act(async () => void (await pick(/Подключить/)));
    expect(go).toHaveBeenLastCalledWith("/login?bank=b");
    expect(savedGuest("b")).toBeNull();
    expect(savedGuest("a")?.client.id).toBe("cl_guest3");
  });

  it("нет связи или временный 503 — сохранённый вход гостя остаётся, можно повторить", async () => {
    const mine = await guest(3);
    const other = await guest(8);
    for (const failure of [new ApiError(503, null, "Банк не отвечает"), new TypeError("Failed to fetch")]) {
      saveGuest("b", other);
      vi.spyOn(api.bank, "getClient").mockRejectedValueOnce(failure);
      const view = open(mine);
      await act(async () => void (await current.resumeGuest("b").catch(() => undefined)));
      expect(savedGuest("b")?.client.id).toBe("cl_guest8");
      view.unmount();
    }
    for (const status of [401, 403]) {
      saveGuest("b", other);
      vi.spyOn(api.bank, "getClient").mockRejectedValueOnce(new ApiError(status, null, "Пропуск не действует"));
      const view = open(mine);
      await act(async () => void (await current.resumeGuest("b").catch(() => undefined)));
      expect(savedGuest("b")).toBeNull();
      view.unmount();
    }
  });

  it("«Выйти» — выйти отовсюду: гостя не ждут ни здесь, ни в другом банке", async () => {
    const mine = await guest(3);
    saveGuest("a", mine);
    saveGuest("b", await guest(8));
    open(mine);
    await act(() => current.logout());
    expect(logout).toHaveBeenCalledTimes(1);
    expect(savedGuest("a")).toBeNull();
    expect(savedGuest("b")).toBeNull();
    expect(stored()).toBeNull();
  });
});

describe("готовый клиент меняет банк", () => {
  it("выходит, как раньше; гость другого банка остаётся", async () => {
    saveGuest("b", await guest(8));
    open(await api.bank.demoLogin("main"));
    await userEvent.setup().click(screen.getByRole("button", { expanded: false }));
    expect(screen.getByText(t("v4.connected_hint"))).toBeInTheDocument();
    await act(async () => void (await userEvent.setup().click(screen.getByRole("menuitemradio", { checked: false }))));
    expect(logout).toHaveBeenCalledTimes(1);
    expect(go).toHaveBeenLastCalledWith("/login?bank=b");
    expect(savedGuest("b")?.client.id).toBe("cl_guest8");
    expect(stored()).toBeNull();
  });
});
