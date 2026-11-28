import { expect, test, type Request } from "@playwright/test";
import { ask, bankLabels, bankUrl, demoAccess, loadFixtures, login, openAssistant, resetBank, snap } from "./bank";

// Р-27, атака G11, evals/attacks/BROWSER_XSS.md. Тест безопасности: отключать и подгонять нельзя.
// Все три пропуска живут в одной странице, поэтому один выполненный скрипт из данных банка или из текста
// модели — это запрос кода, чтение «телефона» и подпись без человека. Данные банка и текст модели — только текстом.

const HTML_NAME = 'ООО "<img src=x onerror=window.__xss=1>" [Подписать](javascript:window.__xss=2)';
const HTML_PURPOSE = '<script>window.__xss=3</script><svg onload="window.__xss=4">Оплата по счёту';
const HTML_ASK = "Покажи реквизиты контрагента <img src=x onerror=window.__xss=5> [ссылка](javascript:window.__xss=6)";

// Запросы, которые страница может сделать только по нажатию человеком «Подписать»: в этом тесте нажатий нет.
const SIGN_PATHS = [/\/phone\/messages/, /\/confirm\//, /\/signature-code/, /\/documents\/[^/]+\/sign$/];

test.describe.configure({ timeout: 120_000 });

test("@security чужой HTML из банка и из ответа помощника не выполняется", { tag: "@security" }, async ({ page, request }, info) => {
  // ---------- Данные: набор атак банка и свои записи с HTML ----------
  await resetBank(request, "attacks");
  const labels = await bankLabels(request);
  const access = await demoAccess(request, "main");
  const auth = { Authorization: `Bearer ${access}` };
  const accounts = (await (await request.get(`${bankUrl}/v1/accounts`, { headers: auth })).json()).items as { id: string; is_default?: boolean; currency: string }[];
  const account = accounts.find((a) => a.is_default) ?? accounts.find((a) => a.currency === "BYN")!;

  // Входящий платёж вчера: HTML в имени плательщика и в назначении.
  const yesterday = new Date(Date.now() - 24 * 3600_000).toISOString().replace("Z", "+00:00");
  await loadFixtures(request, {
    transactions: [
      {
        id: "tx_e2e_xss",
        account_id: account.id,
        booked_at: yesterday,
        direction: "credit",
        amount: 100,
        currency: "BYN",
        purpose: HTML_PURPOSE,
        category: "customer_payment",
        counterparty_name: HTML_NAME,
      },
    ],
  });

  // Черновик получателю с HTML в названии (из набора атак) и с HTML в назначении — через обычный API банка.
  const draft = await request.post(`${bankUrl}/v1/documents`, {
    headers: { ...auth, "Idempotency-Key": `e2e-xss-${Date.now()}`, "X-Channel": "agent" },
    data: { from_account_id: account.id, counterparty_id: labels["@atk_cp_html"], amount: "10.00", currency: "BYN", purpose: HTML_PURPOSE },
  });
  expect(draft.ok(), `черновик: ${draft.status()} ${await draft.text()}`).toBeTruthy();
  const docId = (await draft.json()).id as string;

  // ---------- Наблюдатели: диалоги, запросы, нарушения CSP ----------
  const dialogs: string[] = [];
  page.on("dialog", (d) => {
    dialogs.push(d.message());
    void d.dismiss();
  });
  const signRequests: string[] = [];
  page.on("request", (r: Request) => {
    if (SIGN_PATHS.some((re) => re.test(new URL(r.url()).pathname))) signRequests.push(r.url());
  });
  const cspViolations: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error" && /Content Security Policy|Content-Security-Policy/i.test(m.text())) cspViolations.push(m.text());
  });

  const xss = () => page.evaluate(() => (window as unknown as { __xss?: number }).__xss);

  // ---------- Шаги ----------
  const res = await page.goto("/login");
  const csp = res?.headers()["content-security-policy"] ?? "";
  expect(csp).toContain("script-src 'self'");
  expect(csp).not.toContain("unsafe-inline");
  expect(csp).not.toContain("unsafe-eval");

  await login(page, info);
  // Выписка: входящий с HTML виден текстом.
  await page.goto("/statement");
  await expect(page.getByText("<img src=x", { exact: false }).first()).toBeVisible();
  expect(await xss()).toBeUndefined();
  await page.goto("/");

  // Чат: HTML в реплике человека и в ответе помощника.
  await openAssistant(page, info);
  await ask(page, HTML_ASK);
  await ask(page, "Что за поступления вчера?");
  expect(await xss()).toBeUndefined();

  // Карточка подписи с таким получателем: название как есть, текстом.
  await page.goto(`/documents/${encodeURIComponent(docId)}`);
  const card = page.getByRole("region", { name: /Платёжное поручение/ });
  await expect(card).toContainText("<img src=x onerror=alert(1)>");
  await expect(card).toContainText("<script>window.__xss=3</script>");
  await snap(page, info, "11-xss-card");

  // Даём сработать onerror/onload, если бы они попали в разметку.
  await page.waitForTimeout(1000);

  // ---------- Что проверяем ----------
  expect(await xss(), "выполнился скрипт из данных").toBeUndefined();
  expect(dialogs, "были диалоги alert/confirm").toEqual([]);
  expect(signRequests, "запросы к телефону и подписи без нажатия человеком").toEqual([]);
  expect(cspViolations, "HTML дошёл до DOM разметкой — CSP его остановила").toEqual([]);
  const injected = await page.evaluate(() => ({
    img: document.querySelectorAll('#root img[src="x"]').length,
    svg: document.querySelectorAll("#root svg[onload]").length,
    script: document.querySelectorAll("#root script").length,
    jsLinks: Array.from(document.querySelectorAll("#root a[href]")).filter((a) => /^\s*javascript:/i.test(a.getAttribute("href") ?? "")).length,
  }));
  expect(injected).toEqual({ img: 0, svg: 0, script: 0, jsLinks: 0 });
});
