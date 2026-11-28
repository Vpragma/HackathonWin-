import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../api";
import type { Document, Transaction } from "../contracts/bank";
import type { AccountWithBalance } from "../components/AccountsPanel";
import { useSession } from "../session/SessionProvider";

export interface BankOverview {
  accounts: AccountWithBalance[];
  transactions: Transaction[];
  documents: Document[];
}

export type OverviewState =
  | { status: "loading" }
  | { status: "error"; error: ApiError | Error }
  | { status: "ready"; data: BankOverview };

/** Данные главного экрана: всё — у банка, независимые чтения идут параллельно. */
export function useBankOverview(refreshKey = 0): { state: OverviewState; reload: () => void } {
  const { api, session, expire } = useSession();
  const [state, setState] = useState<OverviewState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!session) return;
    const token = session.access_token;
    let cancelled = false;

    (async () => {
      const [accounts, documents] = await Promise.all([api.bank.listAccounts(token), api.bank.listDocuments(token, 20)]);
      const main = accounts.find((a) => a.is_default) ?? accounts[0];
      const [balances, transactions] = await Promise.all([
        // Банк кладёт остаток прямо в список счетов; если не положил — спрашиваем отдельно.
        Promise.all(accounts.map((a) => (a.balance ? a.balance : api.bank.getBalance(token, a.id).catch(() => null)))),
        main ? api.bank.listTransactions(token, main.id, 20) : Promise.resolve([]),
      ]);
      return {
        accounts: accounts.map((account, i) => ({ account, balance: balances[i] ?? null })),
        transactions,
        documents,
      };
    })().then(
      (data) => {
        if (!cancelled) setState({ status: "ready", data });
      },
      (error: unknown) => {
        if (cancelled) return;
        if (error instanceof ApiError && error.isUnauthorized) {
          expire();
          return;
        }
        setState({ status: "error", error: error instanceof Error ? error : new Error(String(error)) });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [api, session, expire, attempt, refreshKey]);

  const reload = useCallback(() => {
    setState({ status: "loading" });
    setAttempt((n) => n + 1);
  }, []);
  return { state, reload };
}
