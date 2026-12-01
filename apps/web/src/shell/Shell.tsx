import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";
import type { AgentResponse } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { Icon, type IconName } from "../components/Icon";
import { awaitingHuman } from "../components/BankRail";
import { docTitle } from "../components/docTitle";
import { formatMoney } from "../format/money";
import { OWN_MOVES } from "../sign/DocDetails";
import { mainMoney } from "../sign/money";
import { splitLegal } from "../v4/PaymentsScreen";
import { sectionsOf } from "../bankb/look";
import { useBankCaps } from "../bankb/useBankCaps";
import { useMessageLimit } from "../chat/limit";
import { NOT_SENT, useChat } from "../chat/useChat";
import { useNarrow } from "../components/useNarrow";
import { useBankOverview } from "../screens/useBankOverview";
import { FaultConsole, useFaultCount } from "../service/FaultConsole";
import { ServicePanel, usePanel } from "../service/ServicePanel";
import { ModelView, TraceJournal } from "../service/TracePanels";
import { useSession } from "../session/SessionProvider";
import { PhoneWindow } from "../sign/PhoneWindow";
import { SiteLine } from "../site/SiteLine";
import { BankSwitch } from "../v4/Brand";
import { Pen } from "../v7/Pen";
import { t, type TextKey } from "../texts";
import { AskBar } from "../v4/AskBar";
import { AssistantMark } from "../v4/Brand";
import { assistantName, FACES, setFace, useFace } from "../v4/face";
import { ShellContext, type ShellValue } from "./ShellContext";
import { ThemeToggle } from "./ThemeToggle";
import { Sheet } from "../v4/Sheet";
import { HumanNotice, RecentSheet } from "./Talks";
import { useHumanNews, useRecentTalks } from "./useTalks";
import { useViewport } from "./useViewport";

interface NavItem {
  to: string;
  icon: IconName;
  label: TextKey;
  /** Цвет круга значка — из палитры категорий (docs/17: значки разделов в цветных кругах). */
  tone: string;
}

/**
 * Разделы банка — вторым планом (docs/17-design-v4.md, «Продукт — ИИ-помощник», п. 3): на компьютере — колонка
 * слева под разговорами, на телефоне — вкладка «Банк». Главный экран — помощник.
 */
export const NAV: NavItem[] = [
  { to: "/bank", icon: "home", label: "v4.nav.overview", tone: "suppliers" },
  {
    to: "/documents",
    icon: "documents",
    label: "v4.nav.payments",
    tone: "rent",
  },
  {
    to: "/statement",
    icon: "statement",
    label: "v4.nav.operations",
    tone: "groceries",
  },
  {
    to: "/analytics",
    icon: "analytics",
    label: "v4.nav.analytics",
    tone: "travel",
  },
  { to: "/products", icon: "grid", label: "v4.nav.products", tone: "salary" },
];

/** Три места внизу на телефоне: «Помощник», «Подпись» со счётчиком, «Банк» (docs/17, «Продукт», п. 5). */
const TABS: {
  to: string;
  icon: IconName;
  label: TextKey;
  match: (path: string) => boolean;
}[] = [
  {
    to: "/",
    icon: "assistant",
    label: "v4.tabs.assistant",
    match: (p) => p === "/" || p === "/assistant",
  },
  {
    to: "/sign",
    icon: "sign",
    label: "v4.tabs.sign",
    match: (p) => p.startsWith("/sign"),
  },
  {
    to: "/bank",
    icon: "grid",
    label: "v4.tabs.bank",
    match: (p) => !["/", "/assistant"].includes(p) && !p.startsWith("/sign"),
  },
];

/**
 * Каркас «ИИ-помощник, подключённый к банку» (docs/17): на компьютере — колонка слева (новый разговор, «Ждут
 * подписи», разделы банка), по центру — разговор; на телефоне — шапка с именем помощника и банком и три вкладки.
 * Разговор один на всё приложение; окно «телефон» и служебные панели живут здесь же.
 */
