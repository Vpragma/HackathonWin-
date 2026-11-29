import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router";
import { bankName, currentBank } from "../bankChoice";
import type { AgentResponse } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { BankMark, Icon, type IconName } from "../components/Icon";
import { awaitingHuman } from "../components/BankRail";
import { useChat } from "../chat/useChat";
import { PALETTES, setPalette, usePalette } from "../design/theme";
import { useBankOverview } from "../screens/useBankOverview";
import { FaultConsole, useFaultCount } from "../service/FaultConsole";
import { ServicePanel, usePanel } from "../service/ServicePanel";
import { ModelView, TraceJournal } from "../service/TracePanels";
import { useSession } from "../session/SessionProvider";
import { PhoneWindow } from "../sign/PhoneWindow";
import { AssistantPanel } from "./AssistantPanel";
import { t, type TextKey } from "../texts";
import { ShellContext, type ShellValue } from "./ShellContext";
import { ThemeToggle } from "./ThemeToggle";

interface NavItem {
  to: string;
  icon: IconName;
  label: TextKey;
  /** Пункт нижнего меню на телефоне. */
  tab?: boolean;
}

/**
 * Разделы банка (docs/12, раздел 2): на большом экране — верхняя строка, на телефоне — нижнее меню из пяти
 * пунктов, помощник посередине. Колонки меню слева больше нет: это приложение, а не панель управления.
 */
export const NAV: NavItem[] = [
  { to: "/", icon: "home", label: "nav.home", tab: true },
  { to: "/documents", icon: "documents", label: "nav.payments", tab: true },
  { to: "/assistant", icon: "assistant", label: "nav.assistant", tab: true },
  { to: "/statement", icon: "statement", label: "nav.operations", tab: true },
  { to: "/analytics", icon: "analytics", label: "nav.analytics" },
  { to: "/products", icon: "grid", label: "nav.products", tab: true },
];

/**
 * Разделы банка в верхней строке — тихим текстом. Помощника среди них нет: он — поле в шапке, которое открывает
 * разговор поверх страницы (work/HUMAN.md, 16:20, раздел А; work/DESIGN-V2.md, раздел 5).
 */
const TOP_ORDER = ["/", "/documents", "/statement", "/analytics", "/products"];

/**
 * Каркас приложения: шапка с разделами, темой и профилем; по центру — раздел; разговор с помощником один на
 * все разделы; окно «телефон» и служебные панели живут здесь же.
 */
export function Shell() {
  const { api, session, expire, logout } = useSession();
  const location = useLocation();
  const [refreshKey, setRefreshKey] = useState(0);
  const bankChanged = useCallback(() => setRefreshKey((n) => n + 1), []);
  // Любой ответ мог поменять банк (черновик, отмена): обзор перечитывается без мерцания.
  const onAnswer = useCallback((_answer: AgentResponse) => bankChanged(), [bankChanged]);
  const { turns, busy, send } = useChat({ agent: api.agent, accessToken: session?.access_token ?? "", onUnauthorized: expire, onAnswer });
  const { state: overview, reload: reloadOverview } = useBankOverview(refreshKey);
  const { panel, open, close } = usePanel();
  const faultCount = useFaultCount(refreshKey);
  const [pendingDraft, setPendingDraft] = useState<string | null>(null);
  // Разговор поверх страницы: открыт — поле в шапке скрыто, пишут в панели
  const [chatOpen, setChatOpen] = useState(false);
  const onAssistantPage = location.pathname === "/assistant";
  useEffect(() => {
    if (onAssistantPage) setChatOpen(false);
  }, [onAssistantPage]);

  const openChat = useCallback(() => {
    if (!onAssistantPage) setChatOpen(true);
  }, [onAssistantPage]);
  const ask = useCallback(
    (text: string) => {
      const message = text.trim();
      if (!message) return;
      void send(message);
      openChat();
    },
    [send, openChat],
  );
  const draft = useCallback(
    (text: string) => {
      // начатая фраза («Заплати») — с пробелом в конце: человек сразу пишет дальше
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
    () => ({ turns, busy, send, ask, draft, openChat, pendingDraft, takeDraft, overview, reloadOverview, bankChanged, refreshKey }),
    [turns, busy, send, ask, draft, openChat, pendingDraft, takeDraft, overview, reloadOverview, bankChanged, refreshKey],
  );

  if (!session) return null;
  const waiting = overview.status === "ready" ? awaitingHuman(overview.data.documents).length : 0;
  const route = location.pathname === "/" ? "home" : location.pathname.split("/")[1] || "home";
  const top = TOP_ORDER.map((to) => NAV.find((n) => n.to === to)).filter((n): n is NavItem => Boolean(n));
  const toggleFaults = () => (panel?.kind === "faults" ? close() : open({ kind: "faults" }));

  return (
    <ShellContext.Provider value={value}>
      <div className="app" data-route={route}>
        <header className="topbar">
          <Link to="/" className="topbar__brand" aria-label={t("nav.home")}>
            <BankMark bank={currentBank()} size={32} />
            <span className="topbar__brand-name">{bankName()}</span>
          </Link>

          <nav className="topnav" aria-label={t("nav.main")}>
            {top.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.to === "/"} className="topnav__item">
                <span className="topnav__label">{t(item.label)}</span>
                {item.to === "/documents" && waiting > 0 ? (
                  <span className="topnav__badge num" title={t("home.documents_awaiting_count", { count: String(waiting) })}>
                    {waiting}
                  </span>
                ) : null}
              </NavLink>
            ))}
          </nav>

          {route === "assistant" || route === "home" || chatOpen ? <span className="topbar__spacer" /> : <AskPill onOpen={openChat} />}

          <div className="topbar__tools">
            <ThemeToggle />
            {faultCount === null ? null : (
              <button type="button" className="icon-button" data-role="faults" data-active={faultCount > 0 ? "true" : undefined} aria-label={t("faults.title")} title={t("faults.title")} aria-pressed={panel?.kind === "faults"} onClick={toggleFaults}>
                <Icon name="sliders" size={20} />
                {faultCount > 0 ? <span className="icon-button__badge num">{t("faults.count", { count: String(faultCount) })}</span> : null}
              </button>
            )}
            <ClientMenu
              name={session.client.short_name}
              unp={session.client.unp}
              waiting={waiting}
              onFaults={faultCount === null ? undefined : toggleFaults}
              onLogout={() => void logout()}
            />
          </div>
        </header>

        <div className="app__main">
          <Outlet />
        </div>

        <nav className="tabbar" aria-label={t("nav.menu")}>
          {NAV.filter((n) => n.tab).map((item) => (
            <NavLink key={item.to} to={item.to} end={item.to === "/"} className="tabbar__item" data-center={item.to === "/assistant" ? "true" : undefined}>
              <span className="tabbar__icon">
                <Icon name={item.icon} size={item.to === "/assistant" ? 24 : 22} />
                {item.to === "/documents" && waiting > 0 ? <span className="tabbar__badge num">{waiting}</span> : null}
              </span>
              <span className="tabbar__label">{t(item.label)}</span>
            </NavLink>
          ))}
        </nav>

        {panel ? (
          <ServicePanel title={panel.kind === "faults" ? t("faults.title") : panel.kind === "journal" ? t("journal.title") : t("model_view.title")} onClose={close}>
            {panel.kind === "faults" ? <FaultConsole onChanged={bankChanged} /> : null}
            {panel.kind === "journal" ? <TraceJournal traceId={panel.traceId} /> : null}
            {panel.kind === "model" ? <ModelView traceId={panel.traceId} /> : null}
          </ServicePanel>
        ) : null}

        {chatOpen && !onAssistantPage ? <AssistantPanel onClose={() => setChatOpen(false)} /> : null}

        <PhoneWindow />
      </div>
    </ShellContext.Provider>
  );
}

