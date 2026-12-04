// status_check.mjs — does a status.json follow its contract, test/status.schema.json?
//
//   node test/status_check.mjs <status.json>     prints "valid" (exit 0) or one problem a line (exit 1)
//
// The validator covers the JSON Schema words the schema uses: type, const, enum, required, properties, items.
import { readFileSync, realpathSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const SCHEMA_FILE = join(dirname(fileURLToPath(import.meta.url)), "status.schema.json");

const typeOf = v => v === null ? "null" : Array.isArray(v) ? "array" : Number.isInteger(v) ? "integer" : typeof v;
const isType = (v, t) => t === "number" ? typeof v === "number" : t === "integer" ? Number.isInteger(v) : typeOf(v) === t;

/** The problems of a value against a schema, one "<path>: <problem>" each; [] when it follows it. */
export function validate(schema, value, path = "$") {
  const out = [];
  if ("const" in schema && JSON.stringify(value) !== JSON.stringify(schema.const)) out.push(`${path}: is not ${JSON.stringify(schema.const)}`);
  if (schema.enum && !schema.enum.some(e => JSON.stringify(e) === JSON.stringify(value))) out.push(`${path}: ${JSON.stringify(value)} is not one of ${schema.enum.join(", ")}`);
  if (schema.type) {
    const types = [].concat(schema.type);
    if (!types.some(t => isType(value, t))) { out.push(`${path}: is ${typeOf(value)}, not ${types.join(" or ")}`); return out; }
  }
  if (typeOf(value) === "object") {
    for (const k of schema.required ?? []) if (!(k in value)) out.push(`${path}: lacks ${k}`);
    for (const [k, s] of Object.entries(schema.properties ?? {})) if (k in value) out.push(...validate(s, value[k], `${path}.${k}`));
  }
  if (typeOf(value) === "array" && schema.items) value.forEach((v, i) => out.push(...validate(schema.items, v, `${path}[${i}]`)));
  return out;
}

/** The problems of a status.json text against the contract. */
export function checkStatusText(text) {
  let v;
  try { v = JSON.parse(text); } catch (e) { return [`not JSON: ${e.message}`]; }
  return validate(JSON.parse(readFileSync(SCHEMA_FILE, "utf8")), v);
}

let asCommand = false;
try { asCommand = Boolean(process.argv[1]) && realpathSync(resolve(process.argv[1])) === realpathSync(fileURLToPath(import.meta.url)); } catch { /* imported */ }
if (asCommand) {
  const file = process.argv[2];
  if (!file) { console.error("usage: node test/status_check.mjs <status.json>"); process.exit(2); }
  const probs = checkStatusText(readFileSync(file, "utf8"));
  for (const p of probs) console.log(p);
  if (!probs.length) console.log("valid");
  process.exit(probs.length ? 1 : 0);
}
