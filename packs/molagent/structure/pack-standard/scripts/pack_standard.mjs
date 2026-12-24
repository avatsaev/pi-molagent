#!/usr/bin/env node
// pack_standard.mjs — fields and packs (skill pack-standard): the user's own pack, for a program no pack covers or
// for a group of the user's skills, and the check of the structure of fields and packs. Plain Node; it starts only
// lib/probe.py, lib/jobscripts.py and lib/rules_check.py (standard-library Python) and, for the check of a program,
// lib/check_job.py here or in a job.
//
//   covered <word>                                   is the program in a pack already
//   name <skill>                                     may a new skill of the user take this name
//   draft --id <id> --name <Name> --licence <l> --commands <c,c> [--modules <m,m>] --check <cmd> --version <regex>
//         --install <file> [--runs job|here]         the tools file, in the work folder
//   find --id <id> [--home] [--folder <dir>]...      where the program is: config, PATH, modules, conda, job scripts
//   check --id <id> [--submit] [--wait <s>]          its check: here, or in a short batch job after the user's yes
//   result --id <id>                                 the check job's result, once it has ended
//   fields                                           the fields to offer: the shipped ones first, then the user's own
//   write --id <id> --field <field> --pack <pack> --about <text> [--place <n>]
//                                                    the program's pack: tools/<id>.md, pack.json, README.md
//   pack --field <field> --pack <pack> --about <text> [--title <text>]
//                                                    a pack with no program: pack.json, README.md
//   add-skill --pack <field>/<pack> --name <skill>   a skill of the user's, in <agent folder>/skills/<skill>/, joins the pack
//   structure [--root <dir>]                         the structure of the package's fields and packs (--root: a
//                                                    development copy of the package) and of the user's own packs
//
// Every command takes --agent <dir> (default $PI_CODING_AGENT_DIR, else ~/.pi/agent). The work folder is
// <agent folder>/molagent/pack-standard/<id>/; the pack is <agent folder>/molagent/packs/<field>/<pack>/.

