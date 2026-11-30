import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "../App";
import { ApiError, createApi } from "../api";
import type { AgentApi, HumanNews, RecentTalk } from "../api/agent";
import { chooseBank, type BankId } from "../bankChoice";
import { SessionProvider } from "../session/SessionProvider";
import { t } from "../texts";
import { NEWS_POLL_MS } from "./useTalks";

// Ответ сотрудника банка виден, где бы клиент ни был, а прежний разговор можно найти и открыть (круг 2 проверяющих, находка 47).

const REPLY = "Здравствуйте! Счёт не оплачен, деньги на месте.";
const reply = (session_id = "ses_old", unread = 1): HumanNews => ({
  items: [{ session_id, status: "active", unread, operator: "Анна", text: REPLY, at: "2026-11-30T21:56:00+03:00" }],
  unread,
  open: true,
});
const QUIET: HumanNews = { items: [], unread: 0, open: false };
const talk = (session_id: string, title: string, over: Partial<RecentTalk> = {}): RecentTalk => ({ session_id, title, at: "2026-11-30T21:41:00+03:00", human: "none", unread: 0, ...over });

const OLD = {
  session_id: "ses_old",
  turns: [
    { turn: 1, trace_id: "tr_old", user_message: "позови сотрудника банка", created_at: "2026-11-30T21:41:00+03:00", response: { kind: "answer", trace_id: "tr_old", session_id: "ses_old", summary: "Позвал сотрудника банка.", summary_parts: [{ text: "Позвал сотрудника банка." }] } },
  ],
};

function phone(on: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: on && query.includes("1023"), media: query, addEventListener: () => undefined, removeEventListener: () => undefined }));
}

async function open(path = "/", news: HumanNews = QUIET, recent: RecentTalk[] = [], bank: BankId = "a"): Promise<{ agent: Partial<AgentApi>; state: { news: HumanNews } }> {
  chooseBank(bank);
  const api = createApi("mock");
  const login = await api.bank.demoLogin("main");
  sessionStorage.setItem("hw.session.v1", JSON.stringify(login));
  const state = { news };
  // у заглушки два банка за одним именем: подмена стоит перед обоими
  const agent: Partial<AgentApi> = {
    humanNews: async () => structuredClone(state.news),
    recentTalks: async () => ({ items: recent }),
    getSession: async (_token, id) => {
      if (id !== "ses_old") throw new ApiError(404, null, "нет");
      return structuredClone(OLD) as never;
    },
  };
  const real = api.agent;
  api.agent = new Proxy(real, { get: (target, prop) => agent[prop as keyof AgentApi] ?? Reflect.get(target, prop) });
  render(
    <SessionProvider api={api}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </SessionProvider>,
  );
  return { agent, state };
}

const notice = () => screen.findByText(t("talks.answered"), undefined, { timeout: 4000 });

describe("ответ сотрудника над любым экраном", () => {
  beforeEach(() => phone(false));
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
    chooseBank("a");
    sessionStorage.clear();
  });

  it.each(["/", "/statement", "/bank", "/sign", "/documents", "/analytics", "/products", "/capabilities"])("виден на «%s», со словами сотрудника", async (path) => {
    await open(path, reply());
    await notice();
    expect(screen.getByText(`Анна: ${REPLY}`)).toBeInTheDocument();
  });

  it.each<BankId>(["a", "b"])("банк %s: «Открыть» — тот самый разговор с его репликами", async (bank) => {
    await open("/statement", reply(), [], bank);
    await notice();
    await userEvent.click(screen.getByRole("button", { name: t("talks.open") }));
    expect(await screen.findByText("позови сотрудника банка", undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByLabelText(t("chat.input_label"))).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText(t("talks.answered"))).not.toBeInTheDocument()); // он уже на экране
  });

  it("новостей нет — нет и строки; два ответа — сказано, сколько", async () => {
    await open("/statement");
    await screen.findByRole("heading", { name: t("nav.operations") });
    expect(screen.queryByText(t("talks.answered"))).not.toBeInTheDocument();
  });

  it("несколько ответов — с числом", async () => {
    await open("/statement", reply("ses_old", 2));
    expect(await screen.findByText(t("talks.answered_many", { count: "2" }), undefined, { timeout: 4000 })).toBeInTheDocument();
  });

  it("обращение открыто — новость приходит сама, без действий человека", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { state } = await open("/statement", { ...QUIET, open: true });
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(screen.queryByText(t("talks.answered"))).not.toBeInTheDocument();
    state.news = reply();
    await act(() => vi.advanceTimersByTimeAsync(NEWS_POLL_MS + 200));
    expect(screen.getByText(t("talks.answered"))).toBeInTheDocument();
  });

  it("обращений нет — по кругу не спрашиваем", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { agent } = await open("/statement");
    const asked = vi.fn(async () => structuredClone(QUIET));
    await act(() => vi.advanceTimersByTimeAsync(500));
    agent.humanNews = asked;
    await act(() => vi.advanceTimersByTimeAsync(NEWS_POLL_MS * 3));
    expect(asked).not.toHaveBeenCalled();
  });

  it("пульта в этом запуске нет (404) — экран работает как раньше", async () => {
    const { agent } = await open("/statement");
    agent.humanNews = async () => {
      throw new ApiError(404, null, "нет");
    };
    await screen.findByRole("heading", { name: t("nav.operations") });
    expect(screen.queryByText(t("talks.answered"))).not.toBeInTheDocument();
  });
});

