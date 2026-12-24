// test/init/check.mjs — the recorded machines replayed through /molagent:init (lib/init.mjs) with scripted answers.
//
//   node --experimental-strip-types test/init/check.mjs            compare each fixture with its saved outputs
//   node --experimental-strip-types test/init/check.mjs --write    save the outputs as the fixtures (after a review)
//
// A fixture is test/init/<name>/case.json:
//   { "probe": "<test/probe/fixtures/<name>>", "start": <the user's file as text, or null>,
//     "site_start": <the site.json beside the file init writes, as text, or null>,
//     "target": "user" (the default) or "project", "project": <this folder's .pi/molagent.json as text, or null>,
//     "init": <init.json before, the temporary folder as <T>>, "site": { "<file>": "<text>" },
//     "home": { "<path under HOME>": "<text>" }, "env": { more environment }, "answers": [ ... ],
//     "expect": { "status": "written", "backups": 1, "unchanged": true, "changed": ["<key>"] } }
// answers, in the order the dialogs come: {"pick": "<start of an option>"}, {"value": "<text>" or true/false},
// {"cancel": true} (Escape). Saved next to it: questions.json (every dialog: id, method, title, options),
// molagent.json and site.json (the files written, byte for byte; absent when nothing was written) and init.json (the record, with
// the temporary folder as <T>, the package folder (a replay's folder is in it) as <PKG> and the dates as <date>). Every run is also checked for: each written key has a source
// (unsourcedKeys), each backup is the file before byte for byte, and the expect fields.
// A run also gives merged (molagent.json with site.json over it, as objects; null when neither exists) and keys (the
// records of both files).
// Each run: a new temporary folder with an agent folder and a HOME, MOLAGENT_INIT_REPLAY set to the probe's record,
// so nothing of this machine is looked at but the files of the fixture.

import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
export const PKG = join(HERE, "..", "..");

/** A scripted ui: each dialog takes the next answer. A pick that matches no option fails the run. */
export function scriptedUi(answers, asked) {
  const next = (method, title, extra) => {
    const a = answers.shift();
    asked.push({ method, title, ...extra, answer: a ?? null });
    return a;
  };
  return {
    async select(title, options) {
      const a = next("select", title, { options });
      if (!a || a.cancel) return undefined;
      if (a.pick !== undefined) {
        const o = options.find(x => x.startsWith(a.pick));
        if (o === undefined) throw new Error(`no option starts with "${a.pick}" in: ${title} | ${options.join(" | ")}`);
        return o;
      }
      return a.value;
    },
    async input(title, placeholder) {
      const a = next("input", title, { placeholder });
      if (!a || a.cancel) return undefined;
      return String(a.value ?? "");
    },
    async confirm(title, message) {
      const a = next("confirm", title, { message });
      if (!a || a.cancel) return false;
      return a.value === true;
    },
  };
}

const ENV_KEYS = ["HOME", "MOLAGENT_CONFIG", "MOLAGENT_INIT_REPLAY", "PI_CODING_AGENT_DIR"];

/**
 * One fixture through runInit. opts: loadConfig (config.ts's, (cwd, agentDir) => LoadResult), pkg, keep (leave the
 * temporary folder). Returns { result, asked, written (text or null), record (normalized), messages, root }.
 */
