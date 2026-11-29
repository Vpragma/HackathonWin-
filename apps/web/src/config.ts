// Настройки интерфейса. Имена продукта и банка не выбраны: рабочие значения приходят при сборке
// из PRODUCT_NAME и BANK_NAME (см. vite.config.ts).

export const config = {
  apiMode: __API_MODE__,
  productName: __PRODUCT_NAME__,
  bankName: __BANK_NAME__,
  /** Второй банк стенда — с другим форматом API для помощника (apps/mockbank_b). */
  bankBName: __BANK_B_NAME__,
  /**
   * Базовые адреса API (apps/common/CONTRACTS.md, раздел 3): браузер ходит только на свой адрес,
   * префикс /bank/api или /agent/api срезает прокси, рабочие маршруты сервисов — под /v1/.
   */
  bankBase: "/bank/api/v1",
  agentBase: "/agent/api/v1",
} as const;