import { execFile, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, readdirSync, realpathSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join, resolve, sep } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const ID = /^[a-z0-9]+(-[a-z0-9]+)*$/;
// a name, a title or what a pack covers: one line of plain text (a README's heading and first line hold it)
const TEXT = /^[^\u0000-\u001f|`{}\\]{1,200}$/;
const plain = v => TEXT.test(v) && !/: | #/.test(v) && !/[:\s]$/.test(v);
const TEXT_RULE = "one line of at most 200 characters, without | ` { } \\, \": \" or \" #\", not ending in : or a space";

function packageRoot() {
  let d = dirname(realpathSync(fileURLToPath(import.meta.url)));
  for (;;) {
    if (existsSync(join(d, "lib", "tools.mjs"))) return d;
    if (dirname(d) === d) break;
    d = dirname(d);
  }
  const env = process.env.MOLAGENT_PKG_ROOT;
  if (env && existsSync(join(env, "lib", "tools.mjs"))) return env;
  console.log("ERROR: no molagent package above this script, and MOLAGENT_PKG_ROOT names none");
  process.exit(2);
}

function args(argv) {
  const o = { _: [], folder: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (!a.startsWith("--")) { o._.push(a); continue; }
    const k = a.slice(2);
    if (["home", "submit"].includes(k)) { o[k] = true; continue; }
    const v = argv[++i];
    if (v === undefined) usage(`${a} needs a value`);
    if (k === "folder") o.folder.push(v); else o[k] = v;
  }
  return o;
}

function usage(why) {
  console.log(`ERROR: ${why}`);
  console.log("usage: pack_standard.mjs covered|name|draft|find|check|result|fields|write|pack|add-skill|structure ... (the head of this file)");
  process.exit(2);
}

const PKG = packageRoot();
const lib = n => import(pathToFileURL(join(PKG, "lib", n)).href);
const T = await lib("tools.mjs");
const SV = await lib("skills_view.mjs");
const ST = await lib("status.mjs");
const IN = await lib("init.mjs");
const CJ = await lib("checkjob.mjs");
const PA = await lib("partitions.mjs");
const US = await lib("user_skills.mjs");
const LY = await lib("layers.mjs");

const o = args(process.argv.slice(2));
const cmd = o._[0];
const AGENT = o.agent ? resolve(o.agent) : US.agentDirOf();
const keyBase = id => `binaries.${id.replace(/-/g, "_")}`;
const workDir = id => join(AGENT, "molagent", "pack-standard", id);
const draftFile = id => join(workDir(id), "tools", `${id}.md`);
const list = v => String(v ?? "").split(/[,\s]+/).filter(Boolean);
const need = k => { if (o[k] === undefined || o[k] === "") usage(`--${k} is needed`); return o[k]; };
const get = (obj, key) => key.split(".").reduce((n, k) => (n && typeof n === "object" && Object.hasOwn(n, k) ? n[k] : undefined), obj);
const readJson = f => { try { return JSON.parse(readFileSync(f, "utf8")); } catch { return null; } };
const writeJson = (f, v) => { mkdirSync(dirname(f), { recursive: true }); writeFileSync(f, JSON.stringify(v, null, 1) + "\n"); };

/** The config in effect: the session's merged config, else the user's file ($MOLAGENT_CONFIG, else molagent.json) with
 * the site.json beside it. */
function config() {
  const eff = process.env.MOLAGENT_EFFECTIVE_CONFIG;
  if (eff && existsSync(eff)) return readJson(eff) ?? {};
  return IN.readConfigPair(process.env.MOLAGENT_CONFIG || join(AGENT, "molagent.json")).obj ?? {};
}

function shippedSkills() { return new Set(SV.scanSkills(PKG).skills.map(s => s.name)); }

/** A skill name for the user's pack: FREE, SHIPPED (a shipped skill: make it mine), TAKEN or BAD_NAME. */
function nameState(name) {
  if (!ID.test(name) || name.length > 64) return { state: "BAD_NAME", why: "lowercase letters, digits and single hyphens, at most 64 characters" };
  if (name === "rules") return { state: "TAKEN", why: "rules is the log's name for the problems with the rules: a skill takes another name" };
  if (shippedSkills().has(name)) {
    return { state: "SHIPPED", why: `${name} is a shipped skill; a change of it is an own version: skill-standard, make it mine (node lib/user_skills.mjs mine ${name})` };
  }
  const base = name.endsWith(SV.LOCAL) ? name.slice(0, -SV.LOCAL.length) : null;
  if (base && shippedSkills().has(base)) {
    return { state: "SHIPPED", why: `${name} is the name of your local version of the shipped skill ${base}: skill-standard, make it mine (node lib/user_skills.mjs mine ${base})` };
  }
  if (existsSync(join(SV.userSkillsDir(AGENT), name))) return { state: "TAKEN", why: `${join(SV.userSkillsDir(AGENT), name)} exists already` };
  return { state: "FREE" };
}

function readDraft(id) {
  if (!ID.test(id)) usage(`--id ${id}: lowercase letters, digits and single hyphens`);
  const f = draftFile(id);
  if (!existsSync(f)) { console.log(`STATE=NO_DRAFT FILE=${f}`); console.log(`run draft --id ${id} first`); process.exit(3); }
  return T.readTool(f, `${id}.md`);
}

function placeText(set) { return Object.entries(set ?? {}).map(([k, v]) => `${k}=${v}`).join(" "); }

// ─── covered, name ───────────────────────────────────────────────────────────

if (cmd === "covered") {
  const w = String(o._[1] ?? "").toLowerCase();
  if (!w) usage("covered <word>");
  const hit = T.listTools(PKG, AGENT).find(t => t.id === w || t.name.toLowerCase() === w || t.commands.includes(w) ||
                                              t.name.toLowerCase().split(/[\s/()-]+/).includes(w));
  if (hit && !hit.user_pack) {
    const sk = SV.scanSkills(PKG).skills.filter(s => s.requires.includes(hit.id) || (s.optional ?? []).includes(hit.id) || s.name === hit.id).map(s => s.name);
    console.log(`STATE=COVERED ID=${hit.id} GUIDE=${hit.file}`);
    console.log(`${hit.name} is a program of the package (tools/${hit.id}.md); skills: ${sk.join(", ") || "none"}`);
    process.exit(3);
  }
  if (hit) {
    console.log(`STATE=MINE ID=${hit.id} PACK=${hit.user_pack} GUIDE=${hit.file}`);
    console.log(`${hit.name} is in your own pack ${hit.user_pack}; its README is ${join(T.userPacksDir(AGENT), hit.user_pack, "README.md")}`);
    process.exit(5);
  }
  const sk = shippedSkills();
  if (sk.has(w)) { console.log(`STATE=COVERED SKILL=${w}`); console.log(`${w} is a shipped skill`); process.exit(3); }
  console.log(`STATE=NOT_COVERED WORD=${w}`);
  process.exit(0);
}

if (cmd === "name") {
  const n = String(o._[1] ?? "");
  if (!n) usage("name <skill>");
  const r = nameState(n);
  console.log(`STATE=${r.state} NAME=${n}`);
  if (r.why) console.log(r.why);
  if (r.state === "BAD_NAME") process.exit(2);
  if (r.state === "SHIPPED") process.exit(4);
  if (r.state === "TAKEN") process.exit(5);
  process.exit(0);
}

// ─── draft ───────────────────────────────────────────────────────────────────

if (cmd === "draft") {
  const id = need("id");
  if (!ID.test(id)) usage(`--id ${id}: lowercase letters, digits and single hyphens`);
  const known = T.listTools(PKG, AGENT).find(t => t.id === id);
  if (known && !known.user_pack) { console.log(`STATE=SHIPPED ID=${id} GUIDE=${known.file}`); console.log(`the package has tools/${id}.md`); process.exit(4); }
  if (known) { console.log(`STATE=MINE ID=${id} PACK=${known.user_pack}`); console.log(`your pack ${known.user_pack} has ${id} already`); process.exit(5); }
  const commands = list(need("commands")), modules = list(o.modules);
  const pre = [];
  if (!plain(need("name"))) pre.push(`--name: ${TEXT_RULE}`);
  const cp = T.userCheckProblem(need("check"));
  if (cp) pre.push(`--check ${need("check")}: ${cp}`);
  if (commands.some(c => !/^[A-Za-z0-9_.+-]+$/.test(c))) pre.push("--commands: command names only (letters, digits, _ . + -)");
  if (modules.some(m => !/^[A-Za-z0-9_.+/-]+$/.test(m))) pre.push("--modules: module name prefixes only (letters, digits, _ . + - /)");
  if (pre.length) { for (const p of pre) console.log(`PROBLEM ${p}`); console.log("STATE=BAD_DRAFT"); process.exit(1); }
  const install = readFileSync(need("install"), "utf8").trim();
  const runs = o.runs ?? "job";
  if (!["job", "here"].includes(runs)) usage("--runs is job or here");
  const k = keyBase(id);
  const config = [k, ...(modules.length ? [`${k}_module`] : [])];
  const fm = [["id", id], ["name", need("name")], ["kind", "program"], ["licence", need("licence")], ["config", config.join(" ")],
              ["commands", commands.join(" ")], ["modules", modules.join(" ") || "none"], ["conda", "none"],
              ["check", need("check")], ["version", need("version")], ["runs", runs]];
  const text = ["---", ...fm.map(([a, b]) => `${a}: ${b}`), "---", "",
    "## Find", "",
    `1. Config: \`${k}\`, the path of \`${commands[0]}\` (or a command name, looked up on PATH)${modules.length ? `; \`${k}_module\`, the module that provides it` : ""}.`,
    `2. PATH: ${commands.map(c => `\`${c}\``).join(", ")}.`,
    ...(modules.length ? [`3. Modules: a module whose name starts with ${modules.map(m => `\`${m}\``).join(" or ")} (\`module avail ${modules[0]}\`).`] : []),
    `${modules.length ? 4 : 3}. The job scripts that start it, with the module they load first.`, "",
    "## Check", "",
    `\`${need("check").replace("{exe}", commands[0])}\` starts it and prints its version; the version is read with \`${need("version")}\`.`,
    runs === "job" ? "It runs where the jobs run: on a login node of a cluster, inside a short batch job." : "It runs on this machine.", "",
    "## Install", "", install, "",
    "## Config", "",
    "| key | holds | example |", "|---|---|---|",
    `| \`${k}\` | the path of \`${commands[0]}\`, or a command on PATH | \`${commands[0]}\` |`,
    ...(modules.length ? [`| \`${k}_module\` | the module that provides it | \`${modules[0]}\` |`] : []), ""].join("\n");
  const f = draftFile(id);
  mkdirSync(dirname(f), { recursive: true });
  writeFileSync(f, text);
  const probs = T.toolTextProblems(`${id}.md`, text, new Set(T.listTools(PKG, AGENT).map(t => t.id).concat(id)));
  for (const p of probs) console.log(`PROBLEM ${p}`);
  if (probs.length) { console.log(`STATE=BAD_DRAFT FILE=${f}`); process.exit(1); }
  console.log(`STATE=DRAFTED FILE=${f} KEYS=${config.join(",")}`);
  process.exit(0);
}

