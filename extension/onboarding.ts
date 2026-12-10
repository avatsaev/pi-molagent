/**
 * molagent — onboarding.ts
 *
 * /molagent:onboarding asks the kinds of work the user does and writes "profile" and "sharing" into
 * the user's global config (<agent folder>/molagent.json). The profile chooses which skills the skill
 * map at the start of each chat names (pi loads every skill whatever the profile): the fields catalog.json
 * marks "always", plus the fields of the chosen work. No profile, or the choice "everything", names every skill.
 *
 * catalog.json (package root) is the contract the app's screens read too; it is read here, never
 * copied into code. Dialogs are select and input only, so they work in the terminal and in RPC mode
 * (pi-studio): several choices are a loop of single choices.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { userConfigPath } from "./config.js";
import type { SkillEntry } from "../lib/skills_view.mjs";
import { listSkills } from "../lib/skills_view.mjs";

// ─── catalog.json ────────────────────────────────────────────────────────────

export interface CatalogField { id: string; title: string; folder: string; always: boolean }
export interface CatalogChoice {
  id: string; label: string; description: string; fields: string[];
  input?: boolean;   // the choice asks for a text ("other")
  all?: boolean;     // the choice names every skill ("everything")
}
export interface Catalog { fields: CatalogField[]; choices: CatalogChoice[] }

export const CATALOG = "catalog.json";

/** catalog.json of the package, checked; throws with a message naming what is wrong. */
export function readCatalog(pkgRoot: string): Catalog {
  const path = join(pkgRoot, CATALOG);
  let c: any;
  try { c = JSON.parse(readFileSync(path, "utf8")); }
  catch (e: any) { throw new Error(`${path} could not be read (${e?.message ?? e})`); }
  const str = (v: unknown) => typeof v === "string" && v !== "";
  if (!c || !Array.isArray(c.fields) || !Array.isArray(c.choices)) throw new Error(`${path}: "fields" and "choices" must be lists`);
  for (const f of c.fields) {
    if (!f || !str(f.id) || !str(f.title) || !str(f.folder) || typeof f.always !== "boolean") {
      throw new Error(`${path}: a field needs id, title, folder and always: ${JSON.stringify(f)}`);
    }
  }
  const ids = new Set(c.fields.map((f: CatalogField) => f.id));
  for (const ch of c.choices) {
    if (!ch || !str(ch.id) || !str(ch.label) || typeof ch.description !== "string" || !Array.isArray(ch.fields)) {
      throw new Error(`${path}: a choice needs id, label, description and fields: ${JSON.stringify(ch)}`);
    }
    for (const f of ch.fields) if (!ids.has(f)) throw new Error(`${path}: choice ${ch.id} names field ${JSON.stringify(f)}, which is not in "fields"`);
  }
  return { fields: c.fields, choices: c.choices };
}

// ─── the profile and the skills the map names ────────────────────────────────

export interface Profile { work: string[]; other?: string; date?: string }

export interface ProfileState {
  file: string;                    // the global config file the profile is read from
  profile: Profile | null;         // null: none (or not readable: see warnings)
  sharing: Record<string, unknown> | null;
  catalog: Catalog | null;
  all: boolean;                    // the map names every skill
  fields: string[];                // the fields the map names, in catalog order (every field of the catalog when all)
  unknown: string[];               // choice ids of the profile the catalog does not know
  warnings: string[];
}

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);

/**
 * The profile of the user's file (userConfigPath: $MOLAGENT_CONFIG, else <agent folder>/molagent.json; never a
 * project's), and the fields the skill map names.
 * Never throws: whatever cannot be read names every skill, with a warning.
 */
