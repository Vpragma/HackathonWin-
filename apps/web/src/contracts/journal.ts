// Создано tools/gen-contracts.mjs из apps/common/schemas. Руками не править: npm run gen:contracts

export type Actor = "user" | "agent" | "policy" | "bank" | "system" | "staff";
/**
 * Какой банк за адаптером: a, b, memory
 */
export type Bank = string | null;
export type Channel = "web" | "telegram" | "voice" | "mcp";
/**
 * Decimal строкой
 */
export type CostUsd = string | null;
/**
 * Документ, которого касается событие
 */
export type DocumentId = string | null;
export type DurationMs = number | null;
export type ErrorCode = string | null;
export type Event =
  | "user_message"
  | "llm_call"
  | "tool_call"
  | "bank_response"
  | "policy_check"
  | "clarification"
  | "signature_requested"
  | "signature_result"
  | "error"
  | "plan"
  | "answer"
  | "state"
  | "refusal"
  | "verification"
  | "document_status"
  | "fraud_ack"
  | "staff_action"
  | "handoff"
  | "rating";
/**
 * Сортируемый по времени идентификатор
 */
export type EventId = string;
/**
 * SHA-256 от записи в едином виде и отпечатка предыдущей
 */
export type Hash = string | null;
/**
 * Обезличен
 */
export type Input = {
  [k: string]: unknown;
} | null;
/**
 * Для llm_call: claude-haiku-5-5, stub-rules…
 */
export type Model = string | null;
/**
 * bank_response → его tool_call
 */
export type ParentId = string | null;
/**
 * Отпечаток предыдущей записи
 */
export type PrevHash = string | null;
/**
 * Обезличен
 */
export type ResultBrief = string | null;
/**
 * Порядковый номер записи в журнале
 */
export type Seq = number | null;
export type SessionId = string;
export type Status = "ok" | "warning" | "error" | "skipped";
/**
 * s3
 */
export type Step = string | null;
export type TokensIn = number | null;
export type TokensOut = number | null;
/**
 * Операция реестра или метод шлюза
 */
export type Tool = string | null;
export type TraceId = string;
export type Ts = string;
export type Turn = number;
/**
 * Метка пользователя, не имя: user_1
 */
export type User = string;

/**
 * Версия контрактов 2.0. Источник — apps/common/journal.py
 */
/**
 * This interface was referenced by `JournalRoot`'s JSON-Schema
 * via the `definition` "JournalEvent".
 */
export interface JournalEvent {
  actor: Actor;
  bank?: Bank;
  channel?: Channel;
  cost_usd?: CostUsd;
  document_id?: DocumentId;
  duration_ms?: DurationMs;
  error_code?: ErrorCode;
  event: Event;
  event_id: EventId;
  hash?: Hash;
  input?: Input;
  model?: Model;
  parent_id?: ParentId;
  prev_hash?: PrevHash;
  result_brief?: ResultBrief;
  seq?: Seq;
  session_id: SessionId;
  status?: Status;
  step?: Step;
  tokens_in?: TokensIn;
  tokens_out?: TokensOut;
  tool?: Tool;
  trace_id: TraceId;
  ts: Ts;
  turn?: Turn;
  user: User;
}
