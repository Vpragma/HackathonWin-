import { hasFeature } from "../bankCaps";
import { BankText } from "../components/BankText";
import type { Card } from "../contracts/bank_wave2";
import type { CardProduct, TariffPlanInfo } from "../contracts/bank_money";
import { categoryKey, categoryLabel } from "../format/category";
import { formatMoney } from "../format/money";
import { Loaded } from "../money/parts";
import { useLoad } from "../money/useLoad";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";
import { BramaMark } from "./BramaMark";
import { Block, Page } from "./parts";
import { useBankCaps } from "./useBankCaps";

const pct = (value: string): string => value.replace(/\.0+$/, "").replace(".", ",");
const isZero = (amount: string): boolean => /^0+(\.0+)?$/.test(amount);
/** «Карта «Кошель»» → «Кошель»: имя без рода — в просьбе помощнику и в заголовке. */
export const shortName = (title: string): string => title.replace(/^.*«(.+)».*$/u, "$1");

/**
 * «Карты и пакеты» второго банка: моя карта, каталог карт строками «за что и сколько возвращает», три пакета услуг
 * рядом. Чего у банка нет (депозиты, кредит, валюта), того нет и здесь: блоки — по возможностям банка.
 */
export function CardsScreen() {
  const caps = useBankCaps();
  const cards = hasFeature(caps, "cards");
  const plans = hasFeature(caps, "tariff_plans");
  return (
    <Page title={t("bankb.nav.cards")}>
      {cards ? <MyCards /> : null}
      {plans ? <Plans /> : null}
      {cards ? <Catalog /> : null}
    </Page>
  );
}

function MyCards() {
  const { refreshKey } = useShell();
  const cards = useLoad((api, token) => api.bank.listCards(token), [refreshKey]);
  return (
    <Loaded state={cards.state} reload={cards.reload}>
      {(items) => (
        <ul className="bb-mycards">
          {items.map((c) => (
            <li key={c.id} className="bb-block p7-scope">
              <MyCard card={c} />
            </li>
          ))}
        </ul>
      )}
    </Loaded>
  );
}

function MyCard({ card }: { card: Card }) {
  const { draft } = useShell();
  const currency = card.currency ?? "BYN";
  return (
    <article className="bb-mycard" aria-label={card.title}>
      <div className="bb-plastic">
        <span className="bb-plastic__gate" aria-hidden="true" />
        <span className="bb-plastic__top">
          <BankText value={shortName(card.title)} />
          <BramaMark size={28} />
        </span>
        <span className="bb-plastic__number num">{card.masked_number}</span>
        <span className="bb-plastic__foot">
          <BankText value={card.holder ?? ""} />
          <span className="num">{card.expires}</span>
        </span>
      </div>
      <div>
        <dl className="bb-facts">
          {card.daily_limit ? (
            <div>
              <dt>{t("bankb.cards.daily_limit")}</dt>
              <dd className="num">{formatMoney(card.daily_limit, currency)}</dd>
            </div>
          ) : null}
          {card.daily_used ? (
            <div>
              <dt>{t("bankb.cards.daily_used")}</dt>
              <dd className="num">{formatMoney(card.daily_used, currency)}</dd>
            </div>
          ) : null}
          {card.status === "blocked" ? (
            <div>
              <dt>{t("bankb.cards.status")}</dt>
              <dd>{t("v2.products.blocked")}</dd>
            </div>
          ) : null}
        </dl>
        <div className="bb-card-actions">
          <button type="button" className="button button--secondary button--sm" onClick={() => draft(t("bankb.cards.limit_ask"))}>
            {t("bankb.cards.limit")}
          </button>
          {card.status === "blocked" ? null : (
            <button type="button" className="button button--secondary button--sm" onClick={() => draft(t("bankb.cards.block_ask"))}>
              {t("bankb.cards.block")}
            </button>
          )}
        </div>
      </div>
    </article>
  );
}

/** За что и сколько возвращает карта: «Топливо 4 %, транспорт 3 %», а без категорий — «1 % на всё». */
export function rateLine(product: CardProduct): string {
  const rates = Object.entries(product.rates ?? {});
  if (!rates.length) return t("bankb.cards.rate_all", { rate: pct(product.base_rate) });
  return rates
    .map(([key, rate], i) => {
      const category = categoryLabel(categoryKey(key));
      return t("bankb.cards.rate", { category: i > 0 ? category.charAt(0).toLowerCase() + category.slice(1) : category, rate: pct(rate) });
    })
    .join(", ");
}

function Catalog() {
  const { ask } = useShell();
  const products = useLoad((api, token) => api.money.cardProducts(token), []);
  return (
    <Block title={t("bankb.cards.catalog")}>
      <Loaded state={products.state} reload={products.reload}>
        {(items) => (
          <ul className="bb-catalog">
            {items.map((p) => (
              <li key={p.id} className="bb-catalog__item">
                <span className="bb-catalog__name">
                  <BankText value={shortName(p.title)} />
                </span>
                <span className="bb-catalog__rate">
                  <BankText value={rateLine(p)} />
                </span>
                <span className="bb-catalog__cap num">{t("bankb.cards.cap", { cap: formatMoney(p.monthly_cap, "BYN") })}</span>
                <span className="bb-catalog__fee num">{isZero(p.monthly_fee) ? t("bankb.cards.free") : t("bankb.cards.per_month", { amount: formatMoney(p.monthly_fee, "BYN") })}</span>
                <button type="button" className="button button--secondary button--sm" onClick={() => ask(t("money.cards.order_phrase", { card: shortName(p.title) }))}>
                  {t("money.cards.order")}
                </button>
              </li>
            ))}
          </ul>
        )}
      </Loaded>
    </Block>
  );
}

/** Комиссия пакета: готовый текст банка, а если банк берёт твёрдую сумму — она. */
export function planFee(plan: TariffPlanInfo): string {
  return plan.payment_text || formatMoney(plan.payment_fee, "BYN");
}

function Plans() {
  const { ask, refreshKey } = useShell();
  const plans = useLoad((api, token) => api.money.tariffPlans(token), [refreshKey]);
  return (
    <Block title={t("bankb.plans.title")}>
      <Loaded state={plans.state} reload={plans.reload}>
        {(items) => (
          <ul className="bb-plans">
            {items.map((p) => (
              <li key={p.id} className="bb-plan" data-current={p.current ? "true" : undefined}>
                <p className="bb-plan__name">
                  <BankText value={p.title} />
                  {p.current ? <span className="bb-plan__mark">{t("bankb.plans.current")}</span> : null}
                </p>
                <p className="bb-plan__price num">
                  {formatMoney(p.monthly_fee)}
                  <span className="bb-plan__unit">{t("bankb.plans.per_month")}</span>
                </p>
                <p className="bb-plan__fee">
                  <span className="bb-plan__label">{t("bankb.plans.payment")}</span>
                  <BankText value={planFee(p)} />
                </p>
                {p.current ? null : (
                  <button
                    type="button"
                    className="button button--secondary button--sm"
                    aria-label={t("money.savings.actions.switch_plan", { plan: p.title })}
                    onClick={() => ask(t("money.savings.phrases.switch_plan", { plan: p.title }))}
                  >
                    {t("bankb.plans.switch")}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Loaded>
    </Block>
  );
}