// ─── find ────────────────────────────────────────────────────────────────────

function runJson(py, argv, timeoutMs) {
  return new Promise(res => execFile(py, argv, { encoding: "utf8", timeout: timeoutMs, maxBuffer: 32 << 20 }, (err, out, errText) => {
    try { res({ json: JSON.parse(out) }); } catch { res({ error: String(errText || err?.message || "no output").trim().split("\n").pop() }); }
  }));
}

async function probeNow(modules) {
  const replay = process.env.MOLAGENT_INIT_REPLAY || null;
  const r = await IN.runProbe(PKG, { replay, modules, python: config()?.binaries?.python || "python3" });
  return { probe: r.json ?? null, error: r.error ?? null, replay };
}

if (cmd === "find") {
  const tool = readDraft(need("id"));
  const cfg = config();
  const { probe, error, replay } = await probeNow(tool.modules);
  if (!probe) { console.log(`ERROR: lib/probe.py: ${error}`); process.exit(1); }
  const py = cfg?.binaries?.python || "python3";
  const sargs = [join(PKG, "lib", "jobscripts.py"), "--json", "--tools", dirname(draftFile(tool.id))];
  if (o.home) sargs.push("--home", homedir(), "--depth", String(IN.HOME_SCAN.depth));
  for (const f of o.folder) sargs.push("--folder", resolve(f));
  if (existsSync(IN.siteDir(AGENT))) sargs.push(IN.siteDir(AGENT));
  const evr = (o.home || o.folder.length || existsSync(IN.siteDir(AGENT))) ? await runJson(py, sargs, 90000) : { json: { scripts: [] } };
  const ev = evr.json ?? { scripts: [] };
  const hit = replay ? null : tool.commands.map(c => ST.which(c)).find(Boolean);
  const state = hit ? { state: "found", path: hit, source: "PATH" } : { state: "missing" };
  const c = IN.programCandidates(tool, { state, probe, ev, live: !replay, home: homedir(), modulesForJobs: true });
  const where = CJ.checkWhere(probe);
  const set = Object.fromEntries(tool.config.filter(k => typeof get(cfg, k) === "string").map(k => [k, get(cfg, k)]));
  const places = [...(Object.keys(set).length ? [{ set, label: `the config (${placeText(set)})`, source: { kind: "config" } }] : []), ...c.offered];
  writeJson(join(workDir(tool.id), "places.json"), { places, skipped: c.skipped, where, cluster: CJ.probeCluster(probe),
            host: probe?.host?.short ?? null, replay, scripts: (ev.scripts ?? []).length, jobscripts_error: evr.error ?? null });
  console.log(`looked at: the config, PATH (${tool.commands.join(", ")}), modules (${tool.modules.join(", ") || "none named"}; ` +
              `module system here: ${probe?.modules?.system ?? "not seen"}), conda environments, ` +
              `${(ev.scripts ?? []).length} job scripts${evr.error ? ` (jobscripts.py: ${evr.error})` : ""}`);
  places.forEach((p, i) => console.log(`PLACE ${i + 1}: ${p.label} SET ${placeText(p.set)}`));
  for (const s of c.skipped) console.log(`SKIPPED ${s}`);
  console.log(`CHECK=${where}`);
  if (places.length) { console.log(`STATE=FOUND N=${places.length}`); process.exit(0); }
  if (where === "job") {
    console.log("STATE=LOOK_IN_JOB");
    console.log("nothing here; the check job looks on a compute node, where the module system and the job's PATH are");
    process.exit(0);
  }
  console.log("STATE=NOT_FOUND");
  process.exit(3);
}

