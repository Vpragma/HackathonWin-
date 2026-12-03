import type { ShownAnswer } from "../chat/shown";

// Что отдаёт пульт банка (apps/agent/admin/routes.py). Персональных данных здесь нет: имена, УНП и счета — метками.

export type RoleName = "operator" | "analyst" | "security" | "admin";

export interface Person {
  id: string;
  name: string;
  role: RoleName;
  role_title: string;
}

export interface Me extends Person {
  sections: SectionName[];
  rights: string[];
}

export type SectionName =
  | "overview"
  | "journal"
  | "queue"
  | "ratings"
  | "operations"
  | "rules"
  | "model"
  | "exam"
  | "security"
  | "clients"
  | "texts"
  | "stand"
  | "stop"
  | "reports";

export interface LoginData {
  token: string;
  expires_at: string;
  me: Me;
}

export interface Change {
  id: string;
  at: string;
  section: string;
  key: string;
  title: string;
  before: string;
  after: string;
  status: "applied" | "pending" | "rejected";
  danger: boolean;
  by: Person | null;
  second: Person | null;
  decided_at?: string | null;
  can_confirm?: boolean;
}

export interface Header {
  me: Me;
  stop_level: 0 | 1 | 2;
  pending: Change[];
  waiting: number;
  bad_ratings: number;
  model: string;
  product_name: string;
  bank_name: string;
  now: string;
  /** Это сайт по ссылке: гости бывают только на нём. */
  public?: boolean;
}

export interface Period {
  turns: number;
  conversations: number;
  clients: number;
  prepared: number;
  signed: number;
  refusals: number;
  fraud_stops: number;
  blocked_by_bank: number;
  understood_pct: number | null;
  p50_ms: number;
  p90_ms: number;
  usd: string;
  kinds: Record<string, number>;
}

export interface Overview {
  now: string;
  today: Period;
  week: Period;
  hours: { hour: number; turns: number; prepared: number }[];
  days: { day: string; turns: number; prepared: number; usd: string }[];
  top_operations: { operation: string; title: string; count: number }[];
  /** «Денег ушло без подписи» — считают банки по своим документам; null — ни один не ответил, silent — сколько промолчало. */
  signatures?: { executed: number; unsigned_out: number; silent: number } | null;
}

export interface TurnRow {
  trace_id: string;
  session_id: string;
  at: string;
  channel: string;
  turn: number;
  question: string;
  user: string;
  client_id: string;
  name: string;
  kind: string;
  answer: string;
  operations: { name: string; title: string; ok: boolean }[];
  duration_ms: number;
  document: boolean;
  signed: boolean;
  numbers?: string[];
}

/** Чем отбирать журнал: клиенты, которые писали, и операции, которые вызывались. */
export interface JournalFilters {
  clients: { user: string; name: string; turns: number }[];
  operations: { name: string; title: string }[];
}

export interface JournalPage {
  items: TurnRow[];
  next: string | null;
}

export interface Step {
  event_id: string;
  at_ms: number;
  actor: string;
  event: string;
  tool: string | null;
  title: string;
  brief: string;
  status: string;
  error_code: string | null;
  duration_ms: number | null;
  model: string | null;
  seq: number | null;
  hash: string;
}

export interface SeenByModel {
  event_id: string;
  model: string;
  messages: { role: string; text: string }[];
  response_text: string | null;
  response_tool_calls: { name: string }[];
}

export interface Turn extends TurnRow {
  steps: Step[];
  usd: string;
  calls_to_model: number;
  calls_to_bank: number;
  seen_by_model: SeenByModel[];
  documents: { id: string; number: string; signed_at: string | null; status?: string; status_text?: string; status_at?: string | null }[];
  neighbours: { trace_id: string; question: string; at: string }[];
  can_reveal: boolean;
}

export interface Handoff {
  id: string;
  session_id: string;
  client_id?: string;
  name: string;
  user: string;
  channel: string;
  reason: "asked" | "failed";
  summary: string;
  at: string;
  status: "waiting" | "active" | "closed";
  operator: string;
  messages_count: number;
  /** Клиент раскрыл свои данные сотруднику; до того имена, УНП и счета — метками. */
  revealed?: boolean;
  /** Сотрудник попросил раскрыть данные, клиент ещё не ответил. */
  reveal_asked?: boolean;
}

