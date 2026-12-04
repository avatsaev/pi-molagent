// skills_view.mjs — the package's skills, and the view: one link per skill, <view>/<name> -> its folder.
// Plain Node (ESM, node: modules only), used by the extension, the tests and a shell.
//
//   node lib/skills_view.mjs list [--pkg <root>]             every skill, as JSON
//   node lib/skills_view.mjs build <viewDir> [--pkg <root>]  write the view; prints what it did, as JSON
//
// <root> defaults to the package that holds this file.

import { createHash, randomBytes } from "node:crypto";
import { existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, readlinkSync, realpathSync,
         renameSync, rmSync, symlinkSync } from "node:fs";
import { dirname, join, relative, isAbsolute, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const PACKS = "packs";
const TMP = /^\.[a-z0-9-]+\.tmp-/;

/** The package that holds this file. */
export function ownPackage() {
  return dirname(dirname(realpathSync(fileURLToPath(import.meta.url))));
}

/** name and metadata.requires of a SKILL.md frontmatter. */
function frontmatter(text) {
  const lines = text.replace(/\r/g, "").split("\n");
  if (lines[0] !== "---") return {};
  const out = {};
  let block = null;
  for (const ln of lines.slice(1)) {
    if (ln === "---") break;
    const top = /^([A-Za-z-]+):\s*(.*)$/.exec(ln);
    if (top) {
      block = top[2] === "" ? top[1] : null;
      if (top[1] === "name") out.name = top[2].trim();
      continue;
    }
    const sub = /^\s+([A-Za-z-]+):\s*(.*)$/.exec(ln);
    if (sub && block === "metadata" && sub[1] === "requires") out.requires = sub[2].trim().split(/\s+/).filter(Boolean);
  }
  return out;
}

/**
 * Every packs/<field>/<pack>/<skill>/SKILL.md of the package, sorted by name:
 * [{ name, dir, field, pack, requires }]. The name is the frontmatter name and must equal the
 * folder name; two skills of one name are an error.
 */
export function listSkills(pkgRoot) {
  const root = join(pkgRoot, PACKS);
  const dirs = d => existsSync(d) ? readdirSync(d, { withFileTypes: true })
    .filter(e => e.isDirectory() && !e.name.startsWith(".")).map(e => e.name).sort() : [];
  const skills = [], seen = new Map(), errors = [];
  for (const field of dirs(root)) {
    for (const pack of dirs(join(root, field))) {
      for (const folder of dirs(join(root, field, pack))) {
        const dir = join(root, field, pack, folder);
        const md = join(dir, "SKILL.md");
        if (!existsSync(md)) continue;
        const fm = frontmatter(readFileSync(md, "utf8"));
        if (fm.name !== folder) {
          errors.push(`${md}: name ${JSON.stringify(fm.name ?? null)} is not the folder name ${JSON.stringify(folder)}`);
          continue;
        }
        if (seen.has(folder)) {
          errors.push(`two skills named ${folder}: ${seen.get(folder)} and ${dir}`);
          continue;
        }
        seen.set(folder, dir);
        skills.push({ name: folder, dir, field, pack, requires: fm.requires ?? [] });
      }
    }
  }
  if (errors.length) throw new Error(`skills of ${pkgRoot}: ${errors.join("; ")}`);
  return skills.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
}

/**
 * The view's place for a package: <agentDir>/molagent/active-skills when the package sits inside
 * the agent folder (the installed package), else active-skills-<first 8 hex of sha256(package root)>.
 */
export function viewDirFor(agentDir, pkgRoot) {
  const real = p => { try { return realpathSync(p); } catch { return resolve(p); } };
  const pkg = real(pkgRoot), agent = real(agentDir);
  const rel = relative(agent, pkg);
  const inside = rel !== "" && !rel.startsWith("..") && !isAbsolute(rel);
  const name = inside ? "active-skills"
    : `active-skills-${createHash("sha256").update(pkg).digest("hex").slice(0, 8)}`;
  return join(agentDir, "molagent", name);
}

/**
 * Write the view: viewDir/<name> -> the skill's folder, one link per listed skill. Each link is
 * written under a temporary name and renamed into place. Links of names no longer listed are
 * removed; anything else in viewDir is left alone and reported.
 * Returns { viewDir, links, written, removed, foreign }.
 */
export function buildView(viewDir, pkgRoot) {
  const skills = listSkills(pkgRoot);
  mkdirSync(viewDir, { recursive: true });
  const written = [], removed = [], foreign = [];
  const names = new Set(skills.map(s => s.name));
  for (const s of skills) {
    const at = join(viewDir, s.name);
    let st = null;
    try { st = lstatSync(at); } catch { /* absent */ }
    if (st && !st.isSymbolicLink()) { foreign.push(s.name); continue; }
    if (st && readlinkSync(at) === s.dir) continue;
    const tmp = join(viewDir, `.${s.name}.tmp-${process.pid}-${randomBytes(4).toString("hex")}`);
    symlinkSync(s.dir, tmp, "dir");
    try { renameSync(tmp, at); } catch (e) { rmSync(tmp, { force: true }); throw e; }
    written.push(s.name);
  }
  for (const e of readdirSync(viewDir, { withFileTypes: true })) {
    if (names.has(e.name) || TMP.test(e.name)) continue;
    if (e.isSymbolicLink()) {
      rmSync(join(viewDir, e.name), { force: true });
      removed.push(e.name);
    } else {
      foreign.push(e.name);
    }
  }
  return { viewDir, links: skills.length, written, removed, foreign: foreign.sort() };
}

// ─── command line ─────────────────────────────────────────────────────────────
function main(argv) {
  const usage = "usage: node lib/skills_view.mjs list [--pkg <root>] | build <viewDir> [--pkg <root>]";
  const args = [...argv];
  let pkg = ownPackage();
  const i = args.indexOf("--pkg");
  if (i >= 0) {
    if (!args[i + 1]) { console.error(usage); return 2; }
    pkg = resolve(args[i + 1]);
    args.splice(i, 2);
  }
  try {
    if (args[0] === "list" && args.length === 1) {
      console.log(JSON.stringify(listSkills(pkg), null, 2));
      return 0;
    }
    if (args[0] === "build" && args.length === 2) {
      const r = buildView(resolve(args[1]), pkg);
      console.log(JSON.stringify(r, null, 2));
      return 0;
    }
  } catch (e) {
    console.error(`ERROR: ${e.message}`);
    return 1;
  }
  console.error(usage);
  return 2;
}

const self = fileURLToPath(import.meta.url);
if (process.argv[1] && realpathSync(resolve(process.argv[1])) === realpathSync(self)) {
  process.exitCode = main(process.argv.slice(2));
}
