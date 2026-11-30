// Договор work/helpers/bank-b-contract.md, разделы 6–7: запросы и ответы банка по ходу и «сколько написано для банка Б».
import type { BankId } from "../bankChoice";

export interface WireExchange {
  n: number;
  at: string;
  ms: number;
  operation: string;
  method: string;
  path: string;
  query: Record<string, unknown>;
  request: unknown;
  status: number;
  response: unknown;
  truncated: boolean;
}

export interface Wire {
  trace_id: string;
  bank: BankId;
  bank_name: string;
  api: string;
  exchanges: WireExchange[];
  /** Сколько обменов хода не поместилось. */
  dropped: number;
}

export interface BanksReport {
  adapter: { lines: number; files: number; items: { path: string; lines: number }[] };
  core: { changed_lines: number; mentions: number; files: number; dirs: string[] };
  banks: { id: BankId; name: string; api: string }[];
  format: { what: string; a: string; b: string }[];
}
