import type { DocStatus } from "../contracts/bank";
import { tAgent } from "../texts";

/** Статус документа: слово всегда, цвет — второй признак (data-status из контракта, тон ставит base.css). */
export function StatusBadge({ status }: { status: DocStatus }) {
  return (
    <span className="status-badge" data-status={status}>
      {tAgent(`doc_status.${status}.label`)}
    </span>
  );
}
