/**
 * molagent — catalog.ts
 *
 * The skill folders catalog.json lists under "fields", in the order the file names them: the order of the
 * groups of the skill map. Nothing else of the catalog is read here.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";

/**
 * The folder of each field of catalog.json, as the skill list names it (packs/<name> → <name>), in catalog order.
 * A catalog that cannot be read gives no order: the groups of the map then follow the skills' own order.
 */
export function readFieldOrder(pkgRoot: string): string[] {
  try {
    const catalog: { fields: { folder: string }[] } = JSON.parse(readFileSync(join(pkgRoot, "catalog.json"), "utf8"));
    return catalog.fields.map(f => f.folder.replace(/^packs\//, "").replace(/\/+$/, ""));
  } catch {
    return [];
  }
}
