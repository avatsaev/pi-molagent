// layers.mjs — the layered rules: the fields and packs of the molagent section, the list of a pack's skills added when
// its README.md is read, and the skills in no pack. Plain Node (ESM, node: modules only), used by the extension and
// the tests.
//
// Every list holds only the skills pi loaded for the chat (entries of lib/skill_map.mjs buildEntries): a skill switched
// off is named nowhere. The user's own version of a package skill is its package entry, under the skill's own name.
// Nothing here is typed anywhere else: the fields come from catalog.json, the packs from the folders, each pack's line
// from the first line of its README.md, each skill's line from its description.

import { existsSync, readFileSync, readdirSync, realpathSync, statSync } from "node:fs";
import { isAbsolute, join, relative, sep } from "node:path";
import { oneLine } from "./skill_map.mjs";

/** The marks of the package's texts that molagent fills in. */
export const FIELDS_MARK = "<the fields that are on, with their packs, filled in by molagent at the start of each chat>";
export const PACKS_MARK = "<packs>";
export const SKILLS_MARK = "<the skills of this pack, with what each does, added by molagent when this file is read>";
/** The most skills in no pack named one by one; the rest are counted. */
export const NO_PACK_MAX = 60;

const isDir = p => { try { return statSync(p).isDirectory(); } catch { return false; } };
/** The folders of a folder, sorted, links to folders too, hidden ones left out; [] when it cannot be read. */
function subdirs(d) {
  try { return isDir(d) ? readdirSync(d).filter(n => !n.startsWith(".") && isDir(join(d, n))).sort() : []; } catch { return []; }
}

/** catalog.json's fields, in order: [{ id, title, folder, always, default }]; null when it cannot be read. */
export function readCatalog(pkgRoot) {
  try {
    const c = JSON.parse(readFileSync(join(pkgRoot, "catalog.json"), "utf8"));
    if (!Array.isArray(c.fields)) return null;
    return c.fields.filter(f => f && typeof f.id === "string").map(f => ({
      id: f.id, title: typeof f.title === "string" ? f.title : f.id, folder: String(f.folder ?? `packs/${f.id}`),
      always: f.always === true, default: f.default === true,
    }));
  } catch { return null; }
}

/** <agent folder>/molagent/packs: the user's own packs, and the user's own README of a package's pack. */
export function ownPacksRoot(agentDir) {
  return agentDir ? join(agentDir, "molagent", "packs") : null;
}

/** What a pack covers: the first line of its README.md that is text (not a heading, a mark or a table). */
export function packScope(readme) {
  try {
    return readFileSync(readme, "utf8").split("\n").map(l => l.trim())
      .find(l => l && !l.startsWith("#") && !l.startsWith("<") && !l.startsWith("|")) ?? "";
  } catch { return ""; }
}

/** The skill names of an own pack: its pack.json's skills ([] when there is none or it does not parse). */
function ownPackSkills(dir) {
  try {
    const m = JSON.parse(readFileSync(join(dir, "pack.json"), "utf8"));
    return Array.isArray(m?.skills) ? m.skills.filter(n => typeof n === "string") : [];
  } catch { return []; }
}

/**
 * The user's own packs with a README.md: [{ field, pack, dir, readme, skills }]. A folder of the name of a package's
 * pack in the same field is not an own pack: its README.md holds the user's own rules for that pack.
 */
export function ownPacks(pkgRoot, agentDir) {
  const root = ownPacksRoot(agentDir);
  if (!root) return [];
  const out = [];
  for (const field of subdirs(root)) {
    for (const pack of subdirs(join(root, field))) {
      const dir = join(root, field, pack), readme = join(dir, "README.md");
      if (isDir(join(pkgRoot, "packs", field, pack)) || !existsSync(readme)) continue;
      out.push({ field, pack, dir, readme, skills: ownPackSkills(dir) });
    }
  }
  return out;
}

/** Does a folder hold at least one skill folder (a folder with SKILL.md)? */
function holdsSkills(dir) {
  return subdirs(dir).some(n => existsSync(join(dir, n, "SKILL.md")));
}

/**
 * The part Fields and packs: one line per field that is on, then one line per pack. A field is on when catalog.json
 * marks it always, when pi loaded a skill of it, or when the user has an own pack in it; the user's own fields follow.
 * A package's pack is named when pi loaded a skill of it, or when it holds no skill (a pack of rules only).
 */
export function fieldLines({ pkgRoot, agentDir = null, entries = [] }) {
  const catalog = readCatalog(pkgRoot);
  if (!catalog) return ["- (catalog.json could not be read: tell the user)"];
  const loaded = new Set(entries.filter(e => e.field).map(e => `${e.field}/${e.pack}`));
  const own = ownPacks(pkgRoot, agentDir);
  const known = new Set(catalog.map(f => f.id));
  const out = [];
  const packLines = (field, ownOf) => {
    const lines = [];
    const base = join(pkgRoot, "packs", field);
    for (const p of subdirs(base)) {
      const dir = join(base, p);
      if (holdsSkills(dir) && !loaded.has(`${field}/${p}`)) continue;
      const s = packScope(join(dir, "README.md"));
      lines.push(`  - ${p}${s ? `: ${s}` : ""}`);
    }
    for (const o of ownOf) {
      const s = packScope(o.readme);
      lines.push(`  - ${o.pack} (the user's own, ${o.readme})${s ? `: ${s}` : ""}`);
    }
    return lines;
  };
  for (const f of catalog) {
    const ownOf = own.filter(o => o.field === f.id);
    const packs = packLines(f.id, ownOf);
    const on = f.always || entries.some(e => e.field === f.id) || ownOf.length > 0;
    if (!on) continue;
    out.push(`- ${f.id}: ${f.title}${packs.length ? "" : " (no pack yet)"}`, ...packs);
  }
  for (const field of [...new Set(own.filter(o => !known.has(o.field)).map(o => o.field))]) {
    out.push(`- ${field}: the user's own field`, ...packLines(field, own.filter(o => o.field === field)));
  }
  return out;
}