// ─── check, result ───────────────────────────────────────────────────────────

function report(tool, res) {
  const mine = (res?.checks ?? []).filter(c => c.tool === tool.id);
  const where = res?.where === "job" ? `in job ${res.job?.id ?? "?"} on ${res.host}` : `here on ${res?.host}`;
  console.log(`the check ran ${where}${res?.stopped ? `; ${res.stopped}` : ""}`);
  mine.forEach((c, i) => console.log(`CHECK ${i + 1}: ${c.ok ? "ok" : "failed"} ${c.label} SET ${placeText(c.set)} EXE=${c.exe ?? "-"} ` +
                                     `VERSION=${c.version ?? "-"}${c.why ? ` WHY=${c.why}` : ""}`));
  const ok = mine.filter(c => c.ok);
  writeJson(join(workDir(tool.id), "checked.json"), { where: res?.where, host: res?.host, job: res?.job ?? null, ended: res?.ended,
            passed: ok.map(c => ({ set: c.set, label: c.label, exe: c.exe, version: c.version })) });
  if (res?.refused) { console.log(`STATE=NO_CHECK WHY=${res.refused}`); process.exit(3); }
  if (ok.length) { console.log(`STATE=PASSED N=${ok.length}`); process.exit(0); }
  console.log("STATE=FAILED");
  process.exit(3);
}

