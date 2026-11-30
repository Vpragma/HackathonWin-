import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../api/errors";
import type { BankId } from "../bankChoice";
import type { BankCapabilities } from "../bankCaps";
import type { AgentResponse } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { t } from "../texts";
import type { Mode, Side, TwoBanksClient } from "./client";
import type { BanksReport, Wire } from "./types";

export const BANKS: readonly BankId[] = ["a", "b"];

export type SideState =
  | { phase: "idle" }
  | { phase: "busy"; step: string }
  | { phase: "error"; text: string }
  | { phase: "done"; answer: AgentResponse; doc: Document | null; wire: Wire | null };

type ByBank<T> = Record<BankId, T>;

const each = <T,>(value: T): ByBank<T> => ({ a: value, b: value });

/** Что сказать человеку: текст банка и сервера на экран не идёт, только текст из texts/ по виду сбоя. */
export function failureText(err: unknown, mode: Mode): string {
  if (err instanceof ApiError) {
    if (err.isUnauthorized) return t("twobanks.errors.expired");
    if (err.code === "GUESTS_FULL") return t("twobanks.errors.guests_full");
    if (err.status === 429) return t("twobanks.errors.too_often");
    if (err.status === 404 && mode === "public") return t("twobanks.errors.closed");
  }
  return t("twobanks.errors.silent");
}

/**
 * Ход экрана «Два банка»: вход в оба банка, одна фраза — в оба, у каждого свой ответ, документ и обмены с банком.
 * Пропуска — в ref этой страницы и больше нигде; закрыли экран — вышли из обоих банков, черновики отменены.
 */
export function useTwoBanks(client: TwoBanksClient) {
  const [sides, setSides] = useState<ByBank<Side | null>>(each(null));
  const [state, setState] = useState<ByBank<SideState>>(each<SideState>({ phase: "idle" }));
  const [caps, setCaps] = useState<ByBank<BankCapabilities | null>>(each(null));
  const [report, setReport] = useState<BanksReport | null>(null);
  const [asked, setAsked] = useState("");
  const [busy, setBusy] = useState(false);
  const [lost, setLost] = useState(false);
  const inside = useRef<ByBank<Side | null>>(each(null));
  const entering = useRef<ByBank<Promise<Side> | null>>(each(null));
  const drafts = useRef<ByBank<string | null>>(each(null));
  const mode = useRef<Mode | null>(null);
  const running = useRef(false);
  const alive = useRef(true);
  const jobs = useRef(new Map<string, Promise<boolean>>());

  const put = useCallback((bank: BankId, value: SideState) => {
    if (alive.current) setState((prev) => ({ ...prev, [bank]: value }));
  }, []);

  /** Пришедшее не спрашивается снова; не пришло (служба ещё поднимается) — спросим при следующем случае. */
  const once = useCallback(<T,>(key: string, load: () => Promise<T | null>, keep: (value: T) => void): Promise<boolean> => {
    const known = jobs.current.get(key);
    if (known) return known;
    const job = load()
      .catch(() => null)
      .then((value) => {
        if (value === null) jobs.current.delete(key);
        else if (alive.current) keep(value);
        return value !== null;
      });
    jobs.current.set(key, job);
    return job;
  }, []);

  /** Отчёт помощника (строка итога, один на оба входа) и возможности банка (таблица отличий); ответ — пришли ли они. */
  const complete = useCallback(
    (side: Side): Promise<boolean> => {
      void once("report", () => client.report(side), setReport);
      return once(side.bank, () => client.capabilities(side), (value) => setCaps((prev) => ({ ...prev, [side.bank]: value })));
    },
    [client, once],
  );

  const login = useCallback(
    async (bank: BankId): Promise<Side> => {
      mode.current ??= await client.mode();
      const side = await client.enter(bank, mode.current);
      if (!alive.current) {
        client.leave(side, null); // пока входили, экран закрыли
        return side;
      }
      inside.current[bank] = side;
      setSides((prev) => ({ ...prev, [bank]: side }));
      void complete(side);
      return side;
    },
    [client, complete],
  );

  /** Вход в банк, если ещё не вошли; фраза и таблица отличий вместе — всё равно один вход. */
  const enter = useCallback(
    (bank: BankId): Promise<Side> => {
      const known = inside.current[bank];
      if (known) return Promise.resolve(known);
      const started = (entering.current[bank] ??= login(bank).finally(() => {
        entering.current[bank] = null;
      }));
      return started;
    },
    [login],
  );

  const failed = useCallback(
    (bank: BankId, err: unknown) => {
      if (err instanceof ApiError && err.isUnauthorized) inside.current[bank] = null;
      put(bank, { phase: "error", text: failureText(err, mode.current ?? "home") });
    },
    [put],
  );

  /** Прошлый черновик этого экрана отменяется: повтор фразы на репетиции не выглядит двойной оплатой. */
  const tidy = useCallback(
    async (side: Side) => {
      const id = drafts.current[side.bank];
      drafts.current[side.bank] = null;
      if (id) await client.cancel(side, id).catch(() => undefined);
    },
    [client],
  );

  const askOne = useCallback(
    async (bank: BankId, text: string) => {
      put(bank, { phase: "busy", step: "" });
      try {
        const side = await enter(bank);
        await tidy(side);
        const answer = await client.ask(side, text, (step) => put(bank, { phase: "busy", step }));
        const id = answer.pending_action?.document_id ?? null;
        drafts.current[bank] = id;
        const [doc, wire] = await Promise.all([
          id ? client.document(side, id).catch(() => null) : Promise.resolve(null),
          client.wire(side, answer.trace_id).catch(() => null),
        ]);
        put(bank, { phase: "done", answer, doc, wire });
        void complete(side);
      } catch (err) {
        failed(bank, err);
      }
    },
    [client, complete, enter, failed, put, tidy],
  );

  /** Одна и та же фраза — в оба банка сразу. */
  const ask = useCallback(
    async (phrase: string) => {
      const text = phrase.trim();
      if (!text || running.current) return;
      running.current = true;
      setBusy(true);
      setAsked(text);
      await Promise.all(BANKS.map((bank) => askOne(bank, text)));
      running.current = false;
      if (alive.current) setBusy(false);
    },
    [askOne],
  );

  /** Только войти: для таблицы отличий фраза не нужна. */
  const open = useCallback(async () => {
    setLost(false);
    const got = await Promise.all(
      BANKS.map((bank) =>
        enter(bank).then(complete, (err: unknown) => {
          failed(bank, err);
          return false;
        }),
      ),
    );
    if (alive.current) setLost(got.includes(false));
  }, [complete, enter, failed]);

  useEffect(() => {
    alive.current = true;
    const away = () => {
      for (const bank of BANKS) {
        const side = inside.current[bank];
        inside.current[bank] = null;
        // гость удаляется вместе со своими документами, как только вышел: отменять черновик отдельно незачем
        if (side) client.leave(side, mode.current === "public" ? null : drafts.current[bank]);
        drafts.current[bank] = null;
      }
      setSides(each(null));
    };
    window.addEventListener("pagehide", away);
    return () => {
      alive.current = false;
      window.removeEventListener("pagehide", away);
      away();
    };
  }, [client]);

  return { sides, state, caps, report, lost, asked, busy, ask, open };
}