export function readProfile(agentDir: string, pkgRoot: string): ProfileState {
  const file = userConfigPath(agentDir);
  const st: ProfileState = { file, profile: null, sharing: null, catalog: null, all: true, fields: [], unknown: [], warnings: [] };
  try { st.catalog = readCatalog(pkgRoot); }
  catch (e: any) { st.warnings.push(`molagent: ${e.message}; the skill map names every skill.`); }
  if (st.catalog) st.fields = st.catalog.fields.map(f => f.id);
  if (!existsSync(file)) return st;
  let cfg: unknown;
  try { cfg = JSON.parse(readFileSync(file, "utf8")); }
  catch (e: any) {
    st.warnings.push(`molagent: ${file} is not plain JSON (${e?.message ?? e}); no work profile is read and the skill map names every skill.`);
    return st;
  }
  if (!isObj(cfg)) return st;
  if (isObj(cfg.sharing)) st.sharing = cfg.sharing;
  if (cfg.profile === undefined) return st;
  const p = cfg.profile;
  if (!isObj(p) || !Array.isArray(p.work) || !p.work.every(w => typeof w === "string")) {
    st.warnings.push(`molagent: "profile" in ${file} has no list of work ids; the skill map names every skill. Run /molagent:onboarding to set it again.`);
    return st;
  }
  st.profile = { work: p.work as string[], ...(typeof p.other === "string" ? { other: p.other } : {}),
                 ...(typeof p.date === "string" ? { date: p.date } : {}) };
  if (!st.catalog) return st;
  const known = new Map(st.catalog.choices.map(c => [c.id, c]));
  st.unknown = st.profile.work.filter(w => !known.has(w));
  if (st.unknown.length) {
    st.warnings.push(`molagent: "profile.work" in ${file} names ${st.unknown.map(u => JSON.stringify(u)).join(", ")}, ` +
                     `which catalog.json does not know; ignored.`);
  }
  Object.assign(st, fieldsFor(st.profile.work, st.catalog));
  return st;
}

/** The fields a work list names in the map: every field when a choice of it names all, else the always fields and the chosen ones. */
export function fieldsFor(work: string[], catalog: Catalog): { all: boolean; fields: string[] } {
  const chosen = catalog.choices.filter(c => work.includes(c.id));
  if (chosen.some(c => c.all)) return { all: true, fields: catalog.fields.map(f => f.id) };
  const want = new Set([...catalog.fields.filter(f => f.always).map(f => f.id), ...chosen.flatMap(c => c.fields)]);
  return { all: false, fields: catalog.fields.filter(f => want.has(f.id)).map(f => f.id) };
}

/** The folder of a field, as the skill list names it (packs/<name>). */
const fieldFolderName = (f: CatalogField) => f.folder.replace(/^packs\//, "").replace(/\/+$/, "");

/** The skills of the fields the map names; every skill when all. */
export function loadedSkills(skills: SkillEntry[], st: ProfileState): SkillEntry[] {
  if (st.all || !st.catalog) return skills;
  const folders = new Set(st.catalog.fields.filter(f => st.fields.includes(f.id)).map(fieldFolderName));
  return skills.filter(s => folders.has(s.field));
}

/** The skills of one field. */
export function fieldSkills(skills: SkillEntry[], f: CatalogField): SkillEntry[] {
  return skills.filter(s => s.field === fieldFolderName(f));
}

/**
 * The kinds of work whose skills the map does not name: the choices (other than "everything") with at
 * least one skill outside the named set, by label. Empty when the map names every skill.
 */
export function notLoadedKinds(skills: SkillEntry[], st: ProfileState): string[] {
  if (st.all || !st.catalog) return [];
  const loaded = new Set(loadedSkills(skills, st).map(s => s.name));
  const byId = new Map(st.catalog.fields.map(f => [f.id, f]));
  return st.catalog.choices
    .filter(c => !c.all && c.fields.some(id => fieldSkills(skills, byId.get(id)!).some(s => !loaded.has(s.name))))
    .map(c => c.label);
}

/** The labels of a work list, with the typed text of "other". */
export function workLabels(work: string[], other: string | undefined, catalog: Catalog): string[] {
  const byId = new Map(catalog.choices.map(c => [c.id, c]));
  return work.map(w => {
    const c = byId.get(w);
    if (!c) return w;
    return c.input && other ? `${c.label} (${other})` : c.label;
  });
}

// ─── writing two top-level keys, every other byte kept ───────────────────────

interface Member { key: string; keyStart: number; valueStart: number; valueEnd: number }

/** The top-level members of a JSON object text that JSON.parse accepted; null if it is not one object. */
function topMembers(text: string): { members: Member[] } | null {
  let i = 0;
  const n = text.length;
  const ws = () => { while (i < n && /\s/.test(text[i])) i++; };
  const str = () => { const s = i; i++; while (i < n && text[i] !== '"') { if (text[i] === "\\") i++; i++; } i++; return text.slice(s, i); };
  const value = () => {
    const c = text[i];
    if (c === '"') { str(); return; }
    if (c === "{" || c === "[") {
      let depth = 0;
      while (i < n) {
        const d = text[i];
        if (d === '"') { str(); continue; }
        if (d === "{" || d === "[") depth++;
        else if (d === "}" || d === "]") { depth--; if (depth === 0) { i++; return; } }
        i++;
      }
      return;
    }
    while (i < n && !/[,}\]\s]/.test(text[i])) i++;
  };
  ws();
  if (text[i] !== "{") return null;
  i++; ws();
  const members: Member[] = [];
  if (text[i] === "}") return { members };
  while (i < n) {
    ws();
    if (text[i] !== '"') return null;
    const keyStart = i;
    const key = JSON.parse(str());
    ws();
    if (text[i] !== ":") return null;
    i++; ws();
    const valueStart = i;
    value();
    members.push({ key, keyStart, valueStart, valueEnd: i });
    ws();
    if (text[i] === ",") { i++; continue; }
    if (text[i] === "}") return { members };
    return null;
  }
  return null;
}