if (cmd === "check") {
  const tool = readDraft(need("id"));
  const cfg = config();
  const pl = readJson(join(workDir(tool.id), "places.json"));
  if (!pl) { console.log(`STATE=NO_PLACES`); console.log(`run find --id ${tool.id} first`); process.exit(3); }
  const { probe } = await probeNow([]);
  const where = CJ.checkWhere(probe);
  if (where === "none" || where === "signs") {
    console.log(`STATE=NO_CHECK WHY=${where === "signs" ? "a scheduler is on this machine but not on PATH" : "molagent submits to no scheduler of this machine"}`);
    process.exit(3);
  }
  const offered = { [tool.id]: pl.places.filter(p => p.source?.kind !== "config").map(p => ({ set: p.set, label: p.label })) };
  const plan = CJ.buildPlan({ needed: [{ tool }], cfg, offered, probe: true, cluster: CJ.probeCluster(probe), pkg: ST.packageInfo(PKG) });
  const dir = join(workDir(tool.id), "check");
  const python = cfg?.binaries?.python || "python3";
  if (where === "job") {
    const jp = PA.jobPartition(cfg, probe);
    if (!jp.partition) { console.log(`STATE=NO_CHECK WHY=${jp.why}`); process.exit(3); }
    const acct = get(cfg, "runner.slurm.account"), qos = get(cfg, "runner.slurm.qos");
    const submitter = get(cfg, "runner.slurm.submitter") || "sbatch";
    const request = [acct ? `account ${acct}` : "the default account", `partition ${jp.partition}`, ...(qos ? [`qos ${qos}`] : []),
                     `1 core, ${CJ.CHECK_MINUTES} minutes`].join(", ");
    if (!o.submit) {
      console.log(`STATE=ASK_JOB REQUEST=${request}`);
      console.log(`CHECK_LINE=${tool.check}`);
      console.log(`the check of ${tool.name} runs on a compute node: one batch job (${submitter}, ${request}) that runs only ` +
                  `lib/probe.py and, for each place found, the check line \`${tool.check}\` with {exe} the place's ${tool.commands.join(" or ")}; its files go to ${dir}`);
      process.exit(0);
    }
    rmSync(dir, { recursive: true, force: true });
    mkdirSync(dir, { recursive: true });
    writeJson(join(dir, "plan.json"), plan);
    writeFileSync(join(dir, "check.sh"), CJ.jobScript({ dir, pkgRoot: PKG, account: acct, partition: jp.partition, qos, python }), { mode: 0o755 });
    const sub = await CJ.submitCheck({ submitter, dir });
    if (sub.error) { console.log(`STATE=NO_CHECK WHY=${sub.error}`); process.exit(3); }
    console.log(`JOB=${sub.id} DIR=${dir}`);
    const w = await CJ.waitForResult({ dir, id: sub.id, waitS: Number(o.wait ?? CJ.WAIT_S) });
    if (w.state === "waiting") { console.log(`STATE=WAITING JOB=${sub.id}`); console.log(`run result --id ${tool.id} later`); process.exit(6); }
    if (w.state === "failed" && !w.result) { console.log(`STATE=NO_CHECK WHY=the job ended without a result (${w.why})`); process.exit(3); }
    report(tool, w.result);
  }
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });
  writeJson(join(dir, "plan.json"), plan);
  const h = await CJ.runHere({ pkgRoot: PKG, dir, python });
  if (!h.result) { console.log(`STATE=NO_CHECK WHY=${h.error ?? "no result"}`); process.exit(3); }
  report(tool, h.result);
}

if (cmd === "result") {
  const tool = readDraft(need("id"));
  const res = CJ.readResult(join(workDir(tool.id), "check"));
  if (!res) { console.log(`STATE=WAITING DIR=${join(workDir(tool.id), "check")}`); process.exit(6); }
  report(tool, res);
}

// ─── write, pack, add-skill ──────────────────────────────────────────────────

function fill(text, v) { return text.replace(/\{\{(\w+)\}\}/g, (_, k) => v[k] ?? ""); }
const DATA = join(dirname(dirname(fileURLToPath(import.meta.url))), "data");

function skillCheck(dir) {
  const r = spawnSync("python3", ["-B", "-I", join(PKG, "packs", "molagent", "skills", "skill-standard", "scripts", "skill_check.py"), dir], { encoding: "utf8" });
  return { ok: r.status === 0, text: (r.stdout || r.stderr || "").trim() };
}

/** rules-standard's check of a README.md (lib/rules_check.py): { ok, text }. */
function readmeCheck(file) {
  const r = spawnSync("python3", ["-B", "-I", join(PKG, "lib", "rules_check.py"), file], { encoding: "utf8", env: { ...process.env, MOLAGENT_PKG_ROOT: PKG } });
  return { ok: r.status === 0, text: (r.stdout || r.stderr || "").trim() };
}

function packOf(field, pack) {
  if (!ID.test(field) || !ID.test(pack)) usage("--field and --pack: lowercase letters, digits and single hyphens");
  if (existsSync(join(PKG, "packs", field, pack))) {
    console.log(`STATE=SHIPPED PACK=${field}/${pack}`);
    console.log(`the package has the pack ${field}/${pack}; your own rules for it go in ${join(T.userPacksDir(AGENT), field, pack, "README.md")}, through rules-standard`);
    process.exit(4);
  }
  return join(T.userPacksDir(AGENT), field, pack);
}