export async function runCase(c, { loadConfig, pkg = PKG, keep = false, now = new Date(), ui = null, extra = {} } = {}) {
  const { runInit, readRecord } = await import(pathToFileURL(join(pkg, "lib", "init.mjs")).href);
  const root = mkdtempSync(join(tmpdir(), "molagent-init-"));
  const agent = join(root, "agent"), home = join(root, "home"), cwd = join(root, "work");
  for (const d of [agent, home, cwd]) mkdirSync(d, { recursive: true });
  const userFile = join(agent, "molagent.json");
  if (c.start !== null && c.start !== undefined) writeFileSync(userFile, c.start);
  for (const [f, text] of Object.entries(c.site ?? {})) {
    mkdirSync(dirname(join(agent, "molagent", "site", f)), { recursive: true });
    writeFileSync(join(agent, "molagent", "site", f), text);
  }
  for (const [f, text] of Object.entries(c.home ?? {})) {
    mkdirSync(dirname(join(home, f)), { recursive: true });
    writeFileSync(join(home, f), text);
  }
  if (c.project) { mkdirSync(join(cwd, ".pi"), { recursive: true }); writeFileSync(join(cwd, ".pi", "molagent.json"), c.project); }
  const target = c.target === "project" ? join(cwd, ".pi", "molagent.json") : userFile;
  const siteTarget = join(dirname(target), "site.json");
  if (c.site_start !== null && c.site_start !== undefined) { mkdirSync(dirname(siteTarget), { recursive: true }); writeFileSync(siteTarget, c.site_start); }
  if (c.init) {
    mkdirSync(join(agent, "molagent"), { recursive: true });
    writeFileSync(join(agent, "molagent", "init.json"), JSON.stringify(c.init, null, 2).split("<T>").join(root) + "\n");
  }
  const saved = Object.fromEntries(ENV_KEYS.map(k => [k, process.env[k]]));
  const replay = join(pkg, "test", "probe", "fixtures", c.probe, "record");
  process.env.HOME = home;
  delete process.env.MOLAGENT_CONFIG;
  process.env.MOLAGENT_INIT_REPLAY = replay;
  process.env.PI_CODING_AGENT_DIR = agent;
  const answers = JSON.parse(JSON.stringify(c.answers ?? []));
  const asked = [], messages = [];
  let result;
  try {
    result = await runInit({
      pkgRoot: pkg, agentDir: agent, cwd, target: c.target ?? "user", userFile,
      loadConfig: () => loadConfig(cwd, agent),
      ui: (ui ?? scriptedUi)(answers, asked), say: (text, level = "info") => messages.push({ level, text }),
      env: { ...process.env, ...(c.env ?? {}) }, reload: null, now, ...extra,
    });
  } finally {
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
  }
  const norm = s => s.split(root).join("<T>").split(resolve(pkg)).join("<PKG>");
  const after = existsSync(target) ? readFileSync(target, "utf8") : null;
  const written = result.status === "written" ? after : null;
  const siteAfter = existsSync(siteTarget) ? readFileSync(siteTarget, "utf8") : null;
  const rec = readRecord(agent);
  const record = JSON.parse(norm(JSON.stringify(rec)).replace(/"(date|time)":"[^"]*"/g, '"$1":"<$1>"'));
  const bdir = join(agent, "molagent", "backups");
  const backups = existsSync(bdir) ? readdirSync(bdir).sort() : [];
  const out = {
    result, messages: messages.map(m => ({ ...m, text: norm(m.text) })), root, agent, home, cwd, userFile, target,
    asked: asked.map((a, i) => JSON.parse(norm(JSON.stringify({ id: result.asked[i]?.id ?? null, ...a })))),
    written: written === null ? null : norm(written),
    siteWritten: result.status === "written" && siteAfter !== null ? norm(siteAfter) : null, siteTarget, siteAfter,
    merged: after === null && siteAfter === null ? null : mergeObj(parseOr(after), parseOr(siteAfter)),
    keys: { ...(rec.files?.[target]?.keys ?? {}), ...(rec.files?.[siteTarget]?.keys ?? {}) },
    after, recordRaw: rec, record, left: answers.length,
    backups, backupTexts: backups.map(b => readFileSync(join(bdir, b), "utf8")),
  };
  if (!keep) rmSync(root, { recursive: true, force: true });
  return out;
}

/** A file's text as an object: {} when it is null or does not parse. */
function parseOr(text) {
  try { return text === null ? {} : JSON.parse(text); } catch { return {}; }
}

/** b over a, object by object. */
function mergeObj(a, b) {
  const isObj = v => v !== null && typeof v === "object" && !Array.isArray(v);
  const out = { ...a };
  for (const [k, v] of Object.entries(b)) out[k] = isObj(v) && isObj(out[k]) ? mergeObj(out[k], v) : v;
  return out;
}

/** The fixtures: test/init/<name>/case.json. */
export function fixtureNames(pkg = PKG) {
  const d = join(pkg, "test", "init");
  return readdirSync(d, { withFileTypes: true }).filter(e => e.isDirectory() && existsSync(join(d, e.name, "case.json")))
    .map(e => e.name).sort();
}

const save = (f, text) => writeFileSync(f, text);

/**
 * What a run broke of the fixture's promises: a written key with no source (check g), a backup that is not the file
 * before, an expect field (status, backups, unchanged, changed) not met. [] when none.
 */
export function caseProblems(c, run, unsourcedKeys) {
  const out = [];
  const startText = c.target === "project" ? (c.project ?? null) : (c.start ?? null);
  const e = c.expect ?? {};
  if (e.status && run.result.status !== e.status) out.push(`status ${run.result.status}, expected ${e.status}`);
  if (e.backups !== undefined && run.backups.length !== e.backups) out.push(`${run.backups.length} backups, expected ${e.backups}`);
  if (e.unchanged && run.after !== startText) out.push("the file changed");
  if (e.changed) {
    const got = run.result.changes.filter(x => x.how === "changed").map(x => x.key).sort().join(",");
    if (got !== [...e.changed].sort().join(",")) out.push(`changed keys: ${got || "none"}, expected ${e.changed.join(",")}`);
  }
  const siteStart = c.site_start ?? null;
  run.backups.forEach((b, i) => { if (run.backupTexts[i] !== (/^site\./.test(b) ? siteStart : startText)) out.push(`the backup ${b} differs from its file before`); });
  if (run.result.status === "written") {
    const obj = text => { try { return text === null ? {} : JSON.parse(text); } catch { return {}; } };
    const before = { ...obj(startText), ...obj(siteStart) };
    const missing = [...(run.after === null ? [] : unsourcedKeys(JSON.parse(run.after), before, run.recordRaw, run.target)),
                     ...(run.siteAfter === null ? [] : unsourcedKeys(JSON.parse(run.siteAfter), before, run.recordRaw, run.siteTarget))];
    if (missing.length) out.push(`keys with no source: ${missing.join(", ")}`);
  } else if (run.after !== startText || run.siteAfter !== siteStart) {
    out.push(`nothing was to be written (${run.result.status}), but a file changed`);
  }
  return out;
}
const questionsText = asked => JSON.stringify(asked.map(({ answer, ...q }) => q), null, 1) + "\n";

/** Run every fixture and compare with its saved outputs (write: save them). [{ name, ok, problems[], run }] */
export async function checkFixtures({ loadConfig, pkg = PKG, write = false } = {}) {
  const { unsourcedKeys } = await import(pathToFileURL(join(pkg, "lib", "init.mjs")).href);
  const out = [];
  for (const name of fixtureNames(pkg)) {
    const dir = join(pkg, "test", "init", name);
    const c = JSON.parse(readFileSync(join(dir, "case.json"), "utf8"));
    const problems = [];
    let run;
    try { run = await runCase(c, { loadConfig, pkg }); } catch (e) { out.push({ name, ok: false, problems: [`the run failed: ${e.stack ?? e}`] }); continue; }
    if (run.left) problems.push(`${run.left} answers were not used`);
    problems.push(...caseProblems(c, run, unsourcedKeys));
    const got = { "questions.json": questionsText(run.asked), "init.json": JSON.stringify(run.record, null, 1) + "\n" };
    if (run.written !== null) got["molagent.json"] = run.written;
    if (run.siteWritten !== null) got["site.json"] = run.siteWritten;
    if (write) {
      for (const [f, text] of Object.entries(got)) save(join(dir, f), text);
      for (const f of ["molagent.json", "site.json"]) if (!(f in got) && existsSync(join(dir, f))) rmSync(join(dir, f));
    } else {
      for (const [f, text] of Object.entries(got)) {
        const p = join(dir, f);
        if (!existsSync(p)) problems.push(`${f}: no saved copy`);
        else if (readFileSync(p, "utf8") !== text) problems.push(`${f}: differs from the saved copy`);
      }
      for (const f of ["molagent.json", "site.json"]) if (!(f in got) && existsSync(join(dir, f))) problems.push(`${f}: saved, but nothing was written`);
    }
    out.push({ name, ok: problems.length === 0, problems, run });
  }
  return out;
}

async function main() {
  const write = process.argv.includes("--write");
  const { loadConfig } = await import(pathToFileURL(join(PKG, "extension", "config.ts")).href);
  const res = await checkFixtures({ loadConfig, write });
  let fail = 0;
  for (const r of res) {
    console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name}${r.run ? `  (${r.run.result.status}, ${r.run.asked.length} dialogs)` : ""}`);
    for (const p of r.problems) console.log(`      ${p}`);
    if (!r.ok) fail++;
  }
  console.log(`${res.length - fail} passed, ${fail} failed${write ? " (written)" : ""}`);
  return fail ? 1 : 0;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  main().then(c => { process.exitCode = c; }, e => { console.error(e); process.exitCode = 1; });
}