/**
 * raw with each top-level key of values set: an existing value is replaced in place, a new key goes
 * after the last member, in the file's own indentation. Every other byte stays. When the result
 * would not parse to the expected object (a duplicate key, say), the whole file is written as
 * JSON.stringify with 2 spaces.
 */
export function setTopLevelKeys(raw: string, values: Record<string, unknown>): string {
  const before = JSON.parse(raw);
  const want = JSON.stringify({ ...before, ...values });
  const whole = JSON.stringify({ ...before, ...values }, null, 2) + "\n";
  const t = topMembers(raw);
  if (!t || t.members.length === 0) return whole;
  // the whitespace before a member on its own line, or null when it shares its line
  const indentOf = (pos: number): string | null => {
    const head = raw.slice(raw.lastIndexOf("\n", pos - 1) + 1, pos);
    return head.trim() === "" && raw.lastIndexOf("\n", pos - 1) !== -1 ? head : null;
  };
  const ind = indentOf(t.members[0].keyStart);
  const render = (v: unknown) => ind ? JSON.stringify(v, null, ind).split("\n").join("\n" + ind) : JSON.stringify(v);
  const edits: { at: number; end: number; text: string }[] = [];
  const added: string[] = [];
  for (const [k, v] of Object.entries(values)) {
    const ms = t.members.filter(m => m.key === k);
    if (ms.length === 0) { added.push(`${JSON.stringify(k)}: ${render(v)}`); continue; }
    for (const m of ms) edits.push({ at: m.valueStart, end: m.valueEnd, text: render(v) });
  }
  if (added.length) {
    const last = t.members[t.members.length - 1];
    const sep = ind !== null ? `,\n${ind}` : ", ";
    edits.push({ at: last.valueEnd, end: last.valueEnd, text: added.map(a => sep + a).join("") });
  }
  let out = raw;
  for (const e of edits.sort((a, b) => b.at - a.at)) out = out.slice(0, e.at) + e.text + out.slice(e.end);
  try { if (JSON.stringify(JSON.parse(out)) === want) return out; } catch { /* fall through */ }
  return whole;
}

// ─── the command ─────────────────────────────────────────────────────────────

const DONE = "Done";
const NO = "No", YES = "Yes";
export const NO_SKILLS = "no skills yet: the agent can still help, and can build skills with you";

/** A local date, YYYY-MM-DD, and a local time stamp, YYYYMMDD-HHMMSS. */
function stamps(d = new Date()): { date: string; stamp: string } {
  const p = (x: number) => String(x).padStart(2, "0");
  const date = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  return { date, stamp: `${date.replace(/-/g, "")}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}` };
}

/** The global config as it is now: absent, a JSON object (with its text), or not plain JSON. */
function readCurrent(file: string): { raw: string | null; obj: Record<string, unknown> } | { error: string } {
  if (!existsSync(file)) return { raw: null, obj: {} };
  let raw: string;
  try { raw = readFileSync(file, "utf8"); } catch (e: any) { return { error: `it could not be read (${e?.message ?? e})` }; }
  try {
    const obj = JSON.parse(raw);
    if (!isObj(obj)) return { error: "it is not a JSON object" };
    return { raw, obj };
  } catch (e: any) {
    return { error: `it is not plain JSON (${e?.message ?? e})` };
  }
}