/** The README.md of a new pack: its title, what it covers, the mark where molagent adds the pack's skills. */
function packReadme(title, about) { return fill(readFileSync(join(DATA, "readme_pack.md"), "utf8"), { title, about }); }

/** The README.md with a part added before the mark of the pack's skills (at its end when it has no mark). */
function withPart(readme, part) {
  const at = readme.indexOf(LY.SKILLS_MARK);
  if (at < 0) return `${readme.trimEnd()}\n\n${part.trimEnd()}\n`;
  return `${readme.slice(0, at)}${part.trimEnd()}\n\n${readme.slice(at)}`;
}

/** Writes the files in order, each through a temporary file; on a failure removes what this call made and exits. */
function writeAll(files) {
  const made = [];
  try {
    for (const [f, text] of files) {
      const existed = existsSync(f);
      mkdirSync(dirname(f), { recursive: true });
      const tmp = `${f}.tmp-${process.pid}`;
      writeFileSync(tmp, text);
      renameSync(tmp, f);
      if (!existed) made.push(f);
    }
  } catch (e) {
    for (const f of made.reverse()) rmSync(f, { force: true });
    console.log(`STATE=WRITE_FAILED WHY=${e.message}`);
    process.exit(1);
  }
}

// ─── fields: the shipped fields of catalog.json first (not the package's own, always on), then the user's own ones ──

if (cmd === "fields") {
  const shipped = (LY.readCatalog(PKG) ?? []).filter(f => !f.always);
  for (const f of shipped) console.log(`FIELD ${f.id} SHIPPED ${f.title}`);
  const mine = [...new Set(LY.ownPacks(PKG, AGENT).map(p => p.field))].filter(f => !shipped.some(s => s.id === f)).sort();
  for (const f of mine) console.log(`FIELD ${f} MINE`);
  console.log("FIELD_NEW a new field: lowercase letters, digits and single hyphens");
  console.log(`STATE=FIELDS N=${shipped.length + mine.length}`);
  process.exit(0);
}

if (cmd === "write") {
  const tool = readDraft(need("id"));
  const field = need("field"), pack = need("pack"), about = need("about");
  const checked = readJson(join(workDir(tool.id), "checked.json"));
  const n = Number(o.place ?? 1);
  const place = checked?.passed?.[n - 1];
  if (!place) { console.log(`STATE=NOT_CHECKED`); console.log(`no passing check ${n}: run check --id ${tool.id} first`); process.exit(3); }
  const known = T.listTools(PKG, AGENT).find(t => t.id === tool.id);
  if (known && !known.user_pack) { console.log(`STATE=SHIPPED ID=${tool.id}`); process.exit(4); }
  if (known) { console.log(`STATE=MINE ID=${tool.id} PACK=${known.user_pack}`); process.exit(5); }
  const dir = packOf(field, pack);
  if (!plain(about)) { console.log(`PROBLEM --about: ${TEXT_RULE}`); console.log("STATE=BAD_PACK"); process.exit(1); }
  const manifestFile = join(dir, T.PACK_FILE), readmeFile = join(dir, "README.md");
  const manifest = readJson(manifestFile) ?? { pack: 1, field, name: pack, skills: [], made_by: "pack-standard", date: IN.stamps().date };
  const toolFile = join(dir, T.TOOLS, `${tool.id}.md`);
  let text = readFileSync(draftFile(tool.id), "utf8");
  // the Config table's examples: the place that passed its check (a function, so no $ pattern of the value expands)
  for (const [k, v] of Object.entries(place.set ?? {})) {
    text = text.replace(new RegExp(`^(\\| \`${k.replace(/\./g, "\\.")}\` \\|[^|]*\\| )\`[^\`]*\`( \\|)$`, "m"), (_, a1, a2) => `${a1}\`${v}\`${a2}`);
  }
  const part = fill(readFileSync(join(DATA, "readme_program.md"), "utf8"), {
    name: tool.name, keys: tool.config.map(k => `\`${k}\``).join(", "), guide: toolFile, check: tool.check });
  const before = existsSync(readmeFile) ? readFileSync(readmeFile, "utf8") : packReadme(tool.name, about);
  const readme = withPart(before, part);
  // every file is checked before any is written: the tools file as tools/ takes it, the README as rules-standard passes it
  const ids = new Set(T.listTools(PKG, AGENT).map(t => t.id).concat(tool.id));
  const pre = [...T.toolTextProblems(`${tool.id}.md`, text, ids), ...[T.userCheckProblem(tool.check)].filter(Boolean)];
  const stage = join(workDir(tool.id), "readme", "README.md");
  mkdirSync(dirname(stage), { recursive: true });
  writeFileSync(stage, readme);
  const rc0 = readmeCheck(stage);
  if (!rc0.ok) pre.push(`the README fails rules-standard's check:\n${rc0.text}`);
  if (pre.length) {
    for (const p of pre) console.log(`PROBLEM ${p}`);
    console.log(`STATE=BAD_PACK DRAFT=${stage}`);
    console.log("nothing was written to the pack; fix the value and run write again");
    process.exit(1);
  }
  writeAll([[toolFile, text], [manifestFile, JSON.stringify(manifest, null, 1) + "\n"], [readmeFile, readme]]);
  rmSync(dirname(stage), { recursive: true, force: true });
  const probs = T.checkUserTools(PKG, AGENT).filter(p => p.startsWith(dir));
  for (const p of probs) console.log(`PROBLEM ${p}`);
  console.log(`TOOLS=${toolFile}`);
  console.log(`PACK=${manifestFile}`);
  console.log(`README=${readmeFile}`);
  for (const [k, v] of Object.entries(place.set ?? {})) console.log(`CONFIG ${k}=${v} SOURCE=${place.label}`);
  if (probs.length) { console.log("STATE=WRITTEN_WITH_PROBLEMS"); process.exit(1); }
  console.log("STATE=WRITTEN");
  process.exit(0);
}

