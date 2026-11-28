// Типы TypeScript из общих контрактов: apps/common/schemas/*.schema.json → src/contracts/*.ts.
// Контракты ведёт lead; интерфейс их не правит, а только перегенерирует типы. Сборка (npm run typecheck/build)
// перегенерирует их сама: совместимое изменение контракта сборку не ломает, несовместимое ловит tsc.
// С флагом --check ничего не пишет и падает, если типы в репозитории отстали от схем (npm run check:contracts).

import { compile } from "json-schema-to-typescript";
import { readFile, readdir, writeFile, mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const schemaDir = path.resolve(here, "../../common/schemas");
const outDir = path.resolve(here, "../src/contracts");
const checkOnly = process.argv.includes("--check");

const BANNER = "// Создано tools/gen-contracts.mjs из apps/common/schemas. Руками не править: npm run gen:contracts";

export async function generate() {
  const files = (await readdir(schemaDir)).filter((f) => f.endsWith(".schema.json")).sort();
  const result = new Map();
  for (const file of files) {
    const schema = JSON.parse(await readFile(path.join(schemaDir, file), "utf-8"));
    const name = file.replace(/\.schema\.json$/, "");
    // У pydantic корень схемы — только $defs: просим типы для всех определений.
    const root = { ...schema, title: undefined, type: "object", properties: {}, additionalProperties: false };
    let ts = await compile(root, `${name}_root`, {
      bannerComment: BANNER,
      unreachableDefinitions: true,
      additionalProperties: false,
      strictIndexSignatures: false,
      format: true,
      style: { singleQuote: false, printWidth: 110 },
      cwd: schemaDir,
    });
    // Пустой корневой тип не нужен.
    ts = ts.replace(/export interface \w+Root \{\}\n?/g, "");
    result.set(`${name}.ts`, ts);
  }
  return result;
}

async function main() {
  const generated = await generate();
  await mkdir(outDir, { recursive: true });
  const stale = [];
  for (const [file, ts] of generated) {
    const target = path.join(outDir, file);
    let current = null;
    try {
      current = await readFile(target, "utf-8");
    } catch {
      current = null;
    }
    if (current !== ts) {
      stale.push(file);
      if (!checkOnly) await writeFile(target, ts, "utf-8");
    }
  }
  if (checkOnly && stale.length) {
    console.error(`Типы отстали от контрактов: ${stale.join(", ")}. Запустите npm run gen:contracts`);
    process.exit(1);
  }
  console.log(stale.length ? `Обновлено: ${stale.join(", ")}` : "Типы совпадают с контрактами");
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  await main();
}
