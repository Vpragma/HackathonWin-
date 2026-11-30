// Каким словом назвать документ (круг живых проверяющих, А4): заявка — заявкой, справка — справкой, инструкция —
// инструкцией. Слова и их формы — раздел doc_words в texts/agent.ru.json: тем же разделом говорит и помощник.
import type { Document } from "../contracts/bank";
import { agentKeys, hasAgentText, tAgent, type AgentTextKey } from "../texts";

type Named = Pick<Document, "type"> & { title?: string | null; details?: unknown };

const FORMS = ["nom", "gen", "dat", "acc"] as const;
type Gender = "m" | "f" | "n";
type Agree = "unsigned" | "signed" | "sent" | "cancelled" | "rejected" | "replaced";

function entry(doc: Named): string {
  const title = (doc.title ?? "").toLowerCase();
  const own = agentKeys("doc_words.own").find((piece) => title.includes(piece));
  if (own) return tAgent(`doc_words.own.${own}` as AgentTextKey);
  const details = doc.details !== null && typeof doc.details === "object" ? (doc.details as Record<string, unknown>) : {};
  const raw = doc.type === "request" && typeof details.kind === "string" ? details.kind : "";
  const kind = raw.startsWith("certificate") ? "certificate" : raw;
  const asked: string = `doc_words.forms.request_${kind}`;
  if (kind && hasAgentText(asked)) return tAgent(asked);
  const action: string = `doc_words.forms.card_action_${doc.type === "card_action" ? String(details.action ?? "") : ""}`;
  if (hasAgentText(action)) return tAgent(action);
  const key: string = `doc_words.forms.${doc.type ?? "other"}`;
  return tAgent(hasAgentText(key) ? key : "doc_words.forms.other");
}

export interface DocWord {
  nom: string;
  gen: string;
  dat: string;
  acc: string;
  ins: string;
  gender: Gender;
  /** «Заявка» — с заглавной, для начала фразы. */
  cap: string;
}

const capital = (word: string): string => word.charAt(0).toUpperCase() + word.slice(1);

/** «заявка», «заявки», «заявке», «заявку», «заявкой»: вид документа словом, во всех формах. */
export function docWord(doc: Named): DocWord {
  const parts = entry(doc).split("|");
  const [nom, gen, dat, acc] = FORMS.map((_, i) => parts[i] ?? parts[0]);
  return { nom, gen, dat, acc, ins: parts[5] ?? nom, gender: (parts[4] as Gender) ?? "m", cap: capital(nom) };
}

/** «не подписана», «передано»: слово, согласованное с родом документа. */
export function agree(doc: Named, word: Agree): string {
  return tAgent(`doc_words.agree.${word}.${docWord(doc).gender}`);
}

/** Подстановки для текстов экрана. */
export function docValues(doc: Named): Record<string, string> {
  const w = docWord(doc);
  return {
    doc: w.nom,
    doc_cap: w.cap,
    doc_gen: w.gen,
    doc_dat: w.dat,
    doc_acc: w.acc,
    doc_ins: w.ins,
    unsigned: agree(doc, "unsigned"),
    signed: agree(doc, "signed"),
    sent: agree(doc, "sent"),
    cancelled: agree(doc, "cancelled"),
    rejected: agree(doc, "rejected"),
    replaced_cap: capital(agree(doc, "replaced")),
  };
}