if (cmd === "pack") {
  const field = need("field"), pack = need("pack"), about = need("about"), title = o.title ?? pack;
  const dir = packOf(field, pack);
  const pre = [...(plain(about) ? [] : [`--about: ${TEXT_RULE}`]), ...(plain(title) ? [] : [`--title: ${TEXT_RULE}`])];
  if (pre.length) { for (const p of pre) console.log(`PROBLEM ${p}`); console.log("STATE=BAD_PACK"); process.exit(1); }
  const manifestFile = join(dir, T.PACK_FILE), readmeFile = join(dir, "README.md");
  if (existsSync(manifestFile) || existsSync(readmeFile)) { console.log(`STATE=EXISTS DIR=${dir}`); process.exit(5); }
  writeAll([[manifestFile, JSON.stringify({ pack: 1, field, name: pack, skills: [], made_by: "pack-standard", date: IN.stamps().date }, null, 1) + "\n"],
            [readmeFile, packReadme(title, about)]]);
  const rc = readmeCheck(readmeFile);
  console.log(`PACK=${manifestFile}`);
  console.log(`README=${readmeFile}`);
  if (!rc.ok) { console.log(rc.text); console.log("STATE=WRITTEN_WITH_PROBLEMS"); process.exit(1); }
  console.log("STATE=WRITTEN");
  process.exit(0);
}

if (cmd === "add-skill") {
  const [field, pack] = String(need("pack")).split("/");
  const name = need("name");
  const ns = nameState(name);
  if (ns.state === "BAD_NAME") { console.log(`STATE=BAD_NAME NAME=${name}`); console.log(ns.why); process.exit(2); }
  const dir = packOf(field ?? "", pack ?? "");
  const manifestFile = join(dir, T.PACK_FILE);
  const manifest = readJson(manifestFile);
  if (!manifest) { console.log(`STATE=NO_PACK FILE=${manifestFile}`); process.exit(3); }
  if (shippedSkills().has(name)) {
    console.log(`STATE=SHIPPED NAME=${name}`);
    console.log(`${name} is a shipped skill; a change of it is an own version: skill-standard, make it mine`);
    process.exit(4);
  }
  const sdir = join(SV.userSkillsDir(AGENT), name);
  if (!existsSync(join(sdir, "SKILL.md"))) { console.log(`STATE=NO_SKILL DIR=${sdir}`); process.exit(3); }
  const sc = skillCheck(sdir);
  if (!sc.ok) { console.log(sc.text); console.log("STATE=BAD_SKILL"); process.exit(1); }
  if (!manifest.skills.includes(name)) manifest.skills.push(name);
  writeAll([[manifestFile, JSON.stringify(manifest, null, 1) + "\n"]]);
  console.log(`STATE=ADDED NAME=${name} PACK=${field}/${pack}`);
  process.exit(0);
}

// ─── structure ───────────────────────────────────────────────────────────────

/** Does a folder hold a skill (SKILL.md)? Its folders, hidden ones left out. */
const isDirP = p => { try { return statSync(p).isDirectory(); } catch { return false; } };
const dirsOf = d => { try { return readdirSync(d).filter(n => !n.startsWith(".") && isDirP(join(d, n))).sort(); } catch { return []; } };

/** A README that types the list of its pack's skills: two lines or more that are a list item or a table row opening with a skill's name. */
function typedList(readme, names) {
  if (!names.length) return [];
  const alt = names.map(n => n.replace(/-/g, "\\-")).join("|");
  const rx = new RegExp(`^\\s*(?:[-*] |\\| )(?:\`(?:${alt})\`|(?:${alt}))(?:: | — | - | \\|)`);
  return readme.split("\n").map((l, i) => [i + 1, l]).filter(([, l]) => rx.test(l));
}

