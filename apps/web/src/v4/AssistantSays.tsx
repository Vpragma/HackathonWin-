import type { ReactNode } from "react";
import { bankName } from "../bankChoice";
import { config } from "../config";
import { t } from "../texts";
import { AssistantMark } from "./Brand";

/**
 * Голос помощника на экране (круг 4 проверки вида: «на каждом экране первой ставить его фразу: вывод, совет или что
 * уже сделано; данные банка — как его источники»). Кто говорит — знак, имя и к какому банку подключён; дальше одна-две
 * фразы о том, что он видит, и действия. Числа во фразах — из данных банка на этом же экране.
 */
export function AssistantSays({ children, actions, label }: { children: ReactNode; actions?: ReactNode; label?: string }) {
  return (
    <section className="says" aria-label={label ?? t("v4.says_label")}>
      <p className="says__who">
        <AssistantMark size={18} />
        <span className="says__name">{config.productName}</span>
        <span className="says__status">{t("v4.says_status", { bank: bankDative(bankName()) })}</span>
      </p>
      <div className="says__text">{children}</div>
      {actions ? <div className="says__actions">{actions}</div> : null}
    </section>
  );
}

/** «Банк Вежа» → «Банку Вежа»: «подключён к Банку Вежа». Название без слова «Банк» в начале — как есть. */
export function bankDative(name: string): string {
  return name.replace(/^Банк /u, "Банку ");
}
