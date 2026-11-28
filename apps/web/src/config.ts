// Настройки интерфейса. Имена продукта и банка не выбраны: рабочие значения приходят при сборке
// из PRODUCT_NAME и BANK_NAME (см. vite.config.ts).

export const config = {
  apiMode: __API_MODE__,
  productName: __PRODUCT_NAME__,
  bankName: __BANK_NAME__,
  /** Префиксы относительных адресов: браузер ходит только на свой адрес (work/proposals/run-and-ports.md). */
  bankBase: "/bank/api",
  agentBase: "/agent/api",
} as const;
