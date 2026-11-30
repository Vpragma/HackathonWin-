import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import { Icon } from "../components/Icon";
import { useNarrow } from "../components/useNarrow";
import { t } from "../texts";

/** Что можно прикрепить: счёт в PDF или снимок (docs/14, раздел 1). Проверяет и сервис — по содержимому файла. */
export const ATTACH_ACCEPT = "application/pdf,image/jpeg,image/png,image/webp";
export const ATTACH_MAX_BYTES = 8 * 1024 * 1024;
const TYPES = new Set(ATTACH_ACCEPT.split(","));
/** В чат — ещё и таблица с платежами (docs/20, часть 2, п. 4). Вид таблицы браузеры называют по-разному: узнаём по имени. */
export const CHAT_ACCEPT = `${ATTACH_ACCEPT},.csv,.xlsx`;
export const SHEET_MAX_BYTES = 2 * 1024 * 1024;

export function isSheet(file: Pick<File, "name">): boolean {
  return /\.(csv|xlsx)$/i.test(file.name);
}

export type AttachProblem = "type" | "size" | "sheet_size" | null;

export function attachProblem(file: Pick<File, "name" | "type" | "size">): AttachProblem {
  if (isSheet(file)) return file.size > SHEET_MAX_BYTES || file.size === 0 ? "sheet_size" : null;
  if (!TYPES.has(file.type)) return "type";
  if (file.size > ATTACH_MAX_BYTES || file.size === 0) return "size";
  return null;
}

export function fileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return t("chat.attach.size_kb", { size: String(Math.max(1, Math.round(bytes / 1024))) });
  return t("chat.attach.size_mb", { size: (bytes / 1024 / 1024).toFixed(1).replace(".", ",") });
}

/**
 * Вложение в поле ввода: выбрать файлом, перетащить в окно разговора, вставить из буфера; на телефоне выбор файла
 * предлагает и камеру. Превью и «убрать» — до отправки; отправляется вместе с репликой (можно без слов).
 */
export function useAttachment() {
  const [file, setFile] = useState<File | null>(null);
  const [problem, setProblem] = useState<AttachProblem>(null);
  const [preview, setPreview] = useState<string | null>(null);

  useEffect(() => {
    if (!file || !file.type.startsWith("image/") || typeof URL.createObjectURL !== "function") {
      setPreview(null);
      return;
    }
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  const offer = useCallback((next: File | null | undefined) => {
    if (!next) return false;
    const bad = attachProblem(next);
    setProblem(bad);
    if (bad) return false;
    setFile(next);
    return true;
  }, []);

  const clear = useCallback(() => {
    setFile(null);
    setProblem(null);
  }, []);

  return { file, preview, problem, offer, clear };
}

export function AttachButton({ onPick, disabled }: { onPick: (file: File | null | undefined) => void; disabled?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  const camera = useRef<HTMLInputElement>(null);
  const narrow = useNarrow();
  return (
    <>
      {narrow ? (
        // на телефоне — сразу камера: счёт снимают, а не ищут в файлах (docs/14, раздел 1, пункт 1)
        <>
          <button
            type="button"
            className="composer__attach composer__attach--camera"
            onClick={() => camera.current?.click()}
            disabled={disabled}
            aria-label={t("chat.attach.camera")}
            title={t("chat.attach.camera")}
          >
            <Icon name="camera" size={20} />
          </button>
          <input
            ref={camera}
            type="file"
            accept="image/*"
            capture="environment"
            className="visually-hidden"
            tabIndex={-1}
            aria-hidden="true"
            onChange={(e: ChangeEvent<HTMLInputElement>) => {
              onPick(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </>
      ) : null}
      <button
        type="button"
        className="composer__attach"
        onClick={() => input.current?.click()}
        disabled={disabled}
        aria-label={t("chat.attach.button")}
        title={t("chat.attach.button")}
      >
        <Icon name="paperclip" size={20} />
      </button>
      <input
        ref={input}
        type="file"
        accept={CHAT_ACCEPT}
        className="visually-hidden"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(e: ChangeEvent<HTMLInputElement>) => {
          onPick(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
    </>
  );
}

export function AttachmentChip({ file, preview, onRemove }: { file: Pick<File, "name" | "size" | "type">; preview?: string | null; onRemove?: () => void }) {
  const pdf = file.type === "application/pdf";
  const kind = isSheet(file) ? "sheet" : pdf ? "pdf" : "image";
  return (
    <div className="attach-chip" data-kind={kind}>
      {preview ? <img className="attach-chip__thumb" src={preview} alt="" /> : <span className="attach-chip__icon" aria-hidden="true"><Icon name={kind === "sheet" ? "table" : "statement"} size={18} /></span>}
      <span className="attach-chip__text">
        <span className="attach-chip__name">{file.name}</span>
        <span className="attach-chip__meta">{`${kind === "sheet" ? t("chat.attach.sheet") : pdf ? "PDF" : t("chat.attach.photo")} · ${fileSize(file.size)}`}</span>
      </span>
      {onRemove ? (
        <button type="button" className="attach-chip__remove" onClick={onRemove} aria-label={t("chat.attach.remove", { name: file.name })} title={t("chat.attach.remove", { name: file.name })}>
          <Icon name="close" size={16} />
        </button>
      ) : null}
    </div>
  );
}
