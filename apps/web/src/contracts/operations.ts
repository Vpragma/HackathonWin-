// Создано tools/gen-contracts.mjs из apps/common/schemas. Руками не править: npm run gen:contracts

/**
 * Номер в каталоге docs/03, раздел 6
 */
export type CatalogNo = number;
export type Enabled = boolean;
/**
 * Пример запроса: «Сколько у меня денег?»
 */
export type Example = string;
/**
 * snake_case латиницей: get_balances
 */
export type Name = string;
/**
 * This interface was referenced by `OperationsRoot`'s JSON-Schema
 * via the `definition` "RiskClass".
 */
export type RiskClass = "READ" | "DRAFT";
/**
 * Раздел каталога: «Счета и деньги»
 */
export type Section = string;
/**
 * «Остатки по счетам»
 */
export type Title = string;
export type Wave = 1 | 2 | 3;

/**
 * Версия контрактов 2.0. Источник — apps/common/operations.py
 */
/**
 * Описание операции для людей и клиентов: экран «Карта возможностей», MCP, админ-панель.
 *
 * This interface was referenced by `OperationsRoot`'s JSON-Schema
 * via the `definition` "OperationInfo".
 */
export interface OperationInfo {
  catalog_no: CatalogNo;
  enabled?: Enabled;
  example?: Example;
  name: Name;
  risk: RiskClass;
  section?: Section;
  title: Title;
  wave?: Wave;
}
