import { useMemo, useState, type FormEvent } from "react";
import { useLocation } from "react-router";
import { BankMark, Icon } from "../components/Icon";
import { currentBank } from "../bankChoice";
import { buildInsights, Greeting, useHomeExtras } from "../home/Dashboard";
import { AccountsTiles, AwaitingTile, HeroBalance, QuickActions, RecentTile, SpendingTile, UpcomingTile } from "../home/Widgets";
import { BankText } from "../components/BankText";
import { useNarrow } from "../components/useNarrow";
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
  const { overview, reloadOverview, refreshKey, ask, draft, busy, send, openChat } = useShell();
  const { obligations, invoices, loans, failed: extrasFailed } = useHomeExtras(refreshKey);
  const ready = overview.status === "ready" ? overview.data : null;
  const today = todayIso();
  const monthStart = `${today.slice(0, 7)}-01`;
  const spending = useLoad((api, token) => api.money.spending(token, monthStart, today, "category"), [monthStart, today, refreshKey]);
  const insights = useMemo(() => (ready ? buildInsights(ready.documents, invoices, obligations, { drafts: false }) : []), [ready, invoices, obligations]);
  const layout = homeLayout(useLocation().search);
  if (!session) return null;

  return (
    <div className="home2" data-layout={layout} aria-busy={overview.status === "loading"}>
      {/* Сначала помощник: поле и то, что он подготовил и заметил (work/HUMAN.md, 16:20, раздел А) */}
      <div className="home2__top">
        <Greeting />
        <AskField onAsk={ask} busy={busy} />
      </div>
      {ready ? (
        <div className="home2__assistant">
          <AwaitingTile documents={ready.documents} />
          <InsightTile items={insights} onAsk={ask} disabled={busy} />
        </div>
      ) : null}

      {/* Банк — фон: остаток, быстрые действия, траты и платежи */}
      <div className="home2__bank">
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
        <QuickActions
          onDraft={draft}
          onFile={(file) => {
            openChat();
            void send("", undefined, file);
          }}
        />
      </div>
      {ready ? (
        <div className="home2__tiles">
          <SpendingTile
            report={spending.state.status === "ready" ? spending.state.data : null}
            failed={spending.state.status === "error"}
            onRetry={spending.reload}
            onAsk={ask}
            monthIndex={Number(today.slice(5, 7)) - 1}
          />
          <UpcomingTile obligations={obligations} loans={loans} failed={extrasFailed} />
          <AccountsTiles accounts={ready.accounts} />
          <RecentTile transactions={ready.transactions} />
        </div>
      ) : null}
    </div>
  );
}

/** Крупное поле «Спросить» со скрепкой и подсказками-«таблетками» — как у трёх ИИ. */
function AskField({ onAsk, busy }: { onAsk: (text: string) => void; busy: boolean }) {
  const narrow = useNarrow(); // на телефоне подсказка короче: длинная обрезалась на полуслове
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
        {/* знак банка, а не «искра»: помощник — часть банка (образец Erica; запись человека 16:20, п. 2) */}
        <span className="askfield__icon" aria-hidden="true">
          <BankMark bank={currentBank()} size={22} />
        </span>
        <input id="home-ask" className="askfield__input" value={text} maxLength={4000} placeholder={narrow ? t("v2.ask_hint_short") : t("v2.ask_hint")} onChange={(e) => setText(e.target.value)} />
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

/** «Помощник заметил» — одна плитка строками: что заметил и вопрос ему в одно касание. Без цветных значков. */
function InsightTile({ items, onAsk, disabled }: { items: ReturnType<typeof buildInsights>; onAsk: (text: string) => void; disabled?: boolean }) {
  return (
    <section className="tile tile--insights" aria-labelledby="insights-tile-title">
      <header className="tile__head">
        <h2 id="insights-tile-title" className="tile__title">
          {t("v2.tile.insights")}
        </h2>
      </header>
      {items.length === 0 ? (
        <p className="tile__empty">{t("v2.tile.insights_none")}</p>
      ) : (
        <ul className="rows">
          {items.slice(0, 3).map((it) => (
            <li key={it.id}>
              <button type="button" className="row row--button" disabled={disabled} onClick={() => onAsk(it.ask)}>
                <span className="row__who">
                  <BankText className="row__name" value={it.title} />
                  <BankText className="row__meta" value={it.text} />
                </span>
                <Icon name="chevron-right" size={18} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