describe("недавние разговоры", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    sessionStorage.clear();
  });

  it("на телефоне — листом из меню профиля; выбор открывает разговор", async () => {
    phone(true);
    await open("/statement", reply(), [talk("ses_old", "позови сотрудника банка", { human: "active", unread: 1 }), talk("ses_2", "сколько у меня денег")]);
    await notice();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: t("v2.client_menu") }));
    await user.click(screen.getByRole("menuitem", { name: new RegExp(t("talks.recent")) }));
    const sheet = await screen.findByRole("dialog", { name: t("talks.recent") });
    const rows = within(sheet).getAllByRole("button").filter((b) => b.className === "talks__row");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent(t("talks.human.active"));
    expect(within(sheet).getByLabelText(t("talks.unread", { count: "1" }))).toBeInTheDocument();
    await user.click(rows[0]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(await screen.findByText("позови сотрудника банка", undefined, { timeout: 4000 })).toBeInTheDocument();
  });

  it("на телефоне у вкладки «Помощник» — счётчик новых ответов", async () => {
    phone(true);
    await open("/statement", reply("ses_old", 3));
    const tabs = await screen.findByRole("navigation", { name: t("nav.menu") });
    expect(await within(tabs).findByLabelText(t("talks.unread", { count: "3" }), undefined, { timeout: 4000 })).toHaveTextContent("3");
  });

  it("на компьютере — в колонке слева, и после перезагрузки: список отдаёт сервер", async () => {
    phone(false);
    await open("/statement", reply(), [talk("ses_old", "позови сотрудника банка", { unread: 1 })]);
    const side = await screen.findByRole("complementary", { name: t("v4.side") });
    const row = await within(side).findByRole("button", { name: "позови сотрудника банка" }, { timeout: 4000 });
    expect(row).toHaveAttribute("data-unread", "true");
    await userEvent.click(row);
    expect(await screen.findByText("Позвал сотрудника банка.", undefined, { timeout: 4000 })).toBeInTheDocument();
  });

  it("разговор забыт и на сервере — открывается новый, а не пустой экран с чужим номером", async () => {
    phone(false);
    await open("/statement", QUIET, [talk("ses_gone", "что-то давнее")]);
    const side = await screen.findByRole("complementary", { name: t("v4.side") });
    await userEvent.click(await within(side).findByRole("button", { name: "что-то давнее" }, { timeout: 4000 }));
    await waitFor(() => expect(sessionStorage.getItem("hw.chat.session.v1")).toBeNull());
  });

  it("список не загрузился — так и сказано, с «Повторить»", async () => {
    phone(true);
    const { agent } = await open("/statement");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: t("v2.client_menu") }));
    agent.recentTalks = async () => {
      throw new ApiError(503, null, "нет");
    };
    await user.click(screen.getByRole("menuitem", { name: t("talks.recent") }));
    expect(await screen.findByText(t("talks.failed"))).toBeInTheDocument();
    agent.recentTalks = async () => ({ items: [] });
    await user.click(screen.getByRole("button", { name: t("actions.retry") }));
    expect(await screen.findByText(t("talks.empty"))).toBeInTheDocument();
  });
});
