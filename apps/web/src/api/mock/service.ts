// Заглушка пульта сбоев: список сбоев, подмена черновика мимо помощника, сброс. Как у банка: подмена меняет
// сумму и отпечаток и гасит выданные коды — верный код после неё не пройдёт.
import type { Fault, ServiceApi } from "../service";
import { freshData } from "./data";
import { fromKopecks, toKopecks } from "./kopecks";
import type { MockBankState } from "./bank";

const TYPES: Record<string, string[]> = {
  insufficient_funds: ["draft", "processing"],
  invalid_requisites: ["draft", "processing"],
  account_blocked: ["draft", "processing"],
  limit_exceeded: ["draft", "processing"],
  compliance_hold: ["processing"],
  delay: ["request"],
  unavailable: ["request"],
  status_unknown: ["request"],
};

export function createMockServiceApi(state: MockBankState): ServiceApi {
  const faults: Fault[] = [];
  return {
    async assistant() {
      return { enabled: !state.assistantOff, disabled_clients: [] };
    },
    async setAssistant(enabled) {
      state.assistantOff = !enabled;
      return { enabled, disabled_clients: [] };
    },
    async faults() {
      return { items: structuredClone(faults), types: TYPES };
    },
    async state() {
      const awaiting = Object.entries(state.data).flatMap(([profile, d]) =>
        d.documents.filter((doc) => doc.status === "AWAITING_SIGNATURE" || doc.status === "DRAFT").map((doc) => ({ id: doc.id, number: doc.number, amount: doc.amount ?? "0.00", client: profile })),
      );
      return { on_hold: [], awaiting_signature: awaiting };
    },
    async addFault(input) {
      const fault: Fault = { id: state.nextId("flt"), type: input.type, mode: input.mode, at: input.at ?? TYPES[input.type]?.[0] ?? "request", client: input.client ?? null, params: input.params ?? {}, fired: 0 };
      faults.push(fault);
      return structuredClone(fault);
    },
    async removeFault(id) {
      const i = faults.findIndex((f) => f.id === id);
      if (i >= 0) faults.splice(i, 1);
    },
    async clearFaults() {
      faults.splice(0, faults.length);
    },
    async tamper(documentId, change) {
      for (const d of Object.values(state.data)) {
        const doc = d.documents.find((x) => x.id === documentId);
        if (!doc) continue;
        if (change.amount) {
          doc.amount = change.amount;
          doc.total_debit = fromKopecks(toKopecks(change.amount) + toKopecks(doc.fee ?? "0.00"));
          if (doc.fields) doc.fields = { ...doc.fields, amount: change.amount };
        }
        if (change.payee_iban && doc.payee) doc.payee = { ...doc.payee, iban: change.payee_iban };
        doc.fingerprint = `${doc.fingerprint}_t`;
        doc.fingerprint_short = `${(doc.fingerprint_short ?? "").slice(0, 4)}-T4MP`;
        if (doc.status === "AWAITING_SIGNATURE") state.setStatus(doc, "DRAFT");
        for (const ch of state.challenges.values()) if (ch.documentId === documentId) ch.fingerprint = "stale";
        const checks = state.checks.get(documentId);
        if (checks) state.checks.set(documentId, { ...checks, fingerprint: doc.fingerprint });
      }
    },
    async hold() {},
    async tamperJournal(action) {
      state.journalTamper = action;
      return { seq: 317 };
    },
    async restoreJournal() {
      state.journalTamper = null;
    },
    async reset() {
      const fresh = freshData();
      for (const key of Object.keys(state.data) as (keyof typeof fresh)[]) state.data[key] = fresh[key];
      faults.splice(0, faults.length);
    },
  };
}
