import type { ReactNode } from "react";
import { bankDative, bankName } from "../bankChoice";
import { t } from "../texts";
import { AssistantMark } from "./Brand";
import { assistantName, useFace } from "./face";

/**
 * Голос помощника на экране (круг 4 проверки вида: «на каждом экране первой ставить его фразу: вывод, совет или что
 * уже сделано; данные банка — как его источники»). Кто говорит — знак и имя его лица; дальше одна-две фразы о том, что он
 * видит, и действия. Это речь, а не плитка: вида карточки у неё нет (12.16). Числа во фразах — из данных этого экрана.
 */
export function AssistantSays({ children, actions, label, status = true }: { children: ReactNode; actions?: ReactNode; label?: string; status?: boolean }) {
  const face = useFace();
  return (
    <section className="says" aria-label={label ?? t("v4.says_label")}>
      <AssistantMark size={40} />
      <div className="says__body">
        {/* имя — для чтения с экрана: на виду его говорят знак и шапка (12.15: без повторов) */}
        <p className="visually-hidden">
          <span className="says__name">{assistantName(face.id)}</span>
          {status ? <span className="says__status">{t("v4.says_status", { bank: bankDative(bankName()) })}</span> : null}
        </p>
        <div className="says__text">{children}</div>
      </div>
      {actions ? <div className="says__actions">{actions}</div> : null}
    </section>
  );
}
