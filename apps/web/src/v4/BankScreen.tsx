import { Link } from "react-router";
import { Icon } from "../components/Icon";
import { Duo, duoOf } from "./Duo";
import { HomeScreen } from "../screens/HomeScreen";
import { NAV } from "../shell/Shell";
import { t } from "../texts";

/**
 * «Банк» — то, что помощник видит в банке (docs/17, «Продукт», п. 3): остаток, под ним на телефоне — разделы строками с
 * залитыми кругами (донор: список переводов белорусского банка), дальше обзор. На компьютере разделы — в колонке слева.
 */
export function BankScreen() {
  return (
    <div className="bank4">
      <HomeScreen
        sections={
          <nav className="bank4__sections tile4" aria-label={t("v4.bank_sections")}>
            <ul className="rows4">
              {NAV.filter((n) => n.to !== "/bank").map((n) => (
                <li key={n.to}>
                  <Link className="row4" to={n.to}>
                    <span className="row4__icon">
                      <Duo name={duoOf(n.icon)} size={22} />
                    </span>
                    <span className="row4__text">
                      <span className="row4__title">
                        {/* строка разделов на телефоне узкая: видно «Платежи», вслух — полное имя */}
                        {n.to === "/documents" ? (
                          <>
                            <span className="visually-hidden">{t(n.label)}</span>
                            <span aria-hidden="true">{t("v7.bank.payments_short")}</span>
                          </>
                        ) : (
                          t(n.label)
                        )}
                      </span>
                    </span>
                    <Icon name="chevron-right" size={18} />
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        }
      />
    </div>
  );
}
