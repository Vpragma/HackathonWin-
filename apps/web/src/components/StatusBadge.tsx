import type { DocStatus } from "../contracts/bank";
import { tAgent } from "../texts";

/** Значения data-status, на которые рассчитаны стили дизайнера (work/DESIGN.md, раздел 5). */
export const STATUS_ATTR: Record<DocStatus, string> = {
  DRAFT: "draft",
  AWAITING_SIGNATURE: "awaiting",
  SIGNED: "signed",
  ACCEPTED: "accepted",
  EXECUTED: "executed",
  REJECTED: "rejected",
  CANCELLED: "cancelled",
  EXPIRED: "expired",
};

export function StatusBadge({ status }: { status: DocStatus }) {
  return (
    <span className="status-badge" data-status={STATUS_ATTR[status]}>
      {tAgent(`doc_status.${status}.label`)}
    </span>
  );
}
