import { useCallback, useMemo, useState, type FormEvent } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { bankName, currentBank } from "../bankChoice";
import type { AgentResponse } from "../contracts/agent_response";
import { BankText } from "../components/BankText";
import { BankMark, Icon, type IconName } from "../components/Icon";
import { awaitingHuman } from "../components/BankRail";
import { useChat } from "../chat/useChat";
import { useBankOverview } from "../screens/useBankOverview";
import { FaultConsole, useFaultCount } from "../service/FaultConsole";
import { ServicePanel, usePanel } from "../service/ServicePanel";
import { ModelView, TraceJournal } from "../service/TracePanels";
import { useSession } from "../session/SessionProvider";
import { PhoneWindow } from "../sign/PhoneWindow";
import { t, type TextKey } from "../texts";
import { ShellContext, type ShellValue } from "./ShellContext";

interface NavItem {
  to: string;
  icon: IconName;
  label: TextKey;
  /** Короткая подпись для нижней навигации на телефоне. */
  short: TextKey;
}

/** Разделы банка. Порядок — как в docs/11: от ежедневного к редкому. */
export const NAV: NavItem[] = [
  { to: "/", icon: "home", label: "nav.home", short: "nav.home" },
  { to: "/documents", icon: "documents", label: "nav.payments_documents", short: "nav.documents" },
  { to: "/statement", icon: "statement", label: "nav.statement", short: "nav.statement" },
  { to: "/analytics", icon: "analytics", label: "nav.analytics", short: "nav.analytics" },
  { to: "/cards", icon: "card", label: "nav.cards", short: "nav.cards" },
  { to: "/loans", icon: "credit", label: "nav.loans", short: "nav.loans" },
];

/**
 * Каркас приложения (docs/11, раздел 4, п. 1): слева — разделы банка со значками, по центру — раздел.
 * Разговор с помощником один на все разделы; окно «телефон» и служебные панели живут здесь же.
 * На телефоне разделы — в нижней навигации.
 */
