import { useEffect, useState } from "react";
import type { ToSign } from "../api/agent";
import { BankText } from "../components/BankText";
import type { Document } from "../contracts/bank";
import { useSession } from "../session/SessionProvider";

/**
 * «Если подписать все: на счёте останется …» над списком «Ждут подписи» (круг 3 проверяющих, А10): каждая карточка считает
 * остаток так, будто других документов нет. Число считает сервер по банку; экран показывает готовую строку. Один документ,
 * нет связи — строки нет.
 */
export function SignAll({ docs }: { docs: Document[] }) {
  const { api, session } = useSession();
  const [lines, setLines] = useState<ToSign["lines"]>([]);
  const token = session?.access_token;
  // список изменился (подписали, отменили, поправили) — спросить заново
  const stamp = docs.map((d) => d.fingerprint).join();
  useEffect(() => {
    let alive = true;
    if (!token || !stamp.includes(",")) setLines([]);
    else
      api.agent.toSign(token).then(
        (r) => alive && setLines(r.lines),
        () => alive && setLines([]),
      );
    return () => {
      alive = false;
    };
  }, [api, token, stamp]);
  return (
    <>
      {lines.map((line) => (
        <p key={line.text} className="empty4__sub" data-tone={line.tone} role={line.tone === "warn" ? "status" : undefined}>
          <BankText value={line.text} />
        </p>
      ))}
    </>
  );
}