export function Shell() {
  const { api, session, expire, logout } = useSession();
  const location = useLocation();
  const navigate = useNavigate();
  const [refreshKey, setRefreshKey] = useState(0);
  const bankChanged = useCallback(() => setRefreshKey((n) => n + 1), []);
  const onAnswer = useCallback(
    (_answer: AgentResponse) => bankChanged(),
    [bankChanged],
  );
  const maxMessage = useMessageLimit(api.agent, session?.access_token ?? "");
  const { turns, busy, send, sessionId, newDialog, past, openDialog } = useChat({
    agent: api.agent,
    maxMessage,
    accessToken: session?.access_token ?? "",
    onUnauthorized: expire,
    onAnswer,
  });
  const { state: overview, reload: reloadOverview } =
    useBankOverview(refreshKey);
  const { panel, open, close } = usePanel();
  const faultCount = useFaultCount(refreshKey);
  // разделы — этого банка: имена его, состав — по его возможностям
  const nav = sectionsOf(NAV, useBankCaps());
  const [pendingDraft, setPendingDraft] = useState<string | null>(null);
  const onAssistant =
    location.pathname === "/" || location.pathname === "/assistant";
  // колонка слева — на компьютере, шапка и три вкладки — на телефоне: в разметке только одно из двух
  const narrow = useNarrow();
  useViewport();
  // новый экран — с начала: прокрутка прошлого раздела на нём не остаётся
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (scroller.current) scroller.current.scrollTop = 0;
  }, [location.pathname]);
  const face = useFace();
  // ответ сотрудника банка виден на любом экране; разговор, открытый сейчас, показывает его сам
  const token = session?.access_token ?? "";
  const news = useHumanNews(api.agent, token, refreshKey, onAssistant ? sessionId : null);
  const recent = useRecentTalks(api.agent, token, `${refreshKey}:${sessionId ?? ""}:${news.unread}`);

  const openChat = useCallback(() => {
    if (!onAssistant) navigate("/");
  }, [onAssistant, navigate]);
  const ask = useCallback(
    (text: string, voice?: boolean) => {
      const message = text.trim();
      if (!message) return false;
      const taken = send(message, undefined, undefined, voice) !== NOT_SENT;
      // идёт ответ: реплика не теряется, а ждёт человека в поле разговора
      if (!taken) setPendingDraft(message);
      openChat();
      return taken;
    },
    [send, openChat],
  );
  const draft = useCallback(
    (text: string) => {
      setPendingDraft(/\s$/.test(text) ? text : `${text} `);
      openChat();
    },
    [openChat],
  );
  const takeDraft = useCallback(() => {
    const value = pendingDraft;
    if (value !== null) setPendingDraft(null);
    return value;
  }, [pendingDraft]);

  const value = useMemo<ShellValue>(
    () => ({
      turns,
      busy,
      send,
      ask,
      draft,
      openChat,
      pendingDraft,
      takeDraft,
      overview,
      reloadOverview,
      bankChanged,
      refreshKey,
      maxMessage,
    }),
    [
      turns,
      busy,
      send,
      ask,
      draft,
      openChat,
      pendingDraft,
      takeDraft,
      overview,
      reloadOverview,
      bankChanged,
      refreshKey,
      maxMessage,
    ],
  );

  if (!session) return null;
  const allWaiting =
    overview.status === "ready" ? awaitingHuman(overview.data.documents) : [];
  // платёж на паузе антимошенника — не задача «подписать» (круг 5): в счётчик не входит, в колонке — ниже, с меткой
  const waitingDocs = allWaiting.filter((d) => !d.fraud_hold);
  const waiting = waitingDocs.length;
  const route = onAssistant
    ? "assistant"
    : location.pathname.split("/")[1] || "assistant";
  const toggleFaults = () =>
    panel?.kind === "faults" ? close() : open({ kind: "faults" });
  // журнал, «Что видел Писарь» и пульт сбоев: на компьютере — панель сбоку, на телефоне — такой же лист, как остальные
  const PanelFrame = narrow ? Sheet : ServicePanel;
  const startNew = () => {
    newDialog();
    navigate("/");
  };
  const openPast = (id: string) => {
    openDialog(id);
    navigate("/");
  };
  // список с сервера переживает перезагрузку; не ответил — разговоры этой вкладки
  const others = recent
    ? recent.filter((x) => x.session_id !== sessionId).slice(0, 8).map((x) => ({ id: x.session_id, title: x.title, unread: x.unread }))
    : past.map((x) => ({ id: x.id, title: x.title, unread: 0 }));

  return (
    <ShellContext.Provider value={value}>
      <div className="app4" data-route={route}>
        {narrow ? null : (
          <aside className="side" aria-label={t("v4.side")}>
            <div className="side__head">
              <Link
                to="/"
                className="side__brand"
                aria-label={t("v4.tabs.assistant")}
              >
                <Pen size={42} />
                <span className="assistant-name__who">
                  <span className="assistant-name__text">{assistantName(face.id)}</span>
                  <span className="assistant-name__sub">{t("v6.role")}</span>
                </span>
                {news.unread ? <span className="side__count num">{news.unread}</span> : null}
              </Link>
              <BankSwitch />
              <SiteLine />
            </div>

            <button type="button" className="side__new" onClick={startNew}>
              <Icon name="plus" size={20} />
              {t("v4.new_chat")}
            </button>

            <nav className="side__group" aria-label={t("nav.main")}>
              <ul className="side__nav">
                {nav.map((item) => (
                  <li key={item.to}>
                    <NavLink to={item.to} className="side__link">
                      <Icon name={item.icon} size={20} />
                      <span>{t(item.label)}</span>
                    </NavLink>
                  </li>
                ))}
              </ul>
            </nav>

            {/* одна строка на любом экране: число — сколько ждёт, сами документы — на «Подписи» и «Обзоре» */}
            <div className="side__group" data-papers="true">
              <NavLink to="/sign" className="side__link side__sign">
                <Icon name="sign" size={20} />
                <span>{t("v4.tabs.sign_long")}</span>
                {waiting > 0 ? <span className="side__count num">{waiting}</span> : null}
              </NavLink>
              {/* бумаги на столе: первые три, остальные — за числом */}
              {waiting > 0 ? (
                <ul className="p7-papers">
                  {waitingDocs.slice(0, 3).map((d) => (
                    <li key={d.id}>
                      <Link className="p7-paperlink" to={`/sign?doc=${encodeURIComponent(d.id)}`}>
                        <span className="p7-paperlink__leaf" aria-hidden="true" />
                        <span>
                          <b>{d.payee?.name && !OWN_MOVES.has(d.type ?? "") ? <BankText value={splitLegal(d.payee.name).short} /> : docTitle(d)}</b>
                          <small className="num">{[`№\u00a0${d.number}`, mainMoney(d) ? formatMoney(mainMoney(d)!.amount, d.currency ?? "BYN") : ""].filter(Boolean).join(" · ")}</small>
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>

            {others.length ? (
              <section className="side__group side__group--past" aria-labelledby="side-past">
                <h2 className="side__title" id="side-past">
                  {t("v6.past")}
                </h2>
                <ul className="side__docs">
                  {others.map((dialog) => (
                    <li key={dialog.id}>
                      <button type="button" className="side__ask" data-unread={dialog.unread ? "true" : undefined} onClick={() => openPast(dialog.id)}>
                        <BankText value={dialog.title} />
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}

            <div className="side__foot">
              <ClientMenu
                name={session.client.short_name}
                unp={session.client.unp}
                waiting={waiting}
                onFaults={faultCount === null ? undefined : toggleFaults}
                onLogout={() => void logout()}
                wide
              />
              {faultCount === null ? null : (
                <button
                  type="button"
                  className="icon-button"
                  data-role="faults"
                  data-active={faultCount > 0 ? "true" : undefined}
                  aria-label={t("faults.title")}
                  title={t("faults.title")}
                  aria-pressed={panel?.kind === "faults"}
                  onClick={toggleFaults}
                >
                  <Icon name="sliders" size={20} />
                  {faultCount > 0 ? (
                    <span className="icon-button__badge num">
                      {t("faults.count", { count: String(faultCount) })}
                    </span>
                  ) : null}
                </button>
              )}
            </div>
          </aside>
        )}

        {narrow ? (
          <header className="mtop">
            <Link
              to="/"
              className="mtop__brand"
              aria-label={t("v4.tabs.assistant")}
            >
              <Pen size={34} />
            </Link>
            <div className="mtop__who">
              <span className="mtop__title">
                <span className="mtop__name">{assistantName(face.id)}</span>
                <span className="mtop__role">{t("v6.role")}</span>
              </span>
              <BankSwitch compact />
            </div>
            {onAssistant && turns.length ? (
              <button type="button" className="mtop__new" onClick={startNew} aria-label={t("v4.new_chat")} title={t("v4.new_chat")}>
                <Icon name="plus" size={20} />
              </button>
            ) : null}
            <ClientMenu
              name={session.client.short_name}
              unp={session.client.unp}
              waiting={waiting}
              onFaults={faultCount === null ? undefined : toggleFaults}
              onLogout={() => void logout()}
              talks={{ current: sessionId, unread: news.unread, onOpen: openPast }}
            />
            <SiteLine />
          </header>
        ) : null}

        <main className="app4__main">
          <HumanNotice news={news} busy={busy} onOpen={openPast} />
          <div className="app4__scroll" ref={scroller}>
            <Outlet />
          </div>
          {onAssistant ? null : <AskBar />}
        </main>

        {narrow ? (
          <nav className="tabs3" aria-label={t("nav.menu")}>
            {TABS.map((tab) => (
              <Link
                key={tab.to}
                to={tab.to}
                className="tabs3__item"
                aria-current={tab.match(location.pathname) ? "page" : undefined}
              >
                <span className="tabs3__icon">
                  <Icon name={tab.icon} size={24} />
                  {tab.to === "/sign" && waiting > 0 ? (
                    <span className="tabs3__badge num">{waiting}</span>
                  ) : null}
                  {tab.to === "/" && news.unread > 0 ? (
                    <span className="tabs3__badge num" aria-label={t("talks.unread", { count: String(news.unread) })}>
                      {news.unread}
                    </span>
                  ) : null}
                </span>
                <span className="tabs3__label">{t(tab.label)}</span>
              </Link>
            ))}
          </nav>
        ) : null}

        {panel ? (
          <PanelFrame
            title={
              panel.kind === "faults"
                ? t("faults.title")
                : panel.kind === "journal"
                  ? t("journal.title")
                  : t("v6.seen_by", { name: assistantName(face.id) })
            }
            onClose={close}
          >
            {panel.kind === "faults" ? (
              <FaultConsole onChanged={bankChanged} />
            ) : null}
            {panel.kind === "journal" ? (
              <TraceJournal traceId={panel.traceId} />
            ) : null}
            {panel.kind === "model" ? (
              <ModelView traceId={panel.traceId} said={turns.find((x) => x.answer?.trace_id === panel.traceId)?.text} />
            ) : null}
          </PanelFrame>
        ) : null}

        <PhoneWindow />
      </div>
    </ShellContext.Provider>
  );
}

/** «ИП Кравченко О. Н.» → «КО»: кружок профиля. */
export function initials(shortName: string): string {
  const words = shortName
    .replace(/[«»"().]/g, " ")
    .split(/\s+/)
    .filter((w) => w && !/^(ип|ооо|оао|зао|чуп|уп)$/i.test(w));
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase();
}

/** Профиль: кружок с буквами; по нажатию — имя, УНП, «Что умеет помощник», палитра, выход. */
function ClientMenu({
  name,
  unp,
  waiting,
  onFaults,
  onLogout,
  wide = false,
  talks,
}: {
  name: string;
  unp: string;
  waiting: number;
  onFaults?: () => void;
  onLogout: () => void;
  wide?: boolean;
  /** Недавние разговоры — на телефоне, где колонки слева нет. */
  talks?: { current: string | null; unread: number; onOpen: (sessionId: string) => void };
}) {
  const [open, setOpen] = useState(false);
  const [recent, setRecent] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node))
        setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return (
    <div
      className="client-menu"
      ref={box}
      data-wide={wide ? "true" : undefined}
    >
      <button
        type="button"
        className="client-menu__button"
        aria-expanded={open}
        aria-haspopup="true"
        aria-label={t("v2.client_menu")}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="avatar" aria-hidden="true">
          {initials(name)}
        </span>
        {wide ? (
          <span className="client-menu__who-short">
            <BankText className="client-menu__short" value={name} />
            <span className="client-menu__unp num">
              {t("v2.client_unp", { unp })}
            </span>
          </span>
        ) : null}
      </button>
      {open ? (
        <div className="client-menu__panel" role="menu">
          {wide ? null : (
            <button type="button" className="sheet__close client-menu__close" aria-label={t("a11y.close_dialog")} onClick={() => setOpen(false)}>
              <span aria-hidden="true">×</span>
            </button>
          )}
          <p className="client-menu__who">
            <span className="visually-hidden">{t("home.client_label")}: </span>
            <BankText className="client-menu__name" value={name} />
            <span className="client-menu__unp num">
              {t("v2.client_unp", { unp })}
            </span>
          </p>
          {waiting > 0 ? (
            <Link
              role="menuitem"
              className="client-menu__item"
              to="/sign"
              onClick={() => setOpen(false)}
            >
              <Icon name="sign" size={18} />
              {wide ? (
                t("v2.notifications_awaiting", { count: String(waiting) })
              ) : (
                <>
                  {t("v4.tabs.sign_long")}
                  <span className="count-badge num">{waiting}</span>
                </>
              )}
            </Link>
          ) : null}
          {talks ? (
            <button
              type="button"
              role="menuitem"
              className="client-menu__item"
              onClick={() => {
                setOpen(false);
                setRecent(true);
              }}
            >
              <Icon name="clock" size={18} />
              {t("talks.recent")}
              {talks.unread ? <span className="count-badge num">{talks.unread}</span> : null}
            </button>
          ) : null}
          <Link
            role="menuitem"
            className="client-menu__item"
            to="/capabilities"
            onClick={() => setOpen(false)}
          >
            <Icon name="shield" size={18} />
            {t("nav.capabilities")}
          </Link>
          {onFaults ? (
            <Link role="menuitem" className="client-menu__item" to="/two-banks" onClick={() => setOpen(false)}>
              <Icon name="transfer" size={18} />
              {t("twobanks.link")}
            </Link>
          ) : null}
          <TelegramItem />
          {onFaults ? (
            <button
              type="button"
              role="menuitem"
              className="client-menu__item"
              onClick={() => {
                setOpen(false);
                onFaults();
              }}
            >
              <Icon name="sliders" size={18} />
              {t("faults.title")}
            </button>
          ) : null}
          <FacePick />
          <div className="client-menu__theme">
            <span>{t("v4.theme")}</span>
            <ThemeToggle />
          </div>
          <button
            type="button"
            role="menuitem"
            className="client-menu__item"
            onClick={onLogout}
          >
            <Icon name="logout" size={18} />
            {t("actions.logout")}
          </button>
          <p className="client-menu__demo">{t("nav.demo_data")}</p>
        </div>
      ) : null}
      {recent && talks ? <RecentSheet current={talks.current} onOpen={talks.onOpen} onClose={() => setRecent(false)} /> : null}
    </div>
  );
}

/** «Привязать Telegram»: одноразовая ссылка на бота; открыл — чат привязан к этому клиенту (docs/15, раздел 2). */
function TelegramItem() {
  const { api, session } = useSession();
  const [state, setState] = useState<{
    kind: "idle" | "busy" | "off" | "ready";
    url?: string | null;
  }>({ kind: "idle" });
  async function link() {
    if (!session) return;
    setState({ kind: "busy" });
    try {
      const res = await api.agent.telegramLink(session.access_token);
      setState({ kind: "ready", url: res.url });
      if (res.url) window.open(res.url, "_blank", "noopener");
    } catch {
      setState({ kind: "off" });
    }
  }
  return (
    <>
      <button
        type="button"
        role="menuitem"
        className="client-menu__item"
        onClick={() => void link()}
        aria-busy={state.kind === "busy"}
      >
        <Icon name="phone" size={18} />
        {t("v4.telegram_link")}
      </button>
      {state.kind === "off" ? (
        <p className="client-menu__note">{t("v4.telegram_off")}</p>
      ) : null}
      {state.kind === "ready" && state.url ? (
        <p className="client-menu__note">
          <a href={state.url} target="_blank" rel="noopener noreferrer">
            {t("v4.telegram_open")}
          </a>
        </p>
      ) : null}
    </>
  );
}

/** «Лицо помощника»: три знака в служебном меню; выбранное запоминается (12.16). */
function FacePick() {
  const face = useFace();
  return (
    <div className="client-menu__face" role="group" aria-label={t("v6.face.title")}>
      <span className="client-menu__label">{t("v6.face.title")}</span>
      <div className="client-menu__faces">
        {FACES.map((f) => (
          <button key={f.id} type="button" className="face-pick" aria-pressed={f.id === face.id} onClick={() => setFace(f.id)}>
            <AssistantMark size={36} face={f.id} />
            <span>{t(`v6.face.${f.id}.name`)}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
