import { useMemo, useState, type FormEvent } from "react";
import { useLocation } from "react-router";
import { Icon } from "../components/Icon";
import { buildInsights, Greeting, useHomeExtras } from "../home/Dashboard";
import { AccountsTiles, AwaitingTile, HeroBalance, QuickActions, RecentTile, SpendingTile, UpcomingTile } from "../home/Widgets";
import { BankText } from "../components/BankText";
import { useLoad } from "../money/useLoad";
import { todayIso } from "../money/num";
import { useSession } from "../session/SessionProvider";
import { useShell } from "../shell/ShellContext";
import { t, tList } from "../texts";

/** Раскладка главного экрана на большом экране: два варианта для сравнения (work/DESIGN-V2.md, раздел 3). */
export type HomeLayout = "a" | "b";
const LAYOUT_KEY = "veza.home";

/**
 * ?home=b — показать вариант B; выбор живёт до конца вкладки (вход в банк меняет адрес и теряет параметр).
 * Без параметра и без сохранённого выбора — вариант A.
 */
export function homeLayout(search: string, store: Pick<Storage, "getItem" | "setItem"> | null = safeSession()): HomeLayout {
  const asked = new URLSearchParams(search).get("home");
  if (asked === "a" || asked === "b") {
    store?.setItem(LAYOUT_KEY, asked);
    return asked;
  }
  return store?.getItem(LAYOUT_KEY) === "b" ? "b" : "a";
}

function safeSession(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

/**
 * Главный экран второго вида (docs/12-design-v2.md, раздел 2): остаток — самый крупный элемент, под ним ряд
 * круглых действий и поле «Спросить»; ниже — плитки «Ждут подписи», «Траты за месяц» с мини-графиком,
 * «Ближайшие платежи», находки помощника, другие счета и последние операции. Мало текста.
 */
export function HomeScreen() {
  const { session } = useSession();
  const { overview, reloadOverview, refreshKey, ask, draft, busy } = useShell();
  const { obligations, invoices, loans } = useHomeExtras(refreshKey);
  const ready = overview.status === "ready" ? overview.data : null;
  const today = todayIso();
  const monthStart = `${today.slice(0, 7)}-01`;
  const spending = useLoad((api, token) => api.money.spending(token, monthStart, today, "category"), [monthStart, today, refreshKey]);
  const insights = useMemo(() => (ready ? buildInsights(ready.documents, invoices, obligations) : []), [ready, invoices, obligations]);
  const layout = homeLayout(useLocation().search);
  if (!session) return null;

  return (
    <div className="home2" data-layout={layout} aria-busy={overview.status === "loading"}>
      <div className="home2__top">
        <Greeting />
        {overview.status === "loading" ? (
          <div className="hero hero--loading" role="status" aria-label={t("home.loading")}>
            <span className="skeleton skeleton--title" />
            <span className="skeleton skeleton--hero" />
          </div>
        ) : overview.status === "error" ? (
          <div className="notice notice--danger" role="alert">
            <p>{t("home.load_error")}</p>
            <button type="button" className="button button--secondary" onClick={reloadOverview}>
              {t("actions.retry")}
            </button>
          </div>
        ) : ready ? (
          <HeroBalance accounts={ready.accounts} />
        ) : null}
        <QuickActions onDraft={draft} />
        <AskField onAsk={ask} busy={busy} />
      </div>

      {ready ? (
        <div className="home2__tiles">
          <AwaitingTile documents={ready.documents} />
          <SpendingTile report={spending.state.status === "ready" ? spending.state.data : null} monthIndex={Number(today.slice(5, 7)) - 1} />
          <UpcomingTile obligations={obligations} loans={loans} />
          <InsightTiles items={insights} onAsk={ask} disabled={busy} />
          <AccountsTiles accounts={ready.accounts} />
          <RecentTile transactions={ready.transactions} />
        </div>
      ) : null}
    </div>
  );
}

/** Крупное поле «Спросить» со скрепкой и подсказками-«таблетками» — как у трёх ИИ. */
function AskField({ onAsk, busy }: { onAsk: (text: string) => void; busy: boolean }) {
  const [text, setText] = useState("");
  const chips = tList("chat.suggestions").slice(0, 3);
  function submit(e: FormEvent) {
    e.preventDefault();
    if (!text.trim() || busy) return;
    onAsk(text);
    setText("");
  }
  return (
    <div className="askfield">
      <form className="askfield__box" onSubmit={submit}>
        <label htmlFor="home-ask" className="visually-hidden">
          {t("actions.ask_assistant")}
        </label>
        <Icon name="sparkle" size={20} className="askfield__icon" />
        <input id="home-ask" className="askfield__input" value={text} maxLength={4000} placeholder={t("v2.ask_hint")} onChange={(e) => setText(e.target.value)} />
        <button type="submit" className="askfield__send" disabled={!text.trim() || busy} aria-label={t("chat.send")} title={t("chat.send")}>
          <Icon name="arrow-up" size={18} />
        </button>
      </form>
      <ul className="askfield__chips" aria-label={t("chat.suggestions_title")}>
        {chips.map((s) => (
          <li key={s}>
            <button type="button" className="chip" disabled={busy} onClick={() => onAsk(s)}>
              {s}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Находки помощника — плитками с одной кнопкой «Спросить». Составлены кодом из данных банка, без модели. */
function InsightTiles({ items, onAsk, disabled }: { items: ReturnType<typeof buildInsights>; onAsk: (text: string) => void; disabled?: boolean }) {
  if (!items.length) return null;
  return (
    <section className="insights2" aria-labelledby="insights2-title">
      <h2 id="insights2-title" className="section-title">
        {t("v2.tile.insights")}
      </h2>
      <ul className="insights2__list">
        {items.map((it) => (
          <li key={it.id}>
            <button type="button" className="insight2" data-tone={it.tone} disabled={disabled} onClick={() => onAsk(it.ask)}>
              <span className="insight2__badge" data-tone={it.tone}>
                <Icon name={it.icon} size={20} />
              </span>
              <BankText className="insight2__title" value={it.title} />
              <BankText className="insight2__text" value={it.text} />
              <span className="insight2__ask">
                {t("v2.tile.ask")}
                <Icon name="arrow-right" size={16} />
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
