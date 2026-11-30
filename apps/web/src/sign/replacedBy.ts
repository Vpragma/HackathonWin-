// Чем заменён отменённый документ (круг 2, п. 15). Поправка («нет, 120») — это два шага одного ответа помощника: отмена
// прежнего черновика и новый черновик. Номер прежнего назван в шаге отмены, номер нового — в карточке того же ответа:
// ничего не угадываем. Отменили просто так или другим разговором — замены нет.
import type { ChatTurn } from "../chat/useChat";
import type { Document } from "../contracts/bank";

const escape = (text: string): string => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** «Отменил черновик № 167» — об этом ли документе шаг: номер целиком, «№ 16» в «№ 167» не считается. */
function names(brief: string, number: string): boolean {
  return new RegExp(`№\\s*${escape(number)}(?![0-9A-Za-zА-Яа-яЁё])`, "u").test(brief);
}

/** Номер документа, которым помощник заменил этот, или null. */
export function replacedBy(turns: readonly ChatTurn[], doc: Pick<Document, "id" | "number">): string | null {
  for (const turn of turns) {
    const next = turn.answer?.pending_action;
    if (!next || next.document_id === doc.id) continue;
    const steps = turn.answer?.steps?.length ? turn.answer.steps : turn.steps;
    if (steps.some((s) => s.operation === "cancel_document" && (s.status ?? "ok") === "ok" && names(s.brief, doc.number))) return next.document_number;
  }
  return null;
}
