// keys.mjs — the one rule for the segments of a dotted key of molagent.json: __proto__, prototype and constructor are
// never a segment, so no walk of a key reaches an object's prototype. Every reader and writer of a dotted key uses it:
// lib/init.mjs (its writer, setIn, get, has), extension/init.ts (the tool molagent_config_write and schemaNode),
// extension/config.ts (isConfigured) and extension/context.ts. And the one rule for which file a key lives in: the
// sections of SITE_SECTIONS (where and how jobs run) in site.json, every other key in molagent.json beside it.
// Plain Node (ESM, node: modules only).

import { basename, dirname, join } from "node:path";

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

/** The sections of site.json: where and how jobs run. Every other key lives in molagent.json. */
export const SITE_SECTIONS = ["runner", "cluster"];

/** Is the dotted key one of site.json? */
export function isSiteKey(key) {
  return SITE_SECTIONS.includes(String(key).split(".")[0]);
}

/** The site file of a config file, in its folder: site.json for a molagent.json (the user's <agent folder>/site.json, a
 * project's .pi/site.json); for another file, one $MOLAGENT_CONFIG names, its own: puma.json has puma.site.json, so two
 * such files in one folder never share their job settings. */
export function siteFileOf(configFile) {
  const name = basename(configFile);
  return join(dirname(configFile), name === "molagent.json" ? "site.json" : `${name.replace(/\.json$/, "")}.site.json`);
}

/** The file of a dotted key: configFile (a molagent.json) or its site file (siteFileOf). */
export function fileOfKey(key, configFile) {
  return isSiteKey(key) ? siteFileOf(configFile) : configFile;
}

/**
 * Keys an earlier version wrote and nothing reads any more: a saved choice of kinds of work (`profile`), the sharing
 * answers (`sharing`), the skill map's settings (`skill_map`: the fields and packs took the map's place), the run count
 * of skills (`feedback.count_runs`), and settings molagent accepted but never used (the login node's policy and Python,
 * the preflight's headroom, the dihedral fit's partition). A file that still holds them loads as if it did not
 * (extension/config.ts: dropped from every layer, no warning), and the move of the job settings to site.json leaves them
 * behind (lib/updates.mjs).
 */
export const RETIRED_KEYS = ["profile", "sharing", "skill_map", "feedback.count_runs",
  "cluster.login_node_compute_policy", "cluster.login_node_python_stdlib_only", "cluster.preflight.tight_headroom_fraction",
  "skills.dihedral_fit_pipeline.default_partition"];

/** The config without its retired keys (a copy; the objects not touched shared); an object they leave empty goes too. */
export function dropRetiredKeys(config) {
  const isObj = v => !!v && typeof v === "object" && !Array.isArray(v);
  const drop = (o, segs) => {
    if (!Object.hasOwn(o, segs[0])) return o;
    const out = { ...o };
    if (segs.length === 1) { delete out[segs[0]]; return out; }
    const inner = o[segs[0]];
    if (!isObj(inner)) return o;
    const left = drop(inner, segs.slice(1));
    if (left !== inner && !Object.keys(left).length) delete out[segs[0]]; else out[segs[0]] = left;
    return out;
  };
  return RETIRED_KEYS.reduce((o, key) => drop(o, key.split(".")), config);
}