export function Shell() {
  const { api, session, expire, logout } = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const [refreshKey, setRefreshKey] = useState(0);
  const bankChanged = useCallback(() => setRefreshKey((n) => n + 1), []);
  // Любой ответ мог поменять банк (черновик, отмена): обзор перечитывается без мерцания.
  const onAnswer = useCallback((_answer: AgentResponse) => bankChanged(), [bankChanged]);
  const { turns, busy, send } = useChat({ agent: api.agent, accessToken: session?.access_token ?? "", onUnauthorized: expire, onAnswer });
  const { state: overview, reload: reloadOverview } = useBankOverview(refreshKey);
  const { panel, open, close } = usePanel();
  const faultCount = useFaultCount(refreshKey);

  const ask = useCallback(
    (text: string) => {
      const message = text.trim();
      if (!message) return;
      void send(message);
      navigate("/");
    },
    [send, navigate],
  );

  const value = useMemo<ShellValue>(
    () => ({ turns, busy, send, ask, overview, reloadOverview, bankChanged, refreshKey }),
    [turns, busy, send, ask, overview, reloadOverview, bankChanged, refreshKey],
  );

  if (!session) return null;
  const waiting = overview.status === "ready" ? awaitingHuman(overview.data.documents).length : 0;
  const onHome = location.pathname === "/";

  return (
    <ShellContext.Provider value={value}>
      <div className="shell" data-home={onHome ? "true" : undefined}>
        <aside className="nav" aria-label={t("nav.main")}>
          <div className="nav__brand">
            <BankMark bank={currentBank()} />
            <span className="nav__brand-text">
              <span className="nav__brand-name">{bankName()}</span>
              <span className="nav__brand-sub">{t("nav.for_business")}</span>
            </span>
          </div>

          <nav className="nav__items">
            {NAV.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.to === "/"} className="nav__item">
                <Icon name={item.icon} />
                <span className="nav__label">{t(item.label)}</span>
                {item.to === "/documents" && waiting > 0 ? (
                  <span className="nav__badge num" title={t("home.documents_awaiting_count", { count: String(waiting) })}>
                    {waiting}
                  </span>
                ) : null}
              </NavLink>
            ))}
          </nav>

          <div className="nav__foot">
            <NavLink to="/capabilities" className="nav__item nav__item--service">
              <Icon name="shield" />
              <span className="nav__label">{t("nav.capabilities")}</span>
            </NavLink>
            {faultCount === null ? null : (
              <button
                type="button"
                className="nav__item nav__item--service"
                aria-pressed={panel?.kind === "faults"}
                onClick={() => (panel?.kind === "faults" ? close() : open({ kind: "faults" }))}
              >
                <Icon name="sliders" />
                <span className="nav__label">{t("faults.title")}</span>
                {faultCount > 0 ? <span className="nav__badge nav__badge--warn num">{t("faults.count", { count: String(faultCount) })}</span> : null}
              </button>
            )}
            <div className="nav__client">
              <span className="nav__avatar" aria-hidden="true">
                {initials(session.client.short_name)}
              </span>
              <span className="nav__client-text">
                <span className="visually-hidden">{t("home.client_label")}: </span>
                <BankText className="nav__client-name" value={session.client.short_name} />
                <span className="nav__client-unp num">{t("home.client_unp", { unp: session.client.unp })}</span>
              </span>
              <button type="button" className="nav__logout" onClick={() => void logout()} title={t("actions.logout")}>
                <Icon name="logout" size={18} />
                <span className="visually-hidden">{t("actions.logout")}</span>
              </button>
            </div>
            <p className="nav__demo">{t("nav.demo_data")}</p>
          </div>
        </aside>

        <header className="mobilebar">
          <BankMark size={24} bank={currentBank()} />
          <span className="mobilebar__name">{bankName()}</span>
          <BankText className="mobilebar__client" value={session.client.short_name} />
          {faultCount === null ? null : (
            <button
              type="button"
              className="mobilebar__service"
              aria-label={t("faults.title")}
              aria-pressed={panel?.kind === "faults"}
              onClick={() => (panel?.kind === "faults" ? close() : open({ kind: "faults" }))}
            >
              <Icon name="sliders" size={18} />
              {faultCount > 0 ? <span className="num">{t("faults.count", { count: String(faultCount) })}</span> : null}
            </button>
          )}
          <button type="button" className="mobilebar__logout" onClick={() => void logout()}>
            {t("actions.logout")}
          </button>
        </header>

        <div className="shell__main">
          {onHome ? null : <AskBar onAsk={ask} busy={busy} />}
          <Outlet />
        </div>

        <nav className="tabbar" aria-label={t("nav.menu")}>
          {NAV.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.to === "/"} className="tabbar__item">
              <Icon name={item.icon} size={22} />
              <span>{t(item.short)}</span>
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

        <PhoneWindow />
      </div>
    </ShellContext.Provider>
  );
}

/** «ИП Кравченко О. Н.» → «КО»: кружок рядом с именем клиента. */
export function initials(shortName: string): string {
  const words = shortName
    .replace(/[«»"().]/g, " ")
    .split(/\s+/)
    .filter((w) => w && !/^(ип|ооо|оао|зао|чуп|уп)$/i.test(w));
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase();
}

/** Строка «Спросить помощника» над любым разделом, кроме главного: помощник доступен отовсюду. */
function AskBar({ onAsk, busy }: { onAsk: (text: string) => void; busy: boolean }) {
  const [text, setText] = useState("");
  function submit(e: FormEvent) {
    e.preventDefault();
    if (!text.trim() || busy) return;
    onAsk(text);
    setText("");
  }
  return (
    <form className="askbar" onSubmit={submit} role="search">
      <Icon name="assistant" />
      <label className="visually-hidden" htmlFor="askbar-input">
        {t("actions.ask_assistant")}
      </label>
      <input id="askbar-input" className="askbar__input" value={text} maxLength={4000} placeholder={t("dash.ask_bar_placeholder")} onChange={(e) => setText(e.target.value)} />
      <button type="submit" className="button button--primary button--sm" disabled={!text.trim() || busy}>
        {t("dash.ask_action")}
      </button>
    </form>
  );
}
