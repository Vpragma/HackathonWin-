import { Navigate } from "react-router";
import { feature, hasFeature } from "../bankCaps";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { HeroMoney } from "../home/Widgets";
import { Loaded } from "../money/parts";
import { useLoad } from "../money/useLoad";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";
import { Facts, OverdraftBar, Page } from "./parts";
import { useBankCaps } from "./useBankCaps";

const rate = (value: string): string => value.replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "").replace(".", ",");

/**
 * «Овердрафт» — раздел, которого нет в первом банке: сколько ещё можно занять, полоса, ставка и срок долга. Лимит
 * меняет не экран: просьбу готовит помощник документом, человек подписывает кодом.
 */
export function OverdraftScreen() {
  const { ask, draft, refreshKey } = useShell();
  const caps = useBankCaps();
  const overdraft = useLoad((api, token) => api.bank.overdraft(token), [refreshKey]);
  // банк сказал, что овердрафта у него нет, — раздела тоже нет
  if (caps && !hasFeature(caps, "overdraft")) return <Navigate to="/bank" replace />;
  return (
    <Page title={t("bankb.nav.overdraft")}>
      <Loaded state={overdraft.state} reload={overdraft.reload}>
        {(od) =>
          od === null ? (
            <p className="bb-empty">{t("bankb.overdraft.none")}</p>
          ) : (
            <>
              <div className="bb-cols bb-cols--even">
                <section className="bb-overdraft p7-scope" aria-label={t("bankb.nav.overdraft")}>
                  <dl className="bb-account__main">
                    <dt>{t("bankb.overdraft.available")}</dt>
                    <dd aria-label={formatMoney(od.available, od.currency)}>
                      <HeroMoney amount={od.available} currency={od.currency} />
                    </dd>
                  </dl>
                  <OverdraftBar used={od.used} limit={od.limit} currency={od.currency} />
                </section>
                <section className="bb-block p7-scope" aria-label={t("bankb.overdraft.terms")}>
                  <Facts
                    rows={[
                      [t("bankb.overdraft.limit"), formatMoney(od.limit, od.currency)],
                      [t("bankb.overdraft.max"), formatMoney(od.max_limit, od.currency)],
                      [t("bankb.overdraft.rate"), t("bankb.overdraft.rate_value", { rate: rate(od.rate_percent) })],
                      [t("bankb.overdraft.due"), od.debt_due ? formatDate(od.debt_due) : t("bankb.overdraft.no_debt")],
                    ]}
                  />
                </section>
              </div>
              <div className="bb-actions">
                <button type="button" className="button button--secondary" onClick={() => ask(feature(caps, "overdraft")?.ask || t("bankb.overdraft.ask"))}>
                  {t("v4.ask_assistant")}
                </button>
                <button type="button" className="button button--secondary" onClick={() => draft(t("bankb.overdraft.raise_ask"))}>
                  {t("bankb.overdraft.raise")}
                </button>
              </div>
              <p className="bb-note">{t("bankb.overdraft.note")}</p>
            </>
          )
        }
      </Loaded>
    </Page>
  );
}
