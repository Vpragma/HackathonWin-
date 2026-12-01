import { useState, type ReactNode } from "react";
import { categoryKey, categoryLabel } from "../format/category";
import { formatMoney } from "../format/money";
import { useNarrow } from "../components/useNarrow";
import { useShell } from "../shell/ShellContext";
import { Sheet } from "../v4/Sheet";
import { t } from "../texts";
import { kop, ratio } from "./num";
import { Loaded, Segmented } from "./parts";
import "./offers.css";
import { useLoad } from "./useLoad";

const pct = (value: string) => value.replace(/\.0+$/, "").replace(".", ",");

/**
 * «Карты» (docs/10, раздел 2.8): какая бизнес-карта с возвратом выгоднее при покупках клиента. Расчёт — банка:
 * возврат по категориям с пределом, минус обслуживание. «Оформить» — фраза помощнику: он готовит заявку,
 * отправляет её человек.
 */
export function CardsScreen({ embedded = false }: { embedded?: boolean }) {
  const { ask } = useShell();
  const narrow = useNarrow();
  const [open, setOpen] = useState<string | null>(null);
  const [months, setMonths] = useState<3 | 6 | 12>(6);
  const report = useLoad((api, token) => api.money.cashback(token, months), [months]);
  const Outer = embedded ? EmbeddedOuter : PageOuter;

  return (
    <Outer>
        <div className="page__head">
          {embedded ? <h2 className="section-title">{t("v2.products.compare_title")}</h2> : <h1 className="page__title">{t("nav.cards")}</h1>}
          <Segmented<3 | 6 | 12>
            value={months}
            label={t("money.cards.period_label")}
            onChange={setMonths}
            options={[
              { value: 3, label: t("money.period.m3") },
              { value: 6, label: t("money.period.m6") },
              { value: 12, label: t("money.period.m12") },
            ]}
          />
        </div>

        <Loaded state={report.state} reload={report.reload}>
          {(rep) => {
            const best = rep.offers?.[0];
            const paysOff = best ? Number(best.net_year) > 0 : false;
            const top = Math.max(1, kop(best?.net_year ?? "0"));
            return (
              <>
                <p className="page__lead">
                  {t("money.cards.assumption", { count: String(rep.purchases_count), total: formatMoney(rep.purchases_total, rep.currency), months: String(rep.months) })}
                </p>
                {rep.reliable ? null : (
                  <p className="notice notice--warn" role="note">
                    {t("money.cards.unreliable")}
                  </p>
                )}

                <ul className="offers tile p7-scope">
                  {(rep.offers ?? []).map((o, i) => {
                    const isBest = i === 0 && paysOff && rep.reliable;
                    return (
                      <li key={o.product.id}>
                        <section className="offer" data-best={isBest ? "true" : undefined} aria-label={o.product.title}>
                          <header className="offer__head">
                            <h3 className="offer__title">
                              {o.product.title} {isBest ? <span className="offer__badge">{t("money.cards.best")}</span> : null}
                            </h3>
                            <p className="offer__net num" data-negative={Number(o.net_year) <= 0 ? "true" : undefined}>
                              {t("money.cards.per_year", { amount: formatMoney(o.net_year, rep.currency) })}
                              <span className="offer__net-label">{t(Number(o.net_year) > 0 ? "money.cards.net_label" : "money.cards.net_loss")}</span>
                            </p>
                          </header>
                          <svg className="offer__bar" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true" focusable="false">
                            <rect className="bars__rail" x="0" y="0" width="100" height="6" rx="3" />
                            <rect className="offer__bar-fill" x="0" y="0" width={Number(o.net_year) > 0 ? ratio(o.net_year, top) * 100 : 0} height="6" rx="3" />
                          </svg>
                          <p className="offer__terms">
                            {t("money.cards.terms", { fee: formatMoney(o.product.monthly_fee, rep.currency), cap: formatMoney(o.product.monthly_cap, rep.currency) })}
                            {Number(o.product.min_turnover ?? "0") > 0 ? ` ${t("money.cards.min_turnover", { amount: formatMoney(o.product.min_turnover ?? "0", rep.currency) })}` : ""}
                          </p>
                          <div className="offer__row">
                            <button type="button" className={isBest ? "button button--primary" : "button button--secondary"} onClick={() => ask(t("money.cards.order_phrase", { card: o.product.title.replace(/^.*«(.+)».*$/, "$1") }))}>
                              {t("money.cards.order")}
                            </button>
                            {narrow ? (
                              <button type="button" className="button button--text" onClick={() => setOpen(open === o.product.id ? null : o.product.id)}>
                                {t("v6.offer_more")}
                              </button>
                            ) : null}
                            <OfferDetails narrow={narrow} open={open === o.product.id} title={o.product.title} onClose={() => setOpen(null)}>
                              <dl className="offer__facts">
                                <div>
                                  <dt>{t("money.cards.cashback", { months: String(rep.months) })}</dt>
                                  <dd className="num">{formatMoney(o.cashback, rep.currency)}</dd>
                                </div>
                                <div>
                                  <dt>{t("money.cards.fee", { months: String(rep.months) })}</dt>
                                  <dd className="num">{formatMoney(o.fee, rep.currency)}</dd>
                                </div>
                              </dl>
                              <table className="table table--compact">
                                <thead>
                                  <tr>
                                    <th scope="col">{t("money.table.category")}</th>
                                    <th scope="col" className="amount-col">{t("money.cards.col_spend")}</th>
                                    <th scope="col" className="amount-col">{t("money.cards.col_rate")}</th>
                                    <th scope="col" className="amount-col">{t("money.cards.col_cashback")}</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {(o.lines ?? []).map((line) => (
                                    <tr key={line.key}>
                                      <th scope="row">{categoryLabel(categoryKey(line.key))}</th>
                                      <td className="amount-col num">{formatMoney(line.spend)}</td>
                                      <td className="amount-col num">{pct(line.rate)} %</td>
                                      <td className="amount-col num">{formatMoney(line.cashback)}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                              {o.capped_months ? <p className="offer__note">{t("money.cards.capped", { count: String(o.capped_months) })}</p> : null}
                              {o.below_turnover_months ? <p className="offer__note">{t("money.cards.below_turnover", { count: String(o.below_turnover_months) })}</p> : null}
                            </OfferDetails>
                          </div>
                        </section>
                      </li>
                    );
                  })}
                </ul>
                <p className="page__note">{t("money.cards.sign_note")}</p>
              </>
            );
          }}
        </Loaded>
    </Outer>
  );
}

function PageOuter({ children }: { children: ReactNode }) {
  return (
    <div className="page">
      <main className="page__main page__main--wide">{children}</main>
    </div>
  );
}

function EmbeddedOuter({ children }: { children: ReactNode }) {
  return <section className="products__compare">{children}</section>;
}

/** Условия и расчёт по карте: на компьютере раскрываются на месте, на телефоне — листом снизу. */
function OfferDetails({ narrow, open, title, onClose, children }: { narrow: boolean; open: boolean; title: string; onClose: () => void; children: ReactNode }) {
  if (!narrow) {
    return (
      <details className="offer__details">
        <summary>{t("money.cards.details")}</summary>
        {children}
      </details>
    );
  }
  return open ? (
    <Sheet title={title} onClose={onClose}>
      <div className="offer__details">{children}</div>
    </Sheet>
  ) : null;
}
