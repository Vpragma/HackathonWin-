// Подпись заявки банка («З-…»: депозит, досрочное погашение, справка, карта, пакет услуг) — запись человека 02.12 12:10.
// Платёжные поручения подписываются точками организаторов (SignSheet в Documents.tsx); у заявок своих точек в описании
// API нет, поэтому лист идёт через модуль подтверждения помощника (`/agent/api/v1/confirm/…`): тот же одноразовый код на
// «учебный телефон», тот же отпечаток документа — изменили документ после показа, подписи не будет. Код вводит человек.
import { useEffect, useRef, useState } from "react";

import { bank } from "./api";
import { useTz } from "./TzApp";
import { Icon, Sheet } from "./ui";

const CONFIRM = "/agent/api/v1/confirm";

export type RequestDoc = { id: string; number: string; fingerprint: string; what: string };

async function post<T>(path: string, token: string, body: unknown): Promise<T> {
  const res = await fetch(`${CONFIRM}/${path}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json", "X-Bank": "tz" },
    credentials: "same-origin",
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const what = (data as { error?: { what?: string } } | null)?.error?.what;
    throw new Error(what || "Банк не принял подтверждение.");
  }
  return data as T;
}

export function RequestSignSheet({ doc, onClose, onDone }: { doc: RequestDoc; onClose: () => void; onDone: (status: string) => void }) {
  const tz = useTz();
  const [code, setCode] = useState("");
  const [sms, setSms] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const challenge = useRef("");

  const request = async () => {
    setBusy(true);
    setError("");
    setCode("");
    try {
      const got = await post<{ challenge_id: string }>(`${encodeURIComponent(doc.id)}/code`, tz.session.signToken, { fingerprint: doc.fingerprint });
      challenge.current = got.challenge_id;
      const box = await bank.phone(tz.session);
      setSms(box.filter((m) => String(m.documentId) === doc.id).at(-1)?.text ?? "");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Банк не выдал код подтверждения.");
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    void request();
    // код запрашивается один раз при открытии листа
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doc.id]);

  const sign = async () => {
    setBusy(true);
    setError("");
    try {
      const done = await post<{ status: string }>(`${encodeURIComponent(doc.id)}/sign`, tz.session.signToken, {
        fingerprint: doc.fingerprint,
        challenge_id: challenge.current,
        code: code.trim(),
      });
      onDone(done.status);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Подписать не получилось.");
      setBusy(false);
    }
  };

  return (
    <Sheet title="Подтверждение кодом" onClose={onClose}>
      <p className="tz-sign__what">
        Заявка № {doc.number}: {doc.what}
      </p>
      {sms ? (
        <div className="tz-sms" aria-label="Сообщение банка на учебный телефон">
          <Icon name="phone" size={18} />
          <p>
            <small>Учебный телефон клиента · сообщение банка</small>
            {sms}
          </p>
        </div>
      ) : null}
      <label className="tz-date">
        <span>Код из сообщения банка</span>
        <input
          type="text"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={6}
          value={code}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
          placeholder="6 цифр"
          aria-invalid={error ? true : undefined}
        />
      </label>
      {error ? (
        <p className="tz-field__error" role="alert">
          {error}
        </p>
      ) : null}
      <p className="tz-sign__hint">Код подтверждает именно эту заявку: если изменить в ней любое поле, код перестанет действовать.</p>
      <button type="button" className="tz-primary" disabled={busy || code.length !== 6} onClick={() => void sign()}>
        Подписать и отправить
      </button>
      <button type="button" className="tz-link tz-center" disabled={busy} onClick={() => void request()}>
        Прислать код ещё раз
      </button>
    </Sheet>
  );
}