/** Is the entry's SKILL.md read through the skill view ($MOLAGENT_SKILLS)? */
const inView = (e, view) => Boolean(view) && e.path === `${view}/${e.name}/SKILL.md`;

/** One line of a skill: its name, the opening of its description, NOT ready, and its path when outside the view. */
function skillLine(e, view) {
  const d = oneLine(e.description);
  return `- ${e.name}${d ? `: ${d}` : ""}${e.ready ? "" : " [NOT ready]"}${inView(e, view) ? "" : ` — ${e.path}`}`;
}

/** The NOT ready part: the skills of the list that wait, each with what it misses (missing(e), or its program ids). */
function blockedLines(list, missing) {
  const blocked = list.filter(e => !e.ready);
  if (!blocked.length) return [];
  return ["NOT ready — do not invoke these; report the missing key and ask the user; a value the user gives is set only " +
          "with the tool molagent_config_write, after the user's yes in its dialog:",
          ...blocked.map(e => `  ${e.name}: ${missing ? missing(e) : `missing ${(e.missing ?? []).join(", ")}`}`)];
}

/**
 * Where a path read with the read tool lies: { kind: "package" | "own", field, pack } when it is the README.md of a
 * package's pack or of the user's own pack, else null.
 */
export function packReadmeOf(abs, { pkgRoot, agentDir = null }) {
  const real = q => { try { return realpathSync(q); } catch { return q; } };
  // the path as given and as it resolves, against the folder as given and as it resolves
  const under = base => {
    if (!base) return null;
    for (const a of new Set([abs, real(abs)])) for (const b of new Set([base, real(base)])) {
      const rel = relative(b, a);
      if (rel && !rel.startsWith("..") && !isAbsolute(rel)) return rel.split(sep);
    }
    return null;
  };
  const p = under(join(pkgRoot, "packs"));
  if (p && p.length === 3 && p[2] === "README.md") return { kind: "package", field: p[0], pack: p[1] };
  const o = under(ownPacksRoot(agentDir));
  if (o && o.length === 3 && o[2] === "README.md" && !isDir(join(pkgRoot, "packs", o[0], o[1]))) return { kind: "own", field: o[0], pack: o[1] };
  return null;
}

/**
 * The list of a pack's skills, added to its README.md when it is read: the skills pi loaded of a package's pack (its
 * field and pack), or of the user's own pack (its pack.json's skills, which pi loads from the user's skills folder).
 * missing(e): what a skill that is not ready misses, as the caller words it.
 */
export function packSkillsText(where, { pkgRoot, agentDir = null, entries = [], view = null, missing = null }) {
  let list;
  if (where.kind === "package") list = entries.filter(e => e.field === where.field && e.pack === where.pack);
  else {
    const names = new Set(ownPackSkills(join(ownPacksRoot(agentDir), where.field, where.pack)));
    list = entries.filter(e => e.field === null && names.has(e.name));
  }
  list = [...list].sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  const lines = ["Skills of this pack that are on (read a skill's SKILL.md with the read tool before work it covers" +
                 `${view ? `; each is ${view}/<name>/SKILL.md unless another place is given` : ""}):`];
  lines.push(...(list.length ? list.map(e => skillLine(e, view)) : ["- (none on in this chat)"]));
  lines.push(...blockedLines(list, missing));
  return lines.join("\n");
}

/** The user's own README.md of a package's pack, when there is one: its path and its text. */
export function ownReadmeOf(where, agentDir) {
  const root = ownPacksRoot(agentDir);
  if (!root || where.kind !== "package") return null;
  const file = join(root, where.field, where.pack, "README.md");
  try { return { file, text: readFileSync(file, "utf8").trim() }; } catch { return null; }
}

/**
 * The skills in no pack: those pi loaded that are neither a package's skill nor a skill of an own pack with a README
 * (the user's own skills in no pack, another add-on's). One line each, the folder most of them share named once.
 */
export function noPackLines({ pkgRoot, agentDir = null, entries = [], view = null, missing = null, max = NO_PACK_MAX }) {
  const claimed = new Set(ownPacks(pkgRoot, agentDir).flatMap(o => o.skills));
  const list = entries.filter(e => e.field === null && !claimed.has(e.name))
    .sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  if (!list.length) return [];
  const baseOf = e => { const t = `/${e.name}/SKILL.md`; return e.path?.endsWith(t) ? e.path.slice(0, -t.length) : null; };
  const count = new Map();
  for (const e of list) { const b = baseOf(e); if (b) count.set(b, (count.get(b) ?? 0) + 1); }
  const base = [...count.entries()].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1))[0]?.[0] ?? null;
  const shown = list.slice(0, max);
  const out = [`Skills in no pack, the user's own and other add-ons' (read a skill's SKILL.md with the read tool before work it covers${base ? `; each is ${base}/<name>/SKILL.md unless another place is given` : ""}):`];
  for (const e of shown) {
    const d = oneLine(e.description);
    out.push(`- ${e.name}${d ? `: ${d}` : ""}${e.ready ? "" : " [NOT ready]"}${baseOf(e) === base ? "" : ` — ${e.path}`}`);
  }
  if (list.length > shown.length) out.push(`- …and ${list.length - shown.length} more: the tool molagent_skills finds them`);
  out.push(...blockedLines(shown, missing));
  return out;
}