/** The summary of a finished onboarding: chat text, plain words. */
export function onboardingSummary(o: {
  catalog: Catalog; skills: SkillEntry[]; work: string[]; other?: string; share: boolean;
  file: string; backup: string | null; reload: boolean;
}): string {
  const st: ProfileState = { file: o.file, profile: { work: o.work, ...(o.other ? { other: o.other } : {}) }, sharing: null,
                             catalog: o.catalog, ...fieldsFor(o.work, o.catalog), unknown: [], warnings: [] };
  const chosen = o.catalog.choices.filter(c => o.work.includes(c.id));
  const loaded = loadedSkills(o.skills, st);
  const byId = new Map(o.catalog.fields.map(f => [f.id, f]));
  const lines: string[] = [];
  lines.push("MolAgent onboarding is saved.");
  lines.push(`Your work: ${workLabels(o.work, o.other, o.catalog).join(", ")}.`);
  lines.push(st.all ? `Skills in the skill map: every skill (${loaded.length}).` : `Skills in the skill map (${loaded.length}):`);
  const shown = new Set<string>();
  for (const f of o.catalog.fields) {
    const names = fieldSkills(loaded, f).map(s => s.name);
    names.forEach(n => shown.add(n));
    if (names.length) lines.push(`  ${f.title}: ${names.join(", ")}`);
  }
  const rest = loaded.filter(s => !shown.has(s.name)).map(s => s.name);
  if (rest.length) lines.push(`  other folders: ${rest.join(", ")}`);
  for (const c of chosen) {
    if (c.all) continue;
    const has = c.fields.some(id => fieldSkills(o.skills, byId.get(id)!).length > 0);
    if (!has) lines.push(`${workLabels([c.id], o.other, o.catalog)[0]}: ${NO_SKILLS}.`);
  }
  if (!st.all) lines.push("Every other skill stays loaded: the model finds it when a request needs it.");
  lines.push(`Sharing these answers with the MolAgent team: ${o.share ? "yes" : "no"}. Nothing is sent until MolAgent adds a way to send it.`);
  lines.push(`Saved in ${o.file}${o.backup ? `; the file as it was before is in ${o.backup}` : " (there was no file before, so there is no backup)"}.`);
  lines.push(o.reload ? "The session reloads now, with this skill map." : "Run /reload to use this skill map.");
  lines.push("Next: /molagent:init");
  return lines.join("\n");
}

