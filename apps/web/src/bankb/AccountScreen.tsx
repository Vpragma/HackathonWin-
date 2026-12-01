import { Link } from "react-router";
import type { BankCapabilities } from "../bankCaps";
import { awaitingHuman } from "../components/BankRail";
import { BankText } from "../components/BankText";
import { docTitle } from "../components/docTitle";
import { Icon } from "../components/Icon";
import { Money } from "../components/Money";
import type { Document, Obligation } from "../contracts/bank";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { useHomeExtras } from "../home/Dashboard";
import { useLoad } from "../money/useLoad";
import { NAV } from "../shell/Shell";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";
import { orderName } from "./docs";
import { sectionsOf } from "./look";
import { AccountCard, Block, DayList, Facts, LoadError, Page, Waiting } from "./parts";
import { useBankCaps } from "./useBankCaps";

/**
 * «Счёт» — первый раздел второго банка: карточка счёта, движение по дням, что ждёт подписи, пределы и ближайшие
 * обязательные платежи. На телефоне под карточкой — остальные разделы строками, как и у первого банка.
 */
export function AccountScreen() {
  const { overview, reloadOverview, refreshKey, draft } = useShell();
  const caps = useBankCaps();
  const extras = useHomeExtras(refreshKey);
  const overdraft = useLoad((api, token) => api.bank.overdraft(token), [refreshKey]);
  const ready = overview.status === "ready" ? overview.data : null;
  const main = ready?.accounts.find((a) => a.account.is_default) ?? ready?.accounts[0];

  return (
    <Page title={t("bankb.nav.account")}>
      {overview.status === "loading" ? <Waiting /> : null}
      {overview.status === "error" ? <LoadError onRetry={reloadOverview} /> : null}
      {ready && main ? <AccountCard item={main} items={ready.transactions} onPay={() => draft(t("v2.action_ask.pay"))} overdraft={overdraft.state.status === "ready" ? overdraft.state.data : null} /> : null}
      <Sections caps={caps} />
      {ready && main ? (
        <div className="bb-cols">
          <Block title={t("bankb.nav.movements")} to="/statement" more={t("bankb.account.all")}>
            <DayList items={ready.transactions} limit={4} />
          </Block>
          <div className="bb-stack">
            <Waits documents={ready.documents} />
            {caps && ruleRows(caps).length ? (
              <Block title={t("bankb.account.rules")}>
                <Facts rows={ruleRows(caps)} />
              </Block>
            ) : null}
            <Upcoming items={extras.obligations} failed={extras.failed} />
          </div>
        </div>
      ) : null}
    </Page>
  );
}

/** Обычные платежи: их комиссию человек видит рядом с пределами. */
const USUAL_FEES = ["PAY_SAME_BANK", "PAY_OTHER_BANK"];

/** Пределы и комиссия словами банка: предела, которого нет, в списке нет. */
export function ruleRows(caps: BankCapabilities): [string, string][] {
  const { single, daily, monthly, currency } = caps.limits;
  const rows: [string, string | null][] = [
    [t("bankb.limits.single"), single],
    [t("bankb.limits.daily"), daily],
    [t("bankb.limits.monthly"), monthly],
  ];
  const limits = rows.flatMap(([label, value]): [string, string][] => (value ? [[label, formatMoney(value, currency)]] : []));
  return [...limits, ...caps.fees.filter((f) => USUAL_FEES.includes(f.code)).map((f): [string, string] => [f.title, f.text])];
}

/** На телефоне разделы банка — строками под счётом; на компьютере они в колонке слева. */
function Sections({ caps }: { caps: BankCapabilities | null }) {
  return (
    <nav className="bb-sections" aria-label={t("v4.bank_sections")}>
      {sectionsOf(NAV, caps)
        .filter((s) => s.to !== "/bank")
        .map((s) => (
          <Link key={s.to} className="bb-sections__item" to={s.to}>
            <Icon name={s.icon} size={20} />
            <span>{t(s.label)}</span>
            <Icon name="chevron-right" size={16} />
          </Link>
        ))}
    </nav>
  );
}

function Waits({ documents }: { documents: Document[] }) {
  const waiting = awaitingHuman(documents);
  return (
    <Block className="bb-waits" title={t("v4.tabs.sign_long")} aside={waiting.length ? <span className="count-badge num">{waiting.length}</span> : undefined}>
      {waiting.length === 0 ? (
        <p className="bb-empty">{t("v4.sign_none")}</p>
      ) : (
        <ul className="bb-rows">
          {waiting.slice(0, 3).map((d) => (
            <li key={d.id}>
              <Link className="bb-row" to={`/sign?doc=${encodeURIComponent(d.id)}`}>
                <span className="bb-row__text">
                  <span className="bb-row__title">
                    <BankText value={orderName(d)} />
                  </span>
                  <span className="bb-row__sub num">{docTitle(d)}</span>
                </span>
                {d.amount ? (
                  <span className="bb-row__sum">
                    <Money amount={d.total_debit ?? d.amount} currency={d.currency ?? undefined} />
                  </span>
                ) : null}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Block>
  );
}

function Upcoming({ items, failed }: { items: Obligation[]; failed: boolean }) {
  const next = items.filter((o) => o.status !== "paid").sort((a, b) => a.due_date.localeCompare(b.due_date)).slice(0, 2);
  return (
    <Block title={t("v2.tile.upcoming")}>
      {next.length === 0 ? (
        <p className="bb-empty">{t(failed ? "v2.tile.upcoming_failed" : "dash.upcoming_empty")}</p>
      ) : (
        <ul className="bb-rows">
          {next.map((o) => (
            <li key={o.id} className="bb-row">
              <span className="bb-row__text">
                <span className="bb-row__title">
                  <BankText value={o.title} />
                </span>
                <span className="bb-row__sub num">{t("dash.upcoming_due", { date: formatDate(o.due_date) })}</span>
              </span>
              <span className="bb-row__sum">
                <Money amount={o.amount} currency={o.currency} />
              </span>
            </li>
          ))}
        </ul>
      )}
    </Block>
  );
}