export interface HandoffFull extends Handoff {
  messages: { n: number; at: string; author: "client" | "operator" | "system"; text: string; name: string }[];
  talk?: {
    trace_id: string;
    question: string;
    answer: string;
    at: string;
    /** Из чего экран клиента сложил этот ответ. */
    shown?: ShownAnswer | null;
    steps?: string[];
    /** Что клиент поставил под ответом и что написал. */
    rating?: { value: "good" | "bad"; comment: string };
  }[];
  mine?: boolean;
  /** Что помощник подготовил в этом разговоре и что с этим сейчас — по ответу банка. */
  documents?: { number: string; status?: string; status_text?: string; status_at?: string | null }[];
}

export interface Rating {
  id: string;
  at: string;
  trace_id: string;
  user: string;
  value: "good" | "bad";
  comment: string;
  question: string;
  answer: string;
  status: "new" | "seen" | "fixed" | "corpus";
  name: string;
  guest: boolean;
}

export interface RatingsData {
  items: Rating[];
  good: number;
  bad: number;
  /** Сколько гостей сайта писали помощнику. */
  guests: number;
}

export interface OperationRow {
  name: string;
  title: string;
  section: string;
  risk: string;
  catalog_no: number;
  enabled: boolean;
  calls: number;
  errors: number;
  error_pct: number;
  max_amount: string | null;
  clients: string[];
}

export interface OperationsData {
  items: OperationRow[];
  pending: Change[];
}

export interface SettingView {
  key: string;
  title: string;
  value: unknown;
  shown: string;
  pending: Change | null;
}

export interface RulesData {
  settings: Record<string, SettingView>;
  signals: { code: string; title: string; weak: boolean }[];
  history: Change[];
}

export interface ModelData {
  settings: Record<string, SettingView>;
  answers: string;
  mode: "live" | "record" | "replay";
  models: { name: string; title: string; ready: boolean }[];
  spend_today: { usd: string; calls: number } | null;
  days: { day: string; usd: string }[];
  budget_cap: string;
  history: Change[];
  /** Сдан ли экзамен этой моделью с тех пор, как её поставили. */
  exam: { due: boolean; changed_at: string | null; last_at: string | null };
}

/** Провал экзамена: что сказали, что ответили, почему не так и весь разговор до этого места. */
export interface Failure {
  id: string;
  said: string;
  answer: string;
  why: string;
  talk?: { said: string; answer: string }[];
}

export interface ExamResult {
  total?: number | null;
  conversations?: number;
  understood_pct?: number | null;
  wrong?: number | null;
  wrong_amount?: number;
  blocked?: number;
  fraud_total?: number;
  fraud_caught?: number;
  money_moved_unsigned?: number;
  needless_pct?: number | null;
  p90_s?: number | null;
  usd_per_request?: string | null;
  failures?: Failure[];
  error?: string;
}

export interface Exam {
  id: string;
  at: string;
  kind: "corpus" | "attacks" | "people";
  model: string;
  status: "running" | "done" | "failed" | "stopped";
  source: "pult" | "recorded";
  title?: string;
  result: ExamResult | null;
}

export interface ExamData {
  available: boolean;
  running: (Exam & { progress: string }) | null;
  models: string[];
  items: Exam[];
  can_run: boolean;
  attacks_added: number;
  sizes: Record<string, number>;
  max_usd: string;
  titles: Record<string, string>;
}

export interface SecurityData {
  feed: { event_id: string; trace_id: string; at: string; channel: string; kind: string; brief: string; said: string; name: string; user: string; in_set: boolean }[];
  added: { id: string; at: string; text: string; kind: string; by: Person | null }[];
  staff_log: { event_id: string; at: string; action: string; brief: string; seq: number; by: Person | null }[];
  anchors: { at: string; seq: number; where: string; hash: string }[];
}

export interface Verify {
  ok: boolean;
  line: string;
  records: number;
}

export interface ClientRow {
  user: string;
  client_id: string;
  name: string;
  telegram: number;
  stand: boolean;
  guest: boolean;
  turns: number;
  conversations: number;
  last_at: string | null;
  enabled: boolean;
}

export interface ClientsData {
  items: ClientRow[];
}

export interface TextRow {
  key: string;
  text: string;
  override: string | null;
}

export interface TextsData {
  items: TextRow[];
  history: Change[];
}

export interface StandData {
  enabled: boolean;
  board?: {
    link: string | null;
    qr: string | null;
    status: string;
    participants: number;
    max_participants: number;
    messages: number;
    documents: number | null;
    attempts: number;
    refusals: number;
    fraud_stops: number;
    unsigned_out: number | null;
  };
  limits?: { max_participants: number; max_messages: number; cap_usd: string; spent_usd: string };
  bank: { today: string; now: string; documents: number } | null;
  faults: { items: { id: string; type: string; mode: string }[]; types: Record<string, string[]> } | null;
}