if (cmd === "structure") {
  const root = o.root ? resolve(o.root) : PKG;
  const probs = [];
  const say = (f, what) => probs.push(`${f}: ${what}`);
  const cat = LY.readCatalog(root);
  if (!cat) say(join(root, "catalog.json"), "does not parse, or has no list fields");
  const fields = new Set((cat ?? []).map(f => f.id));
  const skills = SV.scanSkills(root).skills;
  const names = skills.map(s => s.name);
  // every field folder is a field of catalog.json; every pack folder has a README.md whose first line says what it covers
  for (const field of dirsOf(join(root, "packs"))) {
    if (!fields.has(field)) say(join(root, "packs", field), "a field folder that catalog.json does not list");
    for (const pack of dirsOf(join(root, "packs", field))) {
      const dir = join(root, "packs", field, pack), readme = join(dir, "README.md");
      if (existsSync(join(dir, "SKILL.md"))) { say(dir, "a skill directly in a field: a skill goes in a pack, packs/<field>/<pack>/<skill>/"); continue; }
      if (!existsSync(readme)) { say(dir, "a pack with no README.md"); continue; }
      if (!LY.packScope(readme)) say(readme, "no line of text saying what the pack covers");
      const text = readFileSync(readme, "utf8");
      const own = skills.filter(s => s.dir.startsWith(dir + sep)).map(s => s.name);
      for (const [i, l] of typedList(text, own).slice(1)) say(`${readme}:${i}`, `a typed list of the pack's skills ("${l.trim().slice(0, 60)}"): molagent adds the list where the README has the line ${LY.SKILLS_MARK}`);
      if (own.length && !text.includes(LY.SKILLS_MARK)) say(readme, `the line ${LY.SKILLS_MARK} is missing: molagent adds the pack's skills there`);
      for (const sk of dirsOf(dir)) {
        if (existsSync(join(dir, sk, "SKILL.md"))) continue;
        if (dirsOf(join(dir, sk)).some(n => existsSync(join(dir, sk, n, "SKILL.md")))) say(join(dir, sk), "a folder of skills inside a pack: a pack holds its skills directly");
      }
    }
  }
  // the main AGENTS.md names no field (but molagent, the package's own name), no pack path and no skill
  const agents = join(root, "AGENTS.md");
  if (existsSync(agents)) {
    const text = readFileSync(agents, "utf8");
    const named = [...[...fields].filter(f => f !== "molagent"), ...names].filter(n => new RegExp(`(?<![\\w-])${n.replace(/-/g, "\\-")}(?![\\w-])`).test(text));
    const paths = [...text.matchAll(/(?<![\w/-])([a-z0-9-]+)\/([a-z0-9-]+)\//g)].filter(m => fields.has(m[1])).map(m => `${m[1]}/${m[2]}`);
    for (const n of [...named, ...paths]) say(agents, `names ${n}: the main AGENTS.md names no field, pack or skill (molagent fills in the list)`);
  }
  // the user's own packs, read only for the package molagent runs from
  if (root === PKG) {
    for (const up of T.userPacks(AGENT)) {
      probs.push(...up.problems);
      const readme = join(up.dir, "README.md");
      if (!existsSync(readme)) { say(up.dir, "an own pack with no README.md: molagent names it nowhere"); continue; }
      if (!LY.packScope(readme)) say(readme, "no line of text saying what the pack covers");
      const own = Array.isArray(up.manifest?.skills) ? up.manifest.skills : [];
      for (const n of own) if (!existsSync(join(SV.userSkillsDir(AGENT), n, "SKILL.md"))) say(join(up.dir, T.PACK_FILE), `lists ${n}, which has no ${join(SV.userSkillsDir(AGENT), n, "SKILL.md")}`);
      for (const [i, l] of typedList(readFileSync(readme, "utf8"), own).slice(1)) say(`${readme}:${i}`, `a typed list of the pack's skills ("${l.trim().slice(0, 60)}")`);
    }
    for (const d of T.strayPackDirs(AGENT, PKG)) say(d, `no ${T.PACK_FILE}: no pack, so molagent reads none of its files`);
  }
  for (const p of probs) console.log(`PROBLEM ${p}`);
  console.log(`checked: ${join(root, "catalog.json")}, ${dirsOf(join(root, "packs")).length} field folders, ${join(root, "AGENTS.md")}${root === PKG ? `, the own packs of ${T.userPacksDir(AGENT)}` : ""}`);
  console.log(probs.length ? `STATE=PROBLEMS N=${probs.length}` : "STATE=OK");
  process.exit(probs.length ? 1 : 0);
}

usage(cmd ? `unknown command ${cmd}` : "no command");
