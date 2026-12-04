// keys.mjs — the one rule for the segments of a dotted key of molagent.json: __proto__, prototype and constructor are
// never a segment, so no walk of a key reaches an object's prototype. Every reader and writer of a dotted key uses it:
// lib/init.mjs (its writer, setIn, get, has), extension/init.ts (the tool molagent_config_write and schemaNode),
// extension/config.ts (isConfigured) and extension/context.ts. Plain Node (ESM, no imports).

export const UNSAFE_SEGMENTS = ["__proto__", "prototype", "constructor"];

/** The first segment of a dotted key that molagent never walks into, or null. */
export function unsafeKey(key) {
  return String(key).split(".").find(s => UNSAFE_SEGMENTS.includes(s)) ?? null;
}

/** Throw when a dotted key has such a segment. */
export function assertSafeKey(key) {
  const s = unsafeKey(key);
  if (s) throw new Error(`the key ${key} has the segment "${s}", which molagent never reads or writes`);
}

/** The segments of a dotted key, or null when one of them is unsafe. */
export function keySegments(key) {
  return unsafeKey(key) ? null : String(key).split(".");
}
