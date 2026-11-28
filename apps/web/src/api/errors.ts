import type { BankErrorBody } from "../contracts/bank";

/** Ошибка API в одной форме для банка и помощника: {"error": {code, message, field, details}}. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly field: string | null;
  readonly details: Record<string, unknown>;

  constructor(status: number, body: Partial<BankErrorBody> | null, fallbackMessage = "") {
    super(body?.message ?? fallbackMessage ?? "");
    this.name = "ApiError";
    this.status = status;
    this.code = String(body?.code ?? (status === 0 ? "NETWORK" : status === 401 ? "UNAUTHORIZED" : "INTERNAL"));
    this.field = (body?.field as string | null | undefined) ?? null;
    this.details = (body?.details as Record<string, unknown> | undefined) ?? {};
  }

  /**
   * Пропуск больше не действует: банк отвечает ACCESS_DENIED (403) на неверный или истёкший пропуск,
   * помощник — UNAUTHORIZED. В обоих случаях человек входит в банк заново.
   */
  get isUnauthorized(): boolean {
    return this.status === 401 || this.code === "UNAUTHORIZED" || this.code === "ACCESS_DENIED";
  }

  get isNetwork(): boolean {
    return this.status === 0;
  }
}