/** «ИП Кравченко О. Н.» → «КО»: кружок профиля в шапке. */
export function initials(shortName: string): string {
  const words = shortName
    .replace(/[«»"().]/g, " ")
    .split(/\s+/)
    .filter((w) => w && !/^(ип|ооо|оао|зао|чуп|уп)$/i.test(w));
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase();
}

/** Поле «Спросите помощника» в шапке: открывает разговор поверх страницы. Писать — в самой панели: поле на экране одно. */
function AskPill({ onOpen }: { onOpen: () => void }) {
  return (
    <button type="button" className="askpill askpill--button" onClick={onOpen} aria-label={t("v2.ask_open")}>
      <BankMark bank={currentBank()} size={20} />
      <span className="askpill__placeholder">{t("v2.ask_placeholder")}</span>
    </button>
  );
}

/** Профиль: кружок с буквами; по нажатию — имя, УНП, «Что умеет помощник», выход. */
function ClientMenu({ name, unp, waiting, onFaults, onLogout }: { name: string; unp: string; waiting: number; onFaults?: () => void; onLogout: () => void }) {
  const palette = usePalette();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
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
    <div className="client-menu" ref={box}>
      <button type="button" className="client-menu__button" aria-expanded={open} aria-haspopup="true" aria-label={t("v2.client_menu")} onClick={() => setOpen((v) => !v)}>
        <span className="avatar" aria-hidden="true">
          {initials(name)}
        </span>
      </button>
      {open ? (
        <div className="client-menu__panel" role="menu">
          <p className="client-menu__who">
            <span className="visually-hidden">{t("home.client_label")}: </span>
            <BankText className="client-menu__name" value={name} />
            <span className="client-menu__unp num">{t("v2.client_unp", { unp })}</span>
          </p>
          {waiting > 0 ? (
            <Link role="menuitem" className="client-menu__item" to="/documents" onClick={() => setOpen(false)}>
              <Icon name="pen" size={18} />
              {t("v2.notifications_awaiting", { count: String(waiting) })}
            </Link>
          ) : null}
          <Link role="menuitem" className="client-menu__item" to="/capabilities" onClick={() => setOpen(false)}>
            <Icon name="shield" size={18} />
            {t("nav.capabilities")}
          </Link>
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
          {/* три цветовые системы (docs/16-design-v3.md): человек сравнит и выберет; выбор запоминается, как тема */}
          <div className="client-menu__palette" role="group" aria-label={t("v2.palette.title")}>
            <span className="client-menu__palette-title">{t("v2.palette.title")}</span>
            {PALETTES.map((p) => (
              <button
                key={p}
                type="button"
                role="menuitemradio"
                aria-checked={palette === p}
                className="client-menu__palette-item"
                onClick={() => setPalette(p)}
              >
                <span className={`client-menu__swatch client-menu__swatch--${p}`} aria-hidden="true" />
                {t(`v2.palette.${p}`)}
              </button>
            ))}
          </div>
          <button type="button" role="menuitem" className="client-menu__item" onClick={onLogout}>
            <Icon name="logout" size={18} />
            {t("actions.logout")}
          </button>
          <p className="client-menu__demo">{t("nav.demo_data")}</p>
        </div>
      ) : null}
    </div>
  );
}
