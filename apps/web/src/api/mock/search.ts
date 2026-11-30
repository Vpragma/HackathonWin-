// Поиск по словам и формам — тот же, что у банка (apps/common/moneylogic.py, search_match): у заглушки и у банка
// одна и та же фраза находит одни и те же строки.

const NOISE = /^(?:оплат.*|заплат.*|уплат.*|плати.*|плач.*|платеж.*|купил.*|ушл.*|ушел|куда|кому|когда|сколько|операци.*|трат.*|потрат.*|расход.*|списани.*|поступлени.*|покупк.*|деньг.*|денег|найди|найти|покажи|показать|мой|моя|мое|мои|моих|все|всех|за|по|на|в|во|с|со|и|от|до|для|из|к|у|о|об)$/;
const norm = (text: string): string => text.toLowerCase().replace(/ё/g, "е");
const wordsOf = (text: string): string[] => norm(text).match(/[\p{L}\p{N}]+/gu) ?? [];

function sameWord(a: string, b: string): boolean {
  if (a.length < 4 || b.length < 4) return false;
  let common = 0;
  while (common < a.length && common < b.length && a[common] === b[common]) common += 1;
  return common >= 4 && Math.max(a.length, b.length) - common <= 3;
}

export function searchMatch(query: string, ...fields: (string | null | undefined)[]): boolean {
  const text = norm(fields.filter(Boolean).join(" "));
  const needle = norm(query.trim());
  if (!needle || text.includes(needle)) return true;
  const all = wordsOf(query);
  const words = all.filter((w) => !NOISE.test(w));
  const tokens = wordsOf(text);
  return (words.length ? words : all).every((w) => text.includes(w) || tokens.some((x) => sameWord(w, x)));
}