export function registerOnboarding(pi: ExtensionAPI, pkgRoot: string, agentDir: string): void {
  pi.registerCommand("molagent:onboarding", {
    description: "Choose the kinds of work you do; the skill map names their skills",
    handler: async (_args, ctx: any) => {
      const file = userConfigPath(agentDir);
      const say = (text: string, level: "info" | "warning" | "error" = "info") => {
        pi.sendMessage({ customType: "molagent-onboarding", content: text, display: true });
        if (level !== "info") ctx.ui.notify(text.split("\n")[0], level);
      };

      // Print and JSON mode have no dialogs: say what to run, write nothing.
      if (!ctx.hasUI) {
        const text = "molagent:onboarding asks questions, so it needs a dialog. Run /molagent:onboarding in pi's terminal " +
                     "or in the MolAgent app. Nothing was written.\n";
        (ctx.mode === "json" ? process.stderr : process.stdout).write(text);
        return;
      }

      let catalog: Catalog;
      try { catalog = readCatalog(pkgRoot); }
      catch (e: any) { say(`molagent:onboarding cannot run: ${e.message}. Nothing was written.`, "error"); return; }

      const now = readCurrent(file);
      if ("error" in now) {
        say(`molagent:onboarding wrote nothing: ${file} is not rewritten, because ${now.error}. ` +
            `Fix the file, then run /molagent:onboarding again.`, "error");
        return;
      }

      // The answers saved now, named in every title.
      const cur = isObj(now.obj.profile) && Array.isArray(now.obj.profile.work) ? now.obj.profile as Record<string, any> : null;
      const curShare = isObj(now.obj.sharing) ? now.obj.sharing : null;
      const savedWork = cur ? ` Saved now: ${workLabels(cur.work.filter((w: unknown) => typeof w === "string"),
        typeof cur.other === "string" ? cur.other : undefined, catalog).join(", ") || "nothing"}.` : "";

      // Several choices: one at a time, the list coming back without the chosen ones.
      const option = (c: CatalogChoice) => c.description ? `${c.label}: ${c.description}` : c.label;
      const chosen: string[] = [];
      let other: string | undefined;
      for (;;) {
        const left = catalog.choices.filter(c => !chosen.includes(c.id));
        const title = chosen.length === 0
          ? `What kind of work do you do? Pick one; you can add more after it.${savedWork}`
          : `What kind of work do you do? Chosen: ${workLabels(chosen, other, catalog).join(", ")}. Pick another, or Done.${savedWork}`;
        const opts = [...(chosen.length ? [DONE] : []), ...left.map(option)];
        const pick = await ctx.ui.select(title, opts);
        if (pick === undefined) return;                     // Escape: stop, write nothing
        if (pick === DONE) break;
        const c = left.find(x => option(x) === pick);
        if (!c) return;
        if (c.input) {
          const saved = cur && typeof cur.other === "string" ? ` Saved now: ${cur.other}.` : "";
          const text = await ctx.ui.input(`What else do you do? A few words, for example: polymer crystals.${saved}`, "polymer crystals");
          if (text === undefined) return;                   // Escape: stop, write nothing
          if (!text.trim()) continue;                       // nothing typed: not chosen
          other = text.trim();
        }
        chosen.push(c.id);
        if (c.all) break;                                   // everything: no more to ask
        if (chosen.length === catalog.choices.length) break;
      }

      const savedShare = curShare && typeof curShare.profile === "boolean" ? ` Saved now: ${curShare.profile ? YES : NO}.` : "";
      const share = await ctx.ui.select(
        "Share these answers with the MolAgent team, to help decide what to build next? " +
        "It helps improve MolAgent, and you can skip it: No is the default. " +
        "Only these answers would be shared, nothing else. Nothing is sent until MolAgent adds a way to send it." + savedShare,
        [NO, YES]);
      if (share === undefined) return;                      // Escape: stop, write nothing

      // Write: read the file again, back it up, set the two keys.
      const at = readCurrent(file);
      if ("error" in at) {
        say(`molagent:onboarding wrote nothing: ${file} is not rewritten, because ${at.error}. ` +
            `Fix the file, then run /molagent:onboarding again.`, "error");
        return;
      }
      const order = catalog.choices.map(c => c.id);
      const work = [...chosen].sort((a, b) => order.indexOf(a) - order.indexOf(b));
      const { date, stamp } = stamps();
      const prevShare = isObj(at.obj.sharing) ? at.obj.sharing : {};
      const keep = (k: string) => typeof prevShare[k] === "boolean" ? prevShare[k] as boolean : false;
      const values = {
        profile: { work, ...(work.includes("other") && other ? { other } : {}), date },
        sharing: { profile: share === YES, feedback: keep("feedback"), skills: keep("skills"), records: keep("records") },
      };
      let backup: string | null = null;
      try {
        if (at.raw !== null) {
          const dir = join(agentDir, "molagent", "backups");
          mkdirSync(dir, { recursive: true });
          backup = join(dir, `molagent.${stamp}.json`);
          for (let k = 2; existsSync(backup); k++) backup = join(dir, `molagent.${stamp}-${k}.json`);
          copyFileSync(file, backup);
          if (readFileSync(backup, "utf8") !== at.raw) throw new Error(`the backup ${backup} differs from the file`);
        } else {
          mkdirSync(agentDir, { recursive: true });
        }
        writeFileSync(file, at.raw === null ? JSON.stringify(values, null, 2) + "\n" : setTopLevelKeys(at.raw, values), "utf8");
      } catch (e: any) {
        say(`molagent:onboarding could not write ${file}: ${e?.message ?? e}.` +
            (backup ? ` The file as it was is in ${backup}.` : ""), "error");
        return;
      }

      let skills: SkillEntry[] = [];
      try { skills = listSkills(pkgRoot); } catch { /* the session start reports it */ }
      const canReload = typeof ctx.reload === "function";
      say(onboardingSummary({ catalog, skills, work, other: values.profile.other, share: share === YES,
                              file, backup, reload: canReload }));
      if (canReload) {
        try { await ctx.reload(); }
        catch (e: any) { try { ctx.ui.notify(`molagent: the reload failed (${e?.message ?? e}); run /reload.`, "warning"); } catch { /* stale */ } }
      }
    },
  });
}
