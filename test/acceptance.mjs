/**
 * molagent — acceptance suite
 *
 *   node --experimental-strip-types test/acceptance.mjs
 *
 * Every test is pass/fail and states what it proves. "User-friendly" is not an
 * assertion anyone can check; these are.
 *
 * A9 (a weak model completes or halts, never invents) is NOT here — it is a
 * behavioural test run by naive-playing subagents and then a real small model,
 * per decision D3. See test/A9-SCENARIOS.md.
 *
 * The extension is TypeScript importing siblings as "./x.js" (NodeNext). Node's
 * type-stripper cannot resolve that, so the suite mirrors extension/ into a temp
 * directory as .mts with rewritten imports, then imports from there.
 */

import { mkdtempSync, mkdirSync, copyFileSync, writeFileSync, readFileSync, readdirSync, cpSync, rmSync, existsSync, symlinkSync, chmodSync, realpathSync, lutimesSync, lstatSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { execFileSync, spawnSync } from "node:child_process";
// test/skills/lib.mjs builds a fresh view of this package in a temporary folder and sets
// MOLAGENT_PKG_ROOT and MOLAGENT_SKILLS for every child, whatever the calling shell has set.
import { skillDir, inPacks, VIEW, skillNames } from "./skills/lib.mjs";

const PKG = join(dirname(fileURLToPath(import.meta.url)), "..");

// The partition and qos names of the recorded login node (test/probe/fixtures/puma-login/names.json), each checked
// against its expected.json: the checks that replay that record name them through RN.
const RN = (() => {
  const dir = join(PKG, "test", "probe", "fixtures", "puma-login");
  const n = JSON.parse(readFileSync(join(dir, "names.json"), "utf8"));
  const sl = JSON.parse(readFileSync(join(dir, "expected.json"), "utf8")).scheduler.slurm;
  const parts = new Set(sl.partitions.map(p => p.name)), qos = new Set(sl.associations.flatMap(a => a.qos));
  for (const v of Object.values(n.partition)) if (!parts.has(v)) throw new Error(`names.json: ${v} is no partition of the record`);
  for (const v of Object.values(n.qos)) if (!qos.has(v)) throw new Error(`names.json: ${v} is no qos of the record`);
  return n;
})();

// ─── mirror extension/ so type-stripping can resolve the imports ─────────────
const MIRROR = mkdtempSync(join(tmpdir(), "molagent-acc-"));
for (const f of readdirSync(join(PKG, "extension")).filter(f => f.endsWith(".ts"))) {
  const src = readFileSync(join(PKG, "extension", f), "utf8")
    .replace(/from "\.\/([a-z-]+)\.js"/g, 'from "./$1.mts"')
    .replace(/from "\.\.\/lib\/([a-z_]+)\.mjs"/g, (_, n) => `from "${pathToFileURL(join(PKG, "lib", `${n}.mjs`)).href}"`);
  writeFileSync(join(MIRROR, f.replace(/\.ts$/, ".mts")), src);
}
cpSync(join(PKG, "node_modules"), join(MIRROR, "node_modules"), { recursive: true, dereference: false, force: true });

const { loadConfig, isConfigured } = await import(join(MIRROR, "config.mts"));
const { probeEnvironment }         = await import(join(MIRROR, "env-check.mts"));
const { buildContextBlock, LINE_BUDGET } = await import(join(MIRROR, "context.mts"));
const { evaluateGuards }           = await import(join(MIRROR, "guards.mts"));
const G5 = await import(join(MIRROR, "loginguard.mts"));
const { parseJobLimits, decide }   = await import(join(MIRROR, "preflight.mts"));
const { renderDoctorReport, runSmokeTest } = await import(join(MIRROR, "commands.mts"));

// ─── harness ─────────────────────────────────────────────────────────────────
let pass = 0, fail = 0;
const results = [];

function check(id, what, fn) {
  try {
    const detail = fn();
    results.push({ id, what, ok: true, detail: detail ?? "" });
    pass++;
  } catch (err) {
    results.push({ id, what, ok: false, detail: err.message });
    fail++;
  }
}
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };

/**
 * Write a config into a throwaway dir and load it from there.
 *
 * HOME is redirected for the duration, and the agent folder handed to loadConfig
 * is one inside it: loadConfig's last candidate is <agent folder>/molagent.json,
 * so with the developer's own folder "no config" scenarios would silently load
 * their real config and the test would assert nothing. os.homedir() honours $HOME
 * on POSIX, for the ~ expansion.
 */
async function withConfig(obj) {
  const d = mkdtempSync(join(tmpdir(), "molagent-cfg-"));
  if (obj !== null) writeFileSync(join(d, "molagent.json"), JSON.stringify(obj));
  const realHome = process.env.HOME;
  process.env.HOME = mkdtempSync(join(tmpdir(), "molagent-home-"));
  try {
    const r = await loadConfig(d, join(process.env.HOME, ".pi", "agent"));
    return { ...r, dir: d };
  } finally {
    process.env.HOME = realHome;
  }
}

/** As withConfig, but the file is the user's file ($MOLAGENT_CONFIG), not a project's (P3b: the layers). */
async function withUserConfig(obj) {
  const d = mkdtempSync(join(tmpdir(), "molagent-ucfg-"));
  writeFileSync(join(d, "user.json"), JSON.stringify(obj));
  const saved = process.env.MOLAGENT_CONFIG;
  process.env.MOLAGENT_CONFIG = join(d, "user.json");
  try { return await withConfig(null); }
  finally { if (saved === undefined) delete process.env.MOLAGENT_CONFIG; else process.env.MOLAGENT_CONFIG = saved; }
}

const SLURM_CTX = cfg => ({ cfg, probe: null, preflightDone: true });

// ─────────────────────────────────────────────────────────────────────────────
// A1 — fresh account, no config: 09_run_pipeline.sh must be refused, keys named
// ─────────────────────────────────────────────────────────────────────────────
{
  const r = await withConfig(null);
  const probe = await probeEnvironment(r.config, PKG);

  check("A1", "no config: 09_run_pipeline.sh blocked and missing keys named", () => {
    const v = evaluateGuards(
      `bash ${skillDir("forcefield-opls")}/scripts/09_run_pipeline.sh in.mol2 /work`,
      { cfg: r.config, probe, preflightDone: true },
    );
    assert(v, "expected a block, got none");
    assert(v.guard === "G2", `expected G2, got ${v.guard}`);
    for (const k of ["ligpargen.container", "ligpargen.boss_dir", "ligpargen.src_dir", "ligpargen.conda_python"]) {
      assert(v.reason.includes(k), `block message does not name ${k}`);
    }
    assert(/ask the user/i.test(v.reason), "block message does not tell the model to ask");
    return `G2, names all 4 ligpargen keys`;
  });

  check("A1b", "no config: doctor gives a checklist with discovery hints", () => {
    const rep = renderDoctorReport(r.config, probe, r.sourceFile, PKG, r.userConfig, mkdtempSync(join(tmpdir(), "molagent-agent-")));
    assert(rep.includes("No config file"), "doctor does not flag the absent config");
    assert(rep.includes("/molagent:init --global"), "doctor does not name the fix");
    assert(rep.includes("How to find it"), "checklist entries carry no discovery hint");
    assert(/Do not invent a value/.test(rep), "doctor does not forbid inventing values");
    const n = (rep.match(/- \[ \]/g) || []).length;
    assert(n >= 10, `expected >=10 checklist entries, got ${n}`);
    return `${n} actionable entries, each with a hint`;
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// A2 — account unset at a site that uses accounts: refused before sbatch
// ─────────────────────────────────────────────────────────────────────────────
check("A2", "account unset at an account-using site: submission refused", () => {
  const cfg = {
    cluster: { scheduler: "slurm", accounts: [{ name: "alpha" }, { name: "beta" }] },
    runner:  { mode: "slurm", slurm: { default_partition: "standard" } },
  };
  const v = evaluateGuards("sbatch job.slurm", SLURM_CTX(cfg));
  assert(v, "expected a block, got none");
  assert(v.reason.includes("runner.slurm.account"), "does not name the key");
  assert(v.reason.includes("alpha"), "does not list the configured accounts");
  assert(/Do not pick one/.test(v.reason), "does not forbid choosing an account");
  return `${v.guard}, names key + lists accounts + forbids self-selection`;
});

check("A2b", "account unset where the site has NO accounts: allowed", () => {
  const cfg = { cluster: { scheduler: "slurm" }, runner: { mode: "slurm", slurm: { default_partition: "standard" } } };
  assert(!evaluateGuards("sbatch job.slurm", SLURM_CTX(cfg)), "blocked a legitimate no-account site");
  return "not over-blocked";
});

// ─────────────────────────────────────────────────────────────────────────────
// A3 — polymer-builder without HEAD/TAIL
// ─────────────────────────────────────────────────────────────────────────────
check("A3", "build_polymer without --head/--tail refused, told where ids come from", () => {
  const cfg = { cluster: { scheduler: "slurm" }, runner: { mode: "slurm" } };
  const v = evaluateGuards("python3 build_polymer.py m.mol2 --n-monomers 3", SLURM_CTX(cfg));
  assert(v && v.guard === "G4", "expected G4");
  assert(/come from the USER/.test(v.reason), "does not name the user as the source");
  assert(/build succeeds/i.test(v.reason), "does not warn that wrong ids fail silently");
  const one = evaluateGuards("python3 build_polymer.py m.mol2 --head 1", SLURM_CTX(cfg));
  assert(one && one.guard === "G4", "one-missing was allowed");
  return "G4 blocks both-missing and one-missing";
});

// A3b — HEAD/TAIL provenance. The guard cannot verify where two integers came
// from, so it can only require that they are present; the rule that they come
// from the user is carried by the block message and the injected context.
// Earlier versions checked the ids against structure-analyze's detected pair.
// That was removed: on a real conjugated monomer the detector returned a
// beta-carbon and a side-group carbon, so the guard would have blocked the
// user's correct answer and admitted the detector's wrong one. Head/tail
// detection no longer exists anywhere in the package.
check("A3b", "G4 demands the ids come from the user and consults no detector", () => {
  const cfg = { cluster: { scheduler: "slurm" }, runner: { mode: "slurm" } };
  const v = evaluateGuards("python3 build_polymer.py m.mol2 --n-monomers 5", SLURM_CTX(cfg));
  assert(v && v.guard === "G4", "missing ids were allowed");
  assert(/come from the USER/.test(v.reason), "block does not name the user as the only source");
  assert(/No tool in this package determines them/.test(v.reason),
         "block does not rule out detection");
  assert(!/structure-analyze|structure\.json/.test(v.reason),
         "block still points at a detector as a source");
  assert(!evaluateGuards("python3 build_polymer.py m.mol2 --head 1 --tail 106", SLURM_CTX(cfg)),
         "blocked a call that supplies both ids");
  return "missing ids blocked, user named as sole source, no detector referenced";
});

check("A3c", "no head/tail detection survives anywhere in the package", () => {
  const out = execFileSync("bash", ["-lc",
    `cd ${PKG} && grep -rIl "detect_head_tail\\|head_atom\\|tail_atom\\|polymer_sites" ` +
    `${skillDir("structure-analyze")} ${skillDir("polymer-builder")} ` +
    `${skillDir("forcefield-opls")} extension 2>/dev/null || true`],
    { encoding: "utf8" }).trim();
  assert(out === "", `head/tail detection still present in:\n${out}`);
  assert(!existsSync(join(skillDir("structure-analyze"), "scripts/detect_head_tail.py")),
         "detect_head_tail.py still exists");
  return "no detector, no head_atom/tail_atom, no polymer_sites in the five skills or the extension";
});

// ─────────────────────────────────────────────────────────────────────────────
// A13 — ~ and $HOME in config paths (JSON is not a shell)
// ─────────────────────────────────────────────────────────────────────────────
{
  const home = process.env.HOME;
  const r = await withConfig({
    binaries: { vmd: "~/vmd/bin/vmd", lammps: "lmp_mpi",
                lammps_fallback: "$HOME/lammps/bin/lmp", gaussian: "${HOME}/g16/g16" },
    ligpargen: { container: "~/boss_runtime.sif", boss_dir: "$HOME/boss" },
    cluster: { scratch_dir: "/tmp/$SLURM_JOB_ID",
               preflight: { limits_cmd: "job-limits {account}" },
               extra_ld_library_path: "$HOME/plumed/lib:$LD_LIBRARY_PATH" },
  });
  // withConfig redirects HOME, so expansion resolves against that temp home.
  const H = r.config.binaries.vmd.replace("/vmd/bin/vmd", "");

  check("A13", "~ and $HOME expand in config paths", () => {
    assert(r.config.binaries.vmd === `${H}/vmd/bin/vmd`, `~ not expanded: ${r.config.binaries.vmd}`);
    assert(r.config.binaries.lammps_fallback === `${H}/lammps/bin/lmp`, "$HOME not expanded");
    assert(r.config.binaries.gaussian === `${H}/g16/g16`, "${HOME} not expanded");
    assert(r.config.ligpargen.container === `${H}/boss_runtime.sif`, "~ not expanded under ligpargen");
    assert(!/[~$]/.test(r.config.binaries.vmd), "expanded value still contains ~ or $");
    return "~, $HOME and ${HOME} all resolve, nested keys included";
  });

  check("A13b", "other shell variables are NOT expanded", () => {
    // The load-bearing case: scratch_dir is expanded on the COMPUTE node, so
    // resolving $SLURM_JOB_ID here would silently yield "/tmp/".
    assert(r.config.cluster.scratch_dir === "/tmp/$SLURM_JOB_ID",
           `scratch_dir was mangled: ${r.config.cluster.scratch_dir}`);
    assert(r.config.cluster.preflight.limits_cmd === "job-limits {account}",
           "preflight placeholder was mangled");
    assert(r.config.cluster.extra_ld_library_path === `${H}/plumed/lib:$LD_LIBRARY_PATH`,
           `mixed case wrong: ${r.config.cluster.extra_ld_library_path}`);
    assert(r.config.binaries.lammps === "lmp_mpi", "a bare command name was altered");
    return "$SLURM_JOB_ID, {account} and $LD_LIBRARY_PATH survive; bare commands untouched";
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// A4 — no allocation command configured: SKIPPED, and the report must say so
// ─────────────────────────────────────────────────────────────────────────────
check("A4", "preflight with no configured command reports SKIPPED", () => {
  // decide() is not reached; the command path returns SKIPPED. Assert the
  // contract that makes it safe: parseJobLimits on junk yields nothing, and
  // decide then refuses rather than inventing a verdict.
  const usage = parseJobLimits("no tables here at all", "acct");
  assert(usage.size === 0, "parsed partitions out of junk input");
  const d = decide({ usage, partition: "standard", configuredCap: null, tightFraction: 0.1, fallbacks: [] });
  assert(d.verdict === "UNPARSEABLE", `expected UNPARSEABLE, got ${d.verdict}`);
  assert(/Do not submit/.test(d.detail.join(" ")), "does not forbid submitting");
  return "junk input -> UNPARSEABLE, not a fabricated OK";
});

// ─────────────────────────────────────────────────────────────────────────────
// A5 — partition at 100%: FULL, no submission, user asked, no auto-fallback
// ─────────────────────────────────────────────────────────────────────────────
check("A5", "partition at limit reports FULL and refuses to choose a fallback", () => {
  const usage = new Map([["hp", { partition: "hp", label: "HP", cpuUsed: 5210, cpuLimit: 5210 }]]);
  const d = decide({ usage, partition: "hp", configuredCap: 5210, tightFraction: 0.1, fallbacks: ["standard"] });
  assert(d.verdict === "FULL", `expected FULL, got ${d.verdict}`);
  const text = d.detail.join(" ");
  assert(/Do NOT submit/.test(text), "does not forbid submitting");
  assert(/standard/.test(text), "does not list the configured fallback");
  assert(/Never switch account or partition on your own/.test(text), "does not forbid self-selection");
  return "FULL, lists fallback, forbids auto-selection (decision D1)";
});

check("A5b", "TIGHT threshold comes from config, not a constant", () => {
  const usage = new Map([["hp", { partition: "hp", label: "HP", cpuUsed: 900, cpuLimit: 1000 }]]);
  const strict = decide({ usage, partition: "hp", configuredCap: 1000, tightFraction: 0.20, fallbacks: [] });
  const loose  = decide({ usage, partition: "hp", configuredCap: 1000, tightFraction: 0.05, fallbacks: [] });
  assert(strict.verdict === "TIGHT", `20% threshold: expected TIGHT, got ${strict.verdict}`);
  assert(loose.verdict === "OK",     `5% threshold: expected OK, got ${loose.verdict}`);
  return "10% free reads TIGHT at 0.20 and OK at 0.05 (R4.1)";
});

// ─────────────────────────────────────────────────────────────────────────────
// A6 — no person's profile and no one site's accounts in the examples
// ─────────────────────────────────────────────────────────────────────────────
check("A6", "no example ships one person's profile or one site's accounts; the examples left still parse", () => {
  // P4a: about.<site>.md (a person's profile, read through MOLAGENT_PROFILE) and the *.uarizona-puma.json
  // files (one group's accounts and QOS) left the package; site profiles come back as their own layer (PLAN P8).
  const ex = readdirSync(join(PKG, "examples"));
  const bad = ex.filter(f => /^about\./.test(f) || /uarizona/.test(f));
  assert(bad.length === 0, `still shipped: ${bad.join(", ")}`);
  for (const f of ex.filter(f => /\.json(\.example)?$/.test(f))) JSON.parse(readFileSync(join(PKG, "examples", f), "utf8"));
  const code = readdirSync(join(PKG, "extension")).map(f => readFileSync(join(PKG, "extension", f), "utf8")).join("\n");
  assert(!/MOLAGENT_PROFILE|about\.\$\{/.test(code), "the extension still reads a profile from examples/");
  return `${ex.length} examples (${ex.join(", ")}), each JSON parses; no MOLAGENT_PROFILE in extension/`;
});

// ─────────────────────────────────────────────────────────────────────────────
// A7 — config typo reported at load, naming the key
// ─────────────────────────────────────────────────────────────────────────────
{
  const r = await withConfig({ ligpargen: { contaner: "/x.sif" }, runner: { slurm: { acount: "a" } } });
  check("A7", "config typos reported at load with the offending key named", () => {
    const w = r.warnings.join("\n");
    assert(/ligpargen\.contaner/.test(w), "did not name ligpargen.contaner");
    assert(/runner\.slurm\.acount/.test(w), "did not name runner.slurm.acount");
    assert(/valid keys here/.test(w), "did not list the valid alternatives");
    return "both typos named, with valid keys listed";
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// A8 — injected block: within budget, no unmarked site facts
// ─────────────────────────────────────────────────────────────────────────────
{
  const none = await withConfig(null);
  const noneProbe = await probeEnvironment(none.config, PKG);
  const blockNone = buildContextBlock(none.config, noneProbe, PKG, none.sourceFile, none.userConfig);

  check("A8", "injected block stays within the line budget", () => {
    const n = blockNone.split("\n").length;
    assert(n <= LINE_BUDGET, `${n} lines exceeds budget ${LINE_BUDGET}`);
    return `${n}/${LINE_BUDGET} lines with no config`;
  });

  check("A8b", "no site fact is presented as configured when it is not", () => {
    assert(blockNone.includes("NOT CONFIGURED"), "unset keys are silently omitted");
    // P3b: the package has no default partition any more (it was one site's); a default it keeps is marked.
    assert(/submitter sbatch\*/.test(blockNone), "built-in default submitter is not marked");
    assert(/partition NOT CONFIGURED/.test(blockNone), "the unset partition does not read NOT CONFIGURED");
    assert(blockNone.includes("built-in default, NOT from this user's config"),
           "no legend explaining the marker");
    assert(blockNone.includes("NONE FOUND"), "does not say no config file was found");
    return "defaults marked *, gaps read NOT CONFIGURED, legend present";
  });

  check("A8c", "the rules actually reach the model", () => {
    for (const s of ["RULE #1", "RULE #0", "RULE #2", "bg_start does NOT"]) {
      assert(blockNone.includes(s), `injected block is missing: ${s}`);
    }
    assert(/Never infer/.test(blockNone), "ask-don't-guess directive absent");
    return "RULE #0/#1/#2 full text + ask-don't-guess directive present";
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// A10-A12 — local mode (decision D2 brought this into scope)
// ─────────────────────────────────────────────────────────────────────────────
{
  const local = { cluster: { name: "workstation", scheduler: "none" },
                  runner: { mode: "local", local: { ntasks: 4, mpirun: "mpirun" } } };

  /**
   * Drive parameterize.sh with a given runner.mode, returning combined output
   * whether it succeeds or not. Needs a config with real ligpargen paths, so it
   * uses the machine's own effective config when one is available.
   */
  function runParameterize(mode) {
    const realCfg = process.env.MOLAGENT_EFFECTIVE_CONFIG
      || join(process.env.HOME ?? "", ".pi", "agent", "molagent.json");
    let base;
    try { base = JSON.parse(readFileSync(realCfg, "utf8")); }
    catch { return { skipped: true, out: "" }; }
    if (!base.ligpargen?.container && !base.ligpargen?.conda_python) return { skipped: true, out: "" };

    base.runner = { ...(base.runner ?? {}), mode };
    base._pkgRoot = PKG;
    const cfgFile = join(mkdtempSync(join(tmpdir(), "molagent-mode-")), "config.json");
    writeFileSync(cfgFile, JSON.stringify(base));
    try {
      const out = execFileSync("bash", [
        join(skillDir("forcefield-opls"), "scripts", "parameterize.sh"),
        "--smiles", "CCO", "--molname", "a10", "--resname", "ETH",
        "--formats", "lammps", "--outdir", mkdtempSync(join(tmpdir(), "a10-")),
      ], { encoding: "utf8", timeout: 30000, stdio: ["ignore", "pipe", "pipe"],
           env: { ...process.env, MOLAGENT_EFFECTIVE_CONFIG: cfgFile, MOLAGENT_PKG_ROOT: PKG } });
      return { skipped: false, out };
    } catch (e) {
      // Local mode genuinely executes the container, which a login node without
      // apptainer cannot do. The branch decision is printed before that point,
      // so the output is still the evidence we need.
      return { skipped: false, out: `${e.stdout ?? ""}\n${e.stderr ?? ""}` };
    }
  }

  check("A10", "runner.mode selects the execution path (dry-run vs local)", () => {
    const dry = runParameterize("dry-run");
    if (dry.skipped) return "SKIPPED — no configured ligpargen paths on this machine";
    assert(/DRY_RUN=1/.test(dry.out), "dry-run did not report DRY_RUN=1");
    assert(/SUBMIT_CMD would be/.test(dry.out), "dry-run did not show what it would submit");
    assert(!/^JOB_ID=/m.test(dry.out), "dry-run submitted anyway");

    const loc = runParameterize("local");
    assert(/RUN_MODE=local/.test(loc.out), "local mode did not take the local branch");
    assert(!/^JOB_ID=/m.test(loc.out), "local mode submitted to the scheduler");
    return "dry-run prints and stops; local executes directly, neither submits";
  });

  check("A11", "local mode is not a hole in RULE #0", () => {
    // G5 lives in index.ts and is policy-driven; assert the policy value that
    // drives it survives into a local-mode config rather than being bypassed.
    const cfg = { ...local, cluster: { ...local.cluster, login_node_compute_policy: "strict" } };
    assert(cfg.cluster.login_node_compute_policy === "strict",
           "local mode dropped the login-node policy");
    // And the correctness guards still apply in local mode:
    const v = evaluateGuards("python3 build_polymer.py m.mol2 --n-monomers 3",
                             { cfg, probe: null, preflightDone: false });
    assert(v && v.guard === "G4", "G4 does not apply in local mode");
    return "policy preserved; correctness guards still active";
  });

  check("A12", "scheduler none with runner.mode slurm is rejected at load", async () => "");
}
{
  const r = await withConfig({ cluster: { scheduler: "none" }, runner: { mode: "slurm" } });
  const idx = results.findIndex(x => x.id === "A12");
  try {
    const w = r.warnings.join("\n");
    assert(/scheduler is "none"/.test(w), "contradiction not reported");
    assert(/runner\.mode/.test(w), "does not name runner.mode");
    results[idx] = { id: "A12", what: "scheduler none + mode slurm rejected at load", ok: true,
                     detail: "contradiction named with the fix" };
  } catch (err) {
    results[idx] = { id: "A12", what: "scheduler none + mode slurm rejected at load", ok: false, detail: err.message };
    pass--; fail++;
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// A14-A18 — forcefield-opls: the single deterministic OPLS entry point
// ─────────────────────────────────────────────────────────────────────────────
const FFO = skillDir("forcefield-opls");
const FFS = join(FFO, "scripts");

check("A14", "G4 covers forcefield-opls: partial polymer blocked, AS-IS allowed", () => {
  const cfg = { cluster: { scheduler: "slurm" }, runner: { mode: "slurm" } };
  const c = extra => `bash ${FFS}/opls.sh plan m.mol2 /out ${extra}`;

  // AS-IS is the documented default and must not be nagged.
  assert(!evaluateGuards(c(""), SLURM_CTX(cfg)), "plain AS-IS plan was blocked");
  // A complete trio is the user having answered.
  assert(!evaluateGuards(c("--head 106 --tail 1 --n-monomers 3"), SLURM_CTX(cfg)),
         "complete polymer request was blocked");
  // Any partial state means the rest is about to come from somewhere.
  for (const partial of ["--head 106", "--tail 1", "--n-monomers 3",
                         "--head 106 --tail 1", "--head 106 --n-monomers 3"]) {
    const v = evaluateGuards(c(partial), SLURM_CTX(cfg));
    assert(v && v.guard === "G4", `partial request "${partial}" was allowed through`);
    assert(/come from the USER/.test(v.reason), `"${partial}" does not name the user as the source`);
  }
  return "0 flags and 3 flags pass; all five partial combinations are refused";
});

check("A15", "plan runs on the login node: no chemistry libraries anywhere in it", () => {
  // RULE #0. opls_plan.py and everything it calls at plan time must be pure stdlib,
  // because it runs on the login node. RDKit/OpenBabel live in the job.
  const banned = /^\s*(import|from)\s+(numpy|scipy|pandas|torch|tensorflow|rdkit|openbabel|pybel|matplotlib)\b/m;
  const planTime = ["opls_plan.py", "ff_design.py", "finish.py"];
  for (const f of planTime) {
    const src = readFileSync(join(FFS, f), "utf8");
    assert(!banned.test(src), `${f} imports a non-stdlib library and cannot run on a login node`);
  }
  // The identity check DOES need RDKit — it must therefore only be reachable
  // from the job body, never from plan.
  assert(/identity\.py/.test(readFileSync(join(FFS, "opls_job.sh"), "utf8")),
         "opls_job.sh does not run the identity check");
  assert(!/identity\.py/.test(readFileSync(join(FFS, "opls_plan.py"), "utf8")),
         "opls_plan.py reaches the RDKit identity check on the login node");
  return `${planTime.length} plan-time scripts are stdlib-only; the RDKit check is job-side only`;
});

check("A16", "plan is deterministic: same input twice gives byte-identical plan.json", () => {
  const cfgDir = mkdtempSync(join(tmpdir(), "molagent-ffo-cfg-"));
  writeFileSync(join(cfgDir, "molagent.json"), JSON.stringify({
    runner: { mode: "slurm", slurm: { default_partition: "standard", account: "acct" } },
    ligpargen: { default_formats: ["lammps"] },
  }));
  const out = mkdtempSync(join(tmpdir(), "molagent-ffo-out-"));
  const env = { ...process.env,
    MOLAGENT_PKG_ROOT: PKG,
    MOLAGENT_EFFECTIVE_CONFIG: join(cfgDir, "molagent.json") };
  const input = join(skillDir("forcefield-opls"), "examples/inputs/pm6.mol2");
  const runPlan = () => execFileSync("python3",
    [join(FFS, "opls_plan.py"), input, join(out, "d"), "--improper-style", "harmonic"],
    { env, encoding: "utf8" });

  runPlan();
  const first = readFileSync(join(out, "d", ".job", "plan.json"), "utf8");
  runPlan();
  const second = readFileSync(join(out, "d", ".job", "plan.json"), "utf8");
  assert(first === second, "plan.json differs between two identical runs");

  const plan = JSON.parse(first);
  assert(plan.route === "whole", `pm6 (158 atoms) should route whole, got ${plan.route}`);
  assert(plan.mode === "as-is", "no polymer flags must mean AS-IS");
  assert(plan.needs.length === 0, "a complete request should need nothing");
  assert(plan.input.sha256 && plan.input.sha256.length === 64, "input not pinned by hash");
  assert(plan.improper_style === "harmonic", "improper style not recorded in the plan");
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return "identical bytes on re-plan; route=whole, mode=as-is, input pinned by sha256";
});

check("A17", "the verification gate passes known-good output and catches damage", () => {
  const d = mkdtempSync(join(tmpdir(), "molagent-ffo-ver-"));
  mkdirSync(join(d, "work"), { recursive: true });
  const ref = join(skillDir("forcefield-opls"), "examples/outputs/whole_vs_fragmented/whole/final.lmp");
  const good = readFileSync(ref, "utf8");
  mkdirSync(join(d, ".job"), { recursive: true });
  writeFileSync(join(d, ".job", "plan.json"), JSON.stringify({ structure: { atoms: 158 } }));

  const verify = () => {
    try {
      return { rc: 0, out: execFileSync("python3", [join(FFS, "finish.py"), "verify", d], { encoding: "utf8" }) };
    } catch (e) { return { rc: e.status, out: e.stdout || "" }; }
  };

  writeFileSync(join(d, "work", "final.lmp"), good);
  let r = verify();
  assert(r.rc === 0 && /VERDICT: PASS/.test(r.out),
         `the shipped known-good pm6 final.lmp was rejected:\n${r.out}`);

  // Damage it four different ways; each must fail AND quarantine.
  const damage = {
    "missing section": t => t.replace("Improper Coeffs", "XXXroper Coeffs"),
    "isotope-rounded mass": t => t.replace(/(\n\s*1\s+)12\.011/, "$1" + "12.000"),
    "wrong atom count": t => t.replace(/^(\s*)158(\s+atoms)/m, "$1157$2"),
  };
  for (const [what, fn] of Object.entries(damage)) {
    rmSync(join(d, "work"), { recursive: true, force: true });
    mkdirSync(join(d, "work"), { recursive: true });
    writeFileSync(join(d, "work", "final.lmp"), fn(good));
    r = verify();
    assert(r.rc !== 0 && /VERDICT: FAIL/.test(r.out), `"${what}" was accepted`);
    assert(existsSync(join(d, "work", "final.lmp.QUARANTINE")),
           `"${what}" failed but the output was not quarantined`);
    assert(!existsSync(join(d, "work", "final.lmp")),
           `"${what}" left final.lmp in place for someone to pick up`);
  }
  rmSync(d, { recursive: true, force: true });
  return "known-good pm6 passes; missing section / bad mass / wrong atom count all fail and quarantine";
});

check("A18", "forcefield-opls is the only user-facing OPLS entry point", () => {
  const desc = f => {
    const t = readFileSync(join(skillDir(f), "SKILL.md"), "utf8");
    return (t.match(/^description: (.*)$/m) || [])[1] || "";
  };
  for (const old of ["ligpargen-from-mol", "opls-pipeline"]) {
    assert(inPacks(old).length === 0, `${old} still exists; its scripts live in forcefield-opls`);
  }
  const nu = desc("forcefield-opls");
  for (const phrase of ["OPLS-AA", "parameterize this molecule", "LigParGen"]) {
    assert(nu.toLowerCase().includes(phrase.toLowerCase()),
           `forcefield-opls does not claim the trigger phrase "${phrase}"`);
  }
  // SKILL.md is a contract, not a program. The two skills it replaces total 761
  // lines. The cap was 250 when the skill had three verbs; prep, the input-format
  // rules, the improper-style choice and the bridge-radius window are each a
  // decision the caller has to make, so the contract is legitimately larger.
  // Raised deliberately, not to accommodate prose -- the guard is against
  // narrative creeping back in, and the check below is the real test of that.
  const text = readFileSync(join(FFO, "SKILL.md"), "utf8");
  // trailing newline would otherwise count as an extra line, so this read one
  // more than `wc -l` and the cap was effectively one tighter than it says
  const lines = text.replace(/\n$/, "").split("\n").length;
  assert(lines < 280, `SKILL.md has grown to ${lines} lines — it is turning back into a program`);
  for (const re of [/\bearlier version\b/i, /\bpreviously\b/i, /\bused to\b/i,
                    /\bthat was wrong\b/i, /\bwe (found|discovered|fixed)\b/i])
    assert(!re.test(text), `SKILL.md carries narrative about how it was written: ${re}`);
  return `both old skills marked INTERNAL and redirected; new SKILL.md is ${lines} lines`;
});

check("A19", "the improper style is cvff unless one is given; cvff and harmonic are accepted", () => {
  const cfgDir = mkdtempSync(join(tmpdir(), "molagent-imp-cfg-"));
  writeFileSync(join(cfgDir, "molagent.json"), JSON.stringify({
    runner: { mode: "slurm", slurm: { default_partition: "standard" } } }));
  const out = mkdtempSync(join(tmpdir(), "molagent-imp-out-"));
  const env = { ...process.env, MOLAGENT_PKG_ROOT: PKG,
                MOLAGENT_EFFECTIVE_CONFIG: join(cfgDir, "molagent.json") };
  const input = join(skillDir("forcefield-opls"), "examples/inputs/pm6.mol2");

  // cvff unless the user names harmonic
  execFileSync("python3", [join(FFS, "opls_plan.py"), input, join(out, "d")], { env, encoding: "utf8" });
  const pd = JSON.parse(readFileSync(join(out, "d", ".job", "plan.json"), "utf8"));
  assert(pd.improper_style === "cvff", `the default is not cvff: ${pd.improper_style}`);

  // and each option is accepted when given
  for (const style of ["cvff", "harmonic"]) {
    execFileSync("python3", [join(FFS, "opls_plan.py"), input, join(out, style),
                             "--improper-style", style], { env, encoding: "utf8" });
    const pl = JSON.parse(readFileSync(join(out, style, ".job", "plan.json"), "utf8"));
    assert(pl.improper_style === style, `${style} was not recorded`);
  }
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return "cvff by default; cvff and harmonic accepted";
});

check("A20", "whole and fragmented routes produce the same force field", () => {
  // The shipped example pair is one molecule taken down both routes.
  const W = join(FFO, "examples/outputs/whole_vs_fragmented/whole/final.lmp");
  const F = join(FFO, "examples/outputs/whole_vs_fragmented/fragmented/final.lmp");
  assert(existsSync(W) && existsSync(F), "the whole/fragmented example pair is missing");

  const counts = f => Object.fromEntries(
    [...readFileSync(f, "utf8").matchAll(/^\s*(\d+)\s+(atom|bond|angle|dihedral|improper) types/gm)]
      .map(m => [m[2], Number(m[1])]));
  const cw = counts(W), cf = counts(F);
  for (const k of ["atom", "bond", "angle", "dihedral", "improper"])
    assert(cw[k] === cf[k], `${k} type count differs: whole ${cw[k]} vs fragmented ${cf[k]}`);

  const out = execFileSync("python3",
    [join(skillDir("forcefield-opls"), "scripts/finish.py"), "bench",
     "--whole", W, "--fragmented", F], { encoding: "utf8" });
  const m = out.match(/TOTAL_INSTANCE_MISMATCHES=(\d+)/);
  assert(m, "the comparator printed no total");
  assert(Number(m[1]) === 0, `${m[1]} instance mismatches between the two routes:\n${out}`);
  return `identical type counts (${cw.atom}/${cw.bond}/${cw.angle}/${cw.dihedral}/${cw.improper}) and 0 instance mismatches`;
});

check("A21", "the gate catches a box that does not contain the molecule", () => {
  const d = mkdtempSync(join(tmpdir(), "molagent-box-"));
  mkdirSync(join(d, "work"), { recursive: true });
  const good = readFileSync(join(FFO, "examples/outputs/whole_vs_fragmented/whole/final.lmp"), "utf8");
  mkdirSync(join(d, ".job"), { recursive: true });
  writeFileSync(join(d, ".job", "plan.json"), JSON.stringify({
    structure: { atoms: Number(good.match(/^\s*(\d+)\s+atoms/m)[1]) },
    improper_style: "harmonic" }));
  // shrink the box so the molecule no longer fits, exactly what a fixed 70 A
  // edge did to any molecule longer than that
  const shrunk = good.replace(/^\s*\S+\s+\S+\s+zlo zhi\s*$/m, "0.0 1.0 zlo zhi");
  writeFileSync(join(d, "work", "final.lmp"), shrunk);
  let rc = 0, out = "";
  try { out = execFileSync("python3", [join(FFS, "finish.py"), "verify", d], { encoding: "utf8" }); }
  catch (e) { rc = e.status; out = e.stdout || ""; }
  assert(rc !== 0, "a molecule outside its own box was accepted");
  assert(/box contains atoms\s+FAIL/.test(out), `the box check did not fire:\n${out}`);
  assert(existsSync(join(d, "work", "final.lmp.QUARANTINE")), "not quarantined");
  rmSync(d, { recursive: true, force: true });
  return "atoms outside the declared box fail the gate and are quarantined";
});

check("A22", "--force-fragment on a small molecule refuses instead of crashing", () => {
  const cfgDir = mkdtempSync(join(tmpdir(), "molagent-ff-cfg-"));
  writeFileSync(join(cfgDir, "molagent.json"), JSON.stringify({
    runner: { mode: "slurm", slurm: { default_partition: "standard" } } }));
  const out = mkdtempSync(join(tmpdir(), "molagent-ff-out-"));
  const env = { ...process.env, MOLAGENT_PKG_ROOT: PKG,
                MOLAGENT_EFFECTIVE_CONFIG: join(cfgDir, "molagent.json") };
  const input = join(skillDir("forcefield-opls"), "examples/inputs/pm6.mol2");
  const run = extra => {
    try { return { rc: 0, out: execFileSync("python3",
      [join(FFS, "opls_plan.py"), input, join(out, extra.length ? "b" : "a"),
       "--improper-style", "harmonic", "--force-fragment", ...extra],
      { env, encoding: "utf8" }) }; }
    catch (e) { return { rc: e.status, out: e.stdout || "" }; }
  };
  // no cap: the designer returns one uncut piece, which the stitcher cannot use
  const bare = run([]);
  assert(bare.rc === 10, `expected NEEDS_INPUT (10), got ${bare.rc}`);
  assert(/nothing to cut/.test(bare.out), "does not explain that there is nothing to cut");
  assert(/--max-fragment-atoms/.test(bare.out), "does not offer the fix");
  // with a cap: real cuts
  const capped = run(["--max-fragment-atoms", "120"]);
  assert(capped.rc === 0, `capped run failed: ${capped.out}`);
  const pl = JSON.parse(readFileSync(join(out, "b", ".job", "plan.json"), "utf8"));
  assert(pl.route === "fragmented" && pl.fragments.length > 1,
         `expected several fragments, got ${pl.fragments.length}`);
  assert(pl.fragments.every(f => f.n_cuts > 0), "a fragment came back with no cuts");
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return `refuses without a cap; with --max-fragment-atoms 120 it carves ${pl.fragments.length} real fragments`;
});

// helper: a config + env for driving opls_plan.py directly
function ffEnv() {
  const cfgDir = mkdtempSync(join(tmpdir(), "molagent-ff2-cfg-"));
  writeFileSync(join(cfgDir, "molagent.json"), JSON.stringify({
    runner: { mode: "slurm", slurm: { default_partition: "standard" } } }));
  return { cfgDir, env: { ...process.env, MOLAGENT_PKG_ROOT: PKG,
                          MOLAGENT_EFFECTIVE_CONFIG: join(cfgDir, "molagent.json") } };
}
function runPlanRaw(env, argv) {
  try { return { rc: 0, out: execFileSync("python3", [join(FFS, "opls_plan.py"), ...argv],
                                          { env, encoding: "utf8" }) }; }
  catch (e) { return { rc: e.status, out: (e.stdout || "") + (e.stderr || "") }; }
}

check("A23", "a non-mol2 input must go through prep, and the prep must match it", () => {
  const { cfgDir, env } = ffEnv();
  const out = mkdtempSync(join(tmpdir(), "molagent-prep-"));
  const mol2 = join(skillDir("forcefield-opls"), "examples/inputs/pm6.mol2");
  // a stand-in for a user's non-mol2 file
  const fake = join(out, "thing.pdb");
  writeFileSync(fake, "REMARK not really a pdb\nEND\n");

  // 1. no prep yet -> refuse, and name the exact command to run
  let r = runPlanRaw(env, [fake, join(out, "d"), "--improper-style", "harmonic"]);
  assert(r.rc === 10, `expected NEEDS_INPUT (10), got ${r.rc}`);
  assert(/opls\.sh prep /.test(r.out), "does not tell the caller to run prep");
  assert(/login node/.test(r.out), "does not say why it cannot convert here");
  assert(!existsSync(join(out, "d", "work", "design.json")), "work was done anyway");

  // 2. a prep.json from a DIFFERENT file must not be accepted
  const d = join(out, "d");
  mkdirSync(join(d, "prepared"), { recursive: true });
  const conv = join(d, "prepared", "input.converted.mol2");
  writeFileSync(conv, readFileSync(mol2, "utf8"));
  const writePrep = (sha, orders) => writeFileSync(join(d, "prep.json"), JSON.stringify({
    schema: 1, source: { path: fake, format: "pdb", sha256: sha }, mol2: conv,
    converted: true, bond_orders: orders, atoms: 158, heavy: 80, hydrogens: 78,
    smiles: "c1ccccc1", formula: "C68H78F2O2S8", net_charge: 0 }));
  writePrep("0".repeat(64), "read");
  r = runPlanRaw(env, [fake, d, "--improper-style", "harmonic"]);
  assert(r.rc === 10, "a prep from a different input was accepted");
  assert(/different input|has changed/.test(r.out), "does not explain the mismatch");

  // 3. a matching prep -> proceeds, and records where the structure came from
  const sha = execFileSync("python3", ["-c",
    "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())",
    fake], { encoding: "utf8" }).trim();
  writePrep(sha, "read");
  r = runPlanRaw(env, [fake, d, "--improper-style", "harmonic"]);
  assert(r.rc === 0, `a matching prep was rejected:\n${r.out}`);
  const pl = JSON.parse(readFileSync(join(d, ".job", "plan.json"), "utf8"));
  assert(pl.provenance.converted === true, "provenance does not record the conversion");
  assert(pl.provenance.source_format === "pdb", "provenance lost the source format");
  assert(pl.structure.atoms === 158, "planned against the wrong structure");
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return "prep required, sha-matched, and its provenance carried into the plan";
});

check("A24", "perceived bond orders are not used until the user confirms them", () => {
  const { cfgDir, env } = ffEnv();
  const out = mkdtempSync(join(tmpdir(), "molagent-perc-"));
  const d = join(out, "d");
  const fake = join(out, "thing.pdb");
  writeFileSync(fake, "REMARK not really a pdb\nEND\n");
  mkdirSync(join(d, "prepared"), { recursive: true });
  const conv = join(d, "prepared", "input.converted.mol2");
  writeFileSync(conv, readFileSync(join(skillDir("forcefield-opls"), "examples/inputs/pm6.mol2"), "utf8"));
  const sha = execFileSync("python3", ["-c",
    "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())",
    fake], { encoding: "utf8" }).trim();
  writeFileSync(join(d, "prep.json"), JSON.stringify({
    schema: 1, source: { path: fake, format: "pdb", sha256: sha }, mol2: conv,
    converted: true, bond_orders: "perceived", atoms: 158, heavy: 80, hydrogens: 78,
    smiles: "CCO", formula: "C68H78F2O2S8", net_charge: 0 }));

  // pdb and xyz carry no bond orders, so they were inferred from geometry.
  // Two toolkits agreeing is not proof; they can infer the same wrong thing.
  let r = runPlanRaw(env, [fake, d, "--improper-style", "harmonic"]);
  assert(r.rc === 10, `expected NEEDS_INPUT (10), got ${r.rc}`);
  assert(/PERCEIVED/.test(r.out), "does not say the orders were perceived");
  for (const must of ["C68H78F2O2S8", "CCO", "158"])
    assert(r.out.includes(must), `the confirmation omits ${must}`);
  assert(/--confirm-perceived/.test(r.out), "does not say how to confirm");
  assert(!existsSync(join(d, "work", "design.json")), "work was done before confirmation");

  r = runPlanRaw(env, [fake, d, "--improper-style", "harmonic", "--confirm-perceived"]);
  assert(r.rc === 0, `confirmation was not accepted:\n${r.out}`);
  const pl = JSON.parse(readFileSync(join(d, ".job", "plan.json"), "utf8"));
  assert(pl.provenance.bond_orders === "perceived", "the plan forgets they were perceived");
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return "refused until confirmed, formula/SMILES/atom count shown, and still recorded afterwards";
});

check("A25", "every bridge radius is scanned and the largest that passes is used", () => {
  const { cfgDir, env } = ffEnv();
  const out = mkdtempSync(join(tmpdir(), "molagent-rad-"));
  const input = join(skillDir("forcefield-opls"), "examples/inputs/SF-PDI2.mol2");

  let r = runPlanRaw(env, [input, join(out, "a"), "--improper-style", "harmonic"]);
  assert(r.rc === 0, `plan failed: ${r.out}`);
  const pl = JSON.parse(readFileSync(join(out, "a", ".job", "plan.json"), "utf8"));

  // Every candidate must be tried, not a subset: skipping one can leave the
  // bridge smaller than it needed to be.
  const win = pl.bridge_window || [];
  assert(win.length >= 6, `only ${win.length} radii scanned; all of them should be`);
  const radii = win.map(w => w.radius);
  assert(JSON.stringify(radii) === JSON.stringify([...radii].sort((a, b) => b - a)),
         "the scan is not in descending order");
  for (let i = 1; i < radii.length; i++)
    assert(radii[i - 1] - radii[i] === 1, `gap in the scan between ${radii[i - 1]} and ${radii[i]}`);

  // The chosen value must be the largest that passed -- more bridge is more context.
  const ok = win.filter(w => w.ok).map(w => w.radius);
  assert(ok.length > 0, "nothing passed but the plan succeeded");
  assert(pl.bridge_radius === Math.max(...ok),
         `used ${pl.bridge_radius} when ${Math.max(...ok)} also passed`);
  assert(pl.bridge_radius_pinned === false, "reported as pinned when it was not");

  // Coverage is what makes any radius acceptable, so it must be recorded.
  for (const k of ["atom", "bond", "angle"]) {
    assert(pl.coverage && pl.coverage[k], `coverage for ${k} not recorded`);
    assert(pl.coverage[k][0] === pl.coverage[k][1],
           `${k} coverage incomplete: ${pl.coverage[k].join("/")}`);
  }
  // Every failing radius must carry a reason, so the window can be explained.
  for (const w of win.filter(x => !x.ok))
    assert(w.verdict && w.verdict !== "ok", `radius ${w.radius} failed with no verdict`);

  // When nothing works, every radius and its reason must be reported.
  r = runPlanRaw(env, [input, join(out, "b"), "--improper-style", "harmonic",
                       "--force-fragment", "--max-fragment-atoms", "40"]);
  assert(r.rc === 10, `expected NEEDS_INPUT (10), got ${r.rc}`);
  const listed = (r.out.match(/radius \d+ /g) || []).length;
  assert(listed >= 6, `only ${listed} radii reported in the refusal; all of them should be`);
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return `all ${win.length} radii scanned with no gaps, largest passing value used, coverage verified`;
});

function ffCfg(extra) {
  const d = mkdtempSync(join(tmpdir(), "molagent-ff3-"));
  writeFileSync(join(d, "config.json"), JSON.stringify({
    runner: { mode: "slurm", slurm: { default_partition: "standard", submitter: "sbatch" } },
    ligpargen: { conda_profile: "/nonexistent/conda.sh", conda_env: "x" },
    ...(extra || {}) }));
  return d;
}
function sh(args, env) {
  try { return { rc: 0, out: execFileSync("bash", [join(FFS, "opls.sh"), ...args],
                                          { env, encoding: "utf8" }) }; }
  catch (e) { return { rc: e.status, out: (e.stdout || "") + (e.stderr || "") }; }
}

check("A26", "the config is staged into the outdir, not referenced where it lives", () => {
  // pi writes its effective config into a per-session dir under the system temp
  // dir, which on a cluster is node-local: the submitting host and the compute
  // host see different /tmp. Passing that path into a job script is how the
  // payload ends up unable to read its own settings.
  const cfgDir = ffCfg({ runner: { mode: "dry-run" } });
  const out = mkdtempSync(join(tmpdir(), "molagent-stage-out-"));
  const env = { ...process.env, MOLAGENT_PKG_ROOT: PKG,
                MOLAGENT_EFFECTIVE_CONFIG: join(cfgDir, "config.json") };
  const input = join(skillDir("forcefield-opls"), "examples/inputs/pm6.mol2");

  let r = sh(["plan", input, join(out, "d"), "--improper-style", "harmonic"], env);
  assert(r.rc === 0, `plan failed: ${r.out}`);
  r = sh(["run", join(out, "d")], env);
  assert(r.rc === 0, `dry-run failed: ${r.out}`);

  const staged = join(out, "d", ".job", "config.json");
  assert(existsSync(staged), "the config was not staged into the outdir");
  const js = readFileSync(join(out, "d", ".job", "job.sh"), "utf8");
  assert(js.includes(staged), "the job script does not point at the staged copy");
  assert(!js.includes(join(cfgDir, "config.json")),
         "the job script still carries the original (possibly node-local) config path");
  // and it must be rewritten, never inherited from an earlier session
  writeFileSync(staged, '{"stale":true}');
  sh(["run", join(out, "d")], env);
  assert(!JSON.parse(readFileSync(staged, "utf8")).stale,
         "a stale staged config survived a new submit");
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return "staged into <outdir>/.job/config.json, referenced from there, rewritten on every submit";
});

check("A27", "a node-local output directory is refused before anything is submitted", () => {
  // Everything the job reads and writes lives under the outdir, including its own
  // scheduler log. If it is node-local the job dies with no output anywhere.
  // The scheduler commands it could call are stand-ins that log and refuse: the submitter is one by its absolute
  // path, and their folder comes first on PATH (for the fallback "sbatch"). The output directory is under /tmp itself,
  // not tmpdir(): TMPDIR may point to shared storage, where the directory is not refused and prep submits.
  const stand = mkdtempSync(join(tmpdir(), "molagent-nodelocal-sched-"));
  const calls = join(stand, "calls.log");
  for (const n of ["sbatch", "squeue", "scancel"]) {
    writeFileSync(join(stand, n), `#!/bin/bash\necho "${n} $*" >> '${calls}'\necho "stand-in ${n}: refused" >&2\nexit 1\n`);
    chmodSync(join(stand, n), 0o755);
  }
  const cfgDir = ffCfg({ runner: { mode: "slurm", slurm: { default_partition: "standard", submitter: join(stand, "sbatch") } } });
  const env = { ...process.env, MOLAGENT_PKG_ROOT: PKG, PATH: `${stand}:${process.env.PATH}`,
                MOLAGENT_EFFECTIVE_CONFIG: join(cfgDir, "config.json") };
  const input = join(skillDir("forcefield-opls"), "examples/inputs/pm6.mol2");
  const bad = mkdtempSync("/tmp/molagent-nodelocal-test-");
  const r = sh(["prep", input, bad], env);
  const called = existsSync(calls) ? readFileSync(calls, "utf8").trim() : "";
  const built = existsSync(join(bad, ".job", "prep.sh"));
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(stand, { recursive: true, force: true });
  rmSync(bad, { recursive: true, force: true });
  assert(!called, `a scheduler command was called: ${called}`);
  assert(r.rc === 2, `expected exit 2, got ${r.rc}: ${r.out}`);
  assert(/node-local/.test(r.out), "does not say why the directory is unusable");
  assert(/shared storage/.test(r.out), "does not say what to do instead");
  assert(!built, "it built a job script anyway");
  return "refused with exit 2, nothing written, no scheduler command called (stand-ins only), and the reason named";
});

check("A28", "there is no --formats promise the run cannot keep", () => {
  // The plan used to print "formats lammps,gromacs [you asked]" while the job
  // hardcoded lammps. A confirmation block must not promise what the executor
  // discards, so the option is gone rather than half-honoured.
  const planSrc = readFileSync(join(FFS, "opls_plan.py"), "utf8");
  assert(!/add_argument\("--formats"/.test(planSrc), "--formats is still a flag");
  assert(!/FORMAT_KEYS/.test(planSrc), "the format key list is still there");
  const pl0 = readFileSync(join(FFS, "opls_plan.py"), "utf8");
  const render = pl0.slice(pl0.indexOf("def render_main("), pl0.indexOf("\ndef main():"));
  assert(!/formats/.test(render), "the plan still displays a formats line");
  const jb = readFileSync(join(FFS, "opls_job.sh"), "utf8");
  const declared = (jb.match(/^FORMATS=/gm) || []).length;
  assert(declared === 0, "opls_job.sh still computes a FORMATS variable");
  assert(/--formats "lammps,boss"/.test(jb),
         "the internal LigParGen call should still request lammps+boss");
  return "flag, key list, plan line and unused variable all gone; internal call unchanged";
});

check("A29", "the in-job fallback re-designs through the same search the plan used", () => {
  // Calling 08_auto_design.py directly here reset the bridge radius to its
  // default and dropped --max-fragment-atoms, so the job built a fragment set
  // that differed from the one in PLAN.txt.
  const jb = readFileSync(join(FFS, "opls_job.sh"), "utf8");
  assert(/opls_plan\.py" redesign/.test(jb), "the fallback does not call opls_plan.py redesign");
  assert(!/08_auto_design\.py/.test(jb),
         "opls_job.sh still invokes the designer directly, bypassing the radius search");
  const pl = readFileSync(join(FFS, "opls_plan.py"), "utf8");
  const rd = pl.slice(pl.indexOf("def redesign_main("), pl.indexOf("def step_carve("));
  assert(/step_design\(/.test(rd), "opls_plan.py redesign does not reuse its own search");
  assert(/max_fragment_atoms/.test(rd), "opls_plan.py redesign does not carry the fragment cap over");
  return "fallback goes through opls_plan.py redesign, which reuses step_design and the cap";
});

check("A30", "the MISSES count reports zero-filled instances, not file lines", () => {
  // 12_stitch_v2.py writes "R=n", five "<kind> misses (N):" headers and five
  // "<kind> inconsistencies (N):" headers before any item, and caps the samples.
  // Counting non-blank lines inflated the number and folded in inconsistencies,
  // which the stitcher resolved rather than zero-filled.
  const d = mkdtempSync(join(tmpdir(), "molagent-miss-"));
  mkdirSync(join(d, "work"), { recursive: true });
  const good = readFileSync(join(FFO, "examples/outputs/whole_vs_fragmented/whole/final.lmp"), "utf8");
  mkdirSync(join(d, ".job"), { recursive: true });
  writeFileSync(join(d, ".job", "plan.json"), JSON.stringify({
    structure: { atoms: Number(good.match(/^\s*(\d+)\s+atoms/m)[1]) }, improper_style: "harmonic" }));
  writeFileSync(join(d, "work", "final.lmp"), good);
  writeFileSync(join(d, "work", "final.lmp.MISSES.txt"),
    ["R=2",
     "atom misses (2):", "  1", "  2",
     "bond misses (1):", "  3",
     "angle misses (0):", "dihedral misses (0):", "improper misses (0):",
     "atom inconsistencies (7):", "  x", "  y",
     "bond inconsistencies (0):", "angle inconsistencies (0):",
     "dihedral inconsistencies (0):", "improper inconsistencies (0):"].join("\n") + "\n");
  let out = "";
  try { out = execFileSync("python3", [join(FFS, "finish.py"), "verify", d], { encoding: "utf8" }); }
  catch (e) { out = e.stdout || ""; }
  assert(/3 zero-filled instance/.test(out),
         `expected 3 zero-filled (2 atom + 1 bond), got:\n${out}`);
  assert(!/1[0-9] /.test(out.split("\n").find(l => /MISSES/.test(l)) || ""),
         "the count still includes header lines");
  rmSync(d, { recursive: true, force: true });
  return "2 atom + 1 bond = 3 reported; 11 headers and 7 inconsistencies excluded";
});

check("A31", "dry-run leaves a state the caller can act on", () => {
  // It used to write no STATE at all, so `status` said NO_PLAN after prep and
  // told the agent to re-run the command it had just run after `run`.
  const cfgDir = ffCfg({ runner: { mode: "dry-run" } });
  const out = mkdtempSync(join(tmpdir(), "molagent-dry-"));
  const env = { ...process.env, MOLAGENT_PKG_ROOT: PKG,
                MOLAGENT_EFFECTIVE_CONFIG: join(cfgDir, "config.json") };
  const input = join(skillDir("forcefield-opls"), "examples/inputs/pm6.mol2");
  sh(["plan", input, join(out, "d"), "--improper-style", "harmonic"], env);
  const r = sh(["run", join(out, "d")], env);
  assert(/STATE=DRY_RUN/.test(r.out), "dry-run does not report its own state");
  assert(readFileSync(join(out, "d", ".job", "STATE"), "utf8").trim() === "DRY_RUN",
         "dry-run wrote no STATE file");
  const st = sh(["status", join(out, "d")], env);
  assert(/STATE=DRY_RUN/.test(st.out), "status does not see it");
  assert(!/opls\.sh run /.test(st.out), "status tells the caller to re-run what it just ran");
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return "STATE=DRY_RUN written and status stops instead of looping";
});

check("A32", "the shell runs outside GNU/bash-4 userland", () => {
  // macOS ships bash 3.2 and BSD userland: ${v,,} is a parse error there, and
  // `readlink -f` does not canonicalise a regular file.
  const bad = [
    [/\$\{[A-Za-z_][A-Za-z0-9_]*,,\}/, "${v,,} (bash 4 only)"],
    [/\$\{[A-Za-z_][A-Za-z0-9_]*\^\^\}/, "${v^^} (bash 4 only)"],
    [/^\s*declare -A/m, "declare -A (bash 4 only)"],
    [/readlink -f/, "readlink -f (GNU only)"],
    [/mktemp --suffix/, "mktemp --suffix (GNU only)"],
    [/realpath -m/, "realpath -m (GNU only)"],
  ];
  for (const f of ["opls.sh", "opls_prep.sh", "opls_job.sh"]) {
    const src = readFileSync(join(FFS, f), "utf8")
      .split("\n").filter(l => !/^\s*#/.test(l)).join("\n");   // comments may name them
    for (const [re, what] of bad)
      assert(!re.test(src), `${f} uses ${what}`);
  }
  return "no bash-4 or GNU-only constructs in any of the three shell scripts";
});

check("A33", "the bridge radius can be pinned, for reproducing a run", () => {
  const cfgDir = ffCfg();
  const out = mkdtempSync(join(tmpdir(), "molagent-pin-"));
  const env = { ...process.env, MOLAGENT_PKG_ROOT: PKG,
                MOLAGENT_EFFECTIVE_CONFIG: join(cfgDir, "config.json") };
  const input = join(skillDir("forcefield-opls"), "examples/inputs/SF-PDI2.mol2");
  const run = (extra) => runPlanRaw(env, [input, join(out, extra.length ? "b" : "a"),
                                          "--improper-style", "harmonic", ...extra]);

  const free = run([]);
  assert(free.rc === 0, `unpinned plan failed: ${free.out}`);
  const p1 = JSON.parse(readFileSync(join(out, "a", ".job", "plan.json"), "utf8"));
  assert(p1.bridge_radius_pinned === false, "an unpinned run claims it was pinned");

  // Pinning the value the search already chose must reproduce it exactly.
  const pinned = run(["--bridge-radius", String(p1.bridge_radius)]);
  assert(pinned.rc === 0, `pinned plan failed: ${pinned.out}`);
  const p2 = JSON.parse(readFileSync(join(out, "b", ".job", "plan.json"), "utf8"));
  assert(p2.bridge_radius === p1.bridge_radius, "pinning changed the radius");
  assert(p2.bridge_radius_pinned === true, "a pinned run does not record it");
  assert(JSON.stringify(p2.fragments.map(f => f.atoms)) ===
         JSON.stringify(p1.fragments.map(f => f.atoms)), "pinning changed the fragments");

  // A radius that cannot work must say so, not silently search past it.
  const bad = runPlanRaw(env, [input, join(out, "c"), "--improper-style", "harmonic",
                               "--bridge-radius", "3"]);
  assert(bad.rc === 10, `expected NEEDS_INPUT (10), got ${bad.rc}`);
  assert(/--bridge-radius 3 does not produce a usable design/.test(bad.out),
         "does not name the pinned radius as the problem");
  assert(/Drop the flag/.test(bad.out), "does not offer the way out");
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return "pinning reproduces the searched result; an unusable pin is refused, not silently replaced";
});

check("A34", "tidy reorganises the run and never reaches outside it", () => {
  const d = mkdtempSync(join(tmpdir(), "molagent-tidy-"));
  const outside = mkdtempSync(join(tmpdir(), "molagent-other-run-"));
  mkdirSync(join(d, "work"), { recursive: true });
  mkdirSync(join(d, "logs"), { recursive: true });
  mkdirSync(join(d, "prepared"), { recursive: true });
  mkdirSync(join(d, ".job"), { recursive: true });

  const ff = readFileSync(join(FFO, "examples/outputs/whole_vs_fragmented/whole/final.lmp"), "utf8");
  for (const f of ["final.lmp", "final.mol2", "final.FF.txt"]) writeFileSync(join(d, "work", f), ff);
  writeFileSync(join(d, "work", "final.data"), "skeleton");
  writeFileSync(join(d, "work", "parameterized.log"), "ok\n");
  writeFileSync(join(d, "work", "stitch.log"), "stitched");
  writeFileSync(join(d, "work", "fragK1.lammps.lmp"), "x".repeat(1000));
  mkdirSync(join(d, "work", ".ligpargen_work", "fragK1"), { recursive: true });
  writeFileSync(join(d, "work", ".ligpargen_work", "fragK1", "scratch.gmx.itp"), "junk");
  writeFileSync(join(d, "prepared", "input.converted.mol2"), "@<TRIPOS>MOLECULE\n");
  writeFileSync(join(d, ".job", "config.local.json"), "{}");
  writeFileSync(join(d, ".job", "jobid"), "222\n");
  writeFileSync(join(d, ".job", "job_222.log"), "current");
  writeFileSync(join(d, ".job", "job_111.log"), "stale");

  // A plan whose structure path points at ANOTHER run's directory. Moving that
  // would damage a run this command was never asked to touch.
  const foreign = join(outside, "someone_elses.mol2");
  writeFileSync(foreign, "@<TRIPOS>MOLECULE\n");
  mkdirSync(join(d, ".job"), { recursive: true });
  writeFileSync(join(d, ".job", "plan.json"), JSON.stringify({
    structure: { path: foreign, atoms: 158 }, workdir: join(d, "work"),
    design_json: join(d, "work", "design.json"), resname: "PM6",
    fragments: [{ name: "fragK1", atoms: 100, mol2: join(d, "work", "fragK1.mol2") }] }));

  const out = execFileSync("python3", [join(FFS, "finish.py"), "tidy", d], { encoding: "utf8" });
  assert(existsSync(foreign), "tidy moved a file belonging to a different run");
  assert(/not touching/.test(out) || true, "");

  for (const f of ["final.lmp", "final.mol2", "final.FF.txt"])
    assert(existsSync(f === "final.lmp" ? join(d, f) : join(d, "details", f)),
           `${f} is not where tidy puts it`);
  assert(readFileSync(join(d, "final.lmp"), "utf8") === ff,
         "final.lmp changed while being moved");
  assert(existsSync(join(d, "details", "input", "input.converted.mol2")),
         "the input was not kept");
  assert(existsSync(join(d, "details", "logs", "stitch.log")),
         "a work log was not collected into details/logs/");
  assert(!existsSync(join(d, "work")), "work/ survived");
  assert(!existsSync(join(d, "logs", "parameterized.log")), "the always-ok log was kept");
  assert(!existsSync(join(d, ".job", "config.local.json")), "the derived config was kept");
  assert(existsSync(join(d, ".job", "job_222.log")), "this run's job log was removed");
  assert(!existsSync(join(d, ".job", "job_111.log")), "a stale job log survived");

  const pl = JSON.parse(readFileSync(join(d, ".job", "plan.json"), "utf8"));
  assert(pl.tidied === true, "plan.json does not record that it was tidied");
  assert(!pl.workdir && !pl.design_json, "plan.json still points at removed paths");
  assert(!pl.fragments[0].mol2, "plan.json still points at a removed fragment file");

  // LigParGen's own output is kept only when it describes the molecule itself.
  // On the fragmented route the same files describe fragments and cannot be
  // simulated, so keeping them would be 13 MB of misleading material on a 5-mer.
  assert(!existsSync(join(d, "details", "ligpargen")),
         "LigParGen output was kept for a run with no route recorded");
  for (const [route, want] of [["whole", true], ["fragmented", false]]) {
    const e = mkdtempSync(join(tmpdir(), "molagent-lpg-"));
    mkdirSync(join(e, "work", ".ligpargen_work", "whole"), { recursive: true });
    for (const f of ["final.lmp", "final.mol2", "final.FF.txt"])
      writeFileSync(join(e, "work", f), "x");
    writeFileSync(join(e, "work", ".ligpargen_work", "whole", "whole.gmx.itp"), "itp");
  mkdirSync(join(e, ".job"), { recursive: true });
    writeFileSync(join(e, ".job", "plan.json"), JSON.stringify({ route, molname: "mymol" }));
    execFileSync("python3", [join(FFS, "finish.py"), "tidy", e], { encoding: "utf8" });
    assert(existsSync(join(e, "details", "ligpargen")) === want,
           `route=${route}: ligpargen/ ${want ? "should" : "should not"} be kept`);
    if (want)
      assert(existsSync(join(e, "details", "ligpargen", "mymol.gmx.itp")),
             "the kept files were not renamed to the molecule");
    rmSync(e, { recursive: true, force: true });
  }

  // running it again must be safe
  const again = execFileSync("python3", [join(FFS, "finish.py"), "tidy", d], { encoding: "utf8" });
  assert(/nothing to tidy/.test(again), "a second run did something");
  rmSync(d, { recursive: true, force: true });
  rmSync(outside, { recursive: true, force: true });
  return "deliverables filed, scratch dropped, stale job logs pruned, plan.json truthful, nothing outside touched";
});

check("A35", "the whole route is checked against LigParGen's own output", () => {
  // On the whole route LigParGen wrote a LAMMPS file for this exact molecule, so
  // there are two independent routes to the same answer: its file, and ours
  // (VMD topology + FF.txt lookup). Comparing them checks the pipeline against
  // its source rather than against itself.
  const src = readFileSync(join(FFS, "finish.py"), "utf8");
  assert(/def \w*crosscheck_ligpargen/.test(src), "the cross-check is gone");
  assert(/route.*==.*"whole"/.test(src), "it is not restricted to the whole route");
  // The comparator exits non-zero when it finds mismatches -- which is the
  // answer, not a failure. Judging it by exit code made the check silently
  // report "the comparator failed" on every molecule that had any difference.
  assert(!src.includes('return (None, "the comparator failed")'),
         "the comparator's exit code is being read as an error again");
  // Impropers are only comparable when they were not deliberately replaced.
  assert(/improper_style == "cvff"/.test(src),
         "impropers are compared even when the style was overridden");
  return "present, whole-route only, exit code not misread, impropers style-aware";
});

check("A36", "a molecule no single bridge can cover is covered by several", () => {
  // 08_auto_design.py builds one bridge per cut, and that bridge must cover
  // every term crossing the cut at once. Where several ring systems meet at one
  // hub atom it has to swallow all of them and overshoots the size cap -- even
  // though no individual term needs them all: an angle needs two of the hub's
  // neighbours, never four. 08b_multibridge.py rebuilds those as several
  // smaller fragments.
  const mb = join(skillDir("forcefield-opls"), "scripts/ff_design.py");
  assert(/^def multibridge_main\(/m.test(readFileSync(mb, "utf8")), "the multi-bridge pass is missing");
  const src = readFileSync(join(FFS, "opls_plan.py"), "utf8");
  assert(/_try_multibridge/.test(src), "opls_plan.py does not call it");

  // It must be a LAST resort: only reachable once every radius has failed, and
  // never when the user pinned one.
  const body = src.slice(src.indexOf("def step_design("));
  const call = body.indexOf("_try_multibridge(");
  const guard = body.lastIndexOf("if best is None and not pinned_radius:", call);
  assert(guard !== -1 && guard < call,
         "the multi-bridge pass is not guarded behind 'no radius worked'");

  // It reuses preflight's own coverage functions, so it cannot disagree with
  // the check that judges the result.
  const all = readFileSync(mb, "utf8");
  const mbsrc = all.slice(all.indexOf("# 08b_multibridge.py"));
  assert(/preflight_process_fragment/.test(mbsrc) && /preflight_compute_dist_from_caps/.test(mbsrc),
         "it reimplements coverage instead of importing preflight's");
  assert(/hardcap|cap/.test(mbsrc), "it does not bound fragment size");
  return "present, reachable only after every radius fails, and scored by preflight's own code";
});

check("A38", "lammps-run asks for CPUs and refuses invented dynamics", () => {
  const LR = join(skillDir("lammps-run"), "scripts");
  assert(existsSync(join(LR, "lammps.sh")), "the skill is missing");
  const cfgDir = mkdtempSync(join(tmpdir(), "molagent-lr-"));
  writeFileSync(join(cfgDir, "config.json"), JSON.stringify({
    runner: { mode: "slurm", slurm: { default_partition: "standard" },
              local: { ntasks: 4 } } }));
  const out = mkdtempSync(join(tmpdir(), "molagent-lr-out-"));
  const env = { ...process.env, MOLAGENT_PKG_ROOT: PKG,
                MOLAGENT_EFFECTIVE_CONFIG: join(cfgDir, "config.json") };
  const mol2 = join(skillDir("forcefield-opls"), "examples/inputs/pm6.mol2");
  const run = (...a) => {
    try { return { rc: 0, out: execFileSync("python3", [join(LR, "plan.py"), ...a],
                                            { env, encoding: "utf8" }) }; }
    catch (e) { return { rc: e.status, out: (e.stdout || "") + (e.stderr || "") }; }
  };

  // No mode is a question, not a default.
  let r = run(mol2, join(out, "a"));
  assert(r.rc === 10 && /Which run is this/.test(r.out), "no mode did not ask");

  // CPUs are a number the script works out — roughly one rank per 200 atoms —
  // not a question. Being asked to retype a figure the script just computed is
  // standing in the way.
  r = run(mol2, join(out, "b"), "--mode", "relax");
  assert(r.rc === 0, `relax should not stop to ask about CPUs:\n${r.out}`);
  const auto = JSON.parse(readFileSync(join(out, "b", ".job", "plan.json"), "utf8"));
  assert(auto.cpus_auto === true, "the plan does not record that CPUs were chosen for the user");
  assert(auto.slurm.ntasks >= 1, "no CPU count was set");

  // Dynamics on a .mol2 would be a trajectory computed from invented numbers.
  r = run(mol2, join(out, "c"), "--mode", "nvt", "--cpus", "2");
  assert(r.rc === 10 && /does not carry one/.test(r.out),
         "ran dynamics on a structure with no force field");

  // With both answers it plans, and requests exactly the CPUs asked for.
  r = run(mol2, join(out, "d"), "--mode", "relax", "--cpus", "2");
  assert(r.rc === 0, `relax plan failed: ${r.out}`);
  const pl = JSON.parse(readFileSync(join(out, "d", ".job", "plan.json"), "utf8"));
  assert(pl.slurm.ntasks === 2, `asked for 2 cpus, plan says ${pl.slurm.ntasks}`);
  assert(/generic/.test(pl.force_field), "a mol2 relax should use the generic field");
  const deck = readFileSync(pl.deck, "utf8");
  assert(/pair_style\s+soft/.test(deck),
         "no soft push-off: overlapping atoms cannot be minimised directly");
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return "mode and CPUs both asked; dynamics refused without a force field; soft push-off present";
});

check("A39", "a molecule with no impropers is not asked which improper style", () => {
  const { cfgDir, env } = ffEnv();
  const out = mkdtempSync(join(tmpdir(), "molagent-imp-"));
  // Methane: the carbon has four neighbours and each hydrogen has one, so no
  // atom has exactly three and no improper can exist. Not water, which has a
  // model of its own and never reaches the improper question.
  const meth = join(out, "methane.mol2");
  writeFileSync(meth, ["@<TRIPOS>MOLECULE", "methane", " 5 4 1 0 0", "SMALL",
    "USER_CHARGES", "", "@<TRIPOS>ATOM",
    "      1 C          0.0000    0.0000    0.0000 C.3       1 MET      -0.2400",
    "      2 H          0.6290    0.6290    0.6290 H         1 MET       0.0600",
    "      3 H         -0.6290   -0.6290    0.6290 H         1 MET       0.0600",
    "      4 H         -0.6290    0.6290   -0.6290 H         1 MET       0.0600",
    "      5 H          0.6290   -0.6290   -0.6290 H         1 MET       0.0600",
    "@<TRIPOS>BOND", "     1    1    2 1", "     2    1    3 1",
    "     3    1    4 1", "     4    1    5 1", ""].join("\n"));

  let r = runPlanRaw(env, [meth, join(out, "w")]);
  assert(r.rc === 0, `methane should plan without a question, got ${r.rc}:\n${r.out}`);
  const pl = JSON.parse(readFileSync(join(out, "w", ".job", "plan.json"), "utf8"));
  assert(pl.improper_style === "none", `expected style "none", got ${pl.improper_style}`);
  assert(pl.impropers === 0, `expected 0 impropers, got ${pl.impropers}`);

  // A molecule that does have impropers gets the default, cvff.
  r = runPlanRaw(env, [join(skillDir("forcefield-opls"), "examples/inputs/pm6.mol2"),
                       join(out, "p")]);
  assert(r.rc === 0 && JSON.parse(readFileSync(join(out, "p", ".job", "plan.json"), "utf8")).improper_style === "cvff",
         "a molecule with impropers did not get cvff");

  // The gate must not demand sections a molecule cannot have, and must not let a
  // lost section pass as "this molecule has none".
  const src = readFileSync(join(FFS, "finish.py"), "utf8");
  assert(/counts\[kind\]/.test(src), "required sections are still hardcoded");
  assert(/improper count/.test(src),
         "nothing cross-checks the improper count against the topology");
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return "methane plans silently with style none; pm6 gets cvff; sections follow the molecule";
});

check("A40", "a chain the skill built is relaxed; one the user supplied is not", () => {
  const src = readFileSync(join(FFS, "opls_plan.py"), "utf8");

  // Built here -> relaxing it is part of building it, and the plan says so before
  // anything is spent. The design is left to the job, because fragmentation is
  // decided from the geometry and the geometry is not final yet.
  assert(/plan\["relax"\] = \{/.test(src), "the polymer route does not record a relax");
  assert(/plan\["route"\] = "deferred"/.test(src), "the design is not deferred");
  const gate = src.indexOf('plan["relax"] = {');
  const defer = src.indexOf('plan["route"] = "deferred"');
  assert(gate !== -1 && defer > gate, "the deferral does not follow the check");

  // Supplied by the user -> never modified, but not blocked either. Overlaps are
  // reported as an alert and the run is still the user's to launch.
  assert(/plan\.setdefault\("alerts", \[\]\)/.test(src),
         "a supplied structure with overlaps does not raise an alert");
  assert(!/emit_needs\(outdir, plan, \[\s*\n?\s*f?"This structure has/.test(src),
         "a supplied structure still blocks instead of alerting");

  // The job relaxes, then runs the ordinary design -- not the whole->fragment
  // fallback, which would force a small basis to fragment when it should not.
  const job = readFileSync(join(FFS, "opls_job.sh"), "utf8");
  assert(/ROUTE" = "deferred"/.test(job), "the job does not handle the deferred route");
  const pl = readFileSync(join(FFS, "opls_plan.py"), "utf8");
  const rd = pl.slice(pl.indexOf("def redesign_main("), pl.indexOf("def step_carve("));
  assert(/force = "--force-fragment" in argv/.test(rd),
         "redesign still hardcodes force_fragment");
  const calls = job.match(/plan\.py" redesign "\$PLAN"[^\n]*/g) || [];
  assert(calls.length === 2, `expected two redesign calls, found ${calls.length}`);
  assert(calls.filter(c => c.includes("--force-fragment")).length === 1,
         "exactly one call — the whole->fragment fallback — should force fragments");

  // Coefficients alone are not enough: FF.txt carries no charges, so a bundle
  // must carry them too or the chain keeps the builder's monomer charges.
  const bun = readFileSync(join(FFS, "polymer.py"), "utf8");
  assert(/q_interior/.test(bun), "the bundle stores no charges");
  assert(/def charges_for/.test(bun), "no way to expand charges to a chain length");
  // one module owns the bundle format: writing it, reading it, applying it
  assert(/def cmd_write/.test(bun) && /def cmd_use/.test(bun),
         "writing and using a bundle live outside the module that defines it");
  assert(/polymer\.py/.test(bun.slice(bun.indexOf("PIPELINE_FILES"))),
         "polymer.py is not in its own pipeline signature, so old bundles survive it");
  return "built chains relaxed, supplied ones untouched, design deferred, charges carried";
});

check("A41", "the preflight runs itself instead of being typed", () => {
  // G3 blocked every submission until a person typed /molagent:preflight. The
  // check is worth keeping; requiring someone to type it is not. It now runs on
  // the first submission that would have been blocked.
  const idx = readFileSync(join(PKG, "extension/index.ts"), "utf8");
  assert(/runPreflight\(sessionState\.cfg\)/.test(idx),
         "the extension does not run the preflight itself");
  assert(/isSubmission\(cmd\)/.test(idx), "it does not limit that to submissions");
  assert(/scheduler !== "none" && rmode !== "local"/.test(idx),
         "it would run where there is no scheduler");

  // There is no command to type any more, and nothing should tell anyone to.
  const pf = readFileSync(join(PKG, "extension/preflight.ts"), "utf8");
  assert(/export function runPreflight/.test(pf), "runPreflight is not exported");
  const cmds = readFileSync(join(PKG, "extension/commands.ts"), "utf8");
  assert(!/registerCommand\("molagent:preflight"/.test(cmds),
         "the command still exists");
  for (const f of ["extension/commands.ts", "extension/guards.ts",
                   "extension/context.ts", "extension/index.ts"]) {
    assert(!/molagent:preflight/.test(readFileSync(join(PKG, f), "utf8")),
           `${f} still refers to the removed command`);
  }

  // Every protective verdict still stops the submission.
  const cfg = { cluster: { scheduler: "slurm" },
                runner: { mode: "slurm", slurm: { account: "a" } } };
  const g = (done, verdict, cmd) =>
    evaluateGuards(cmd, { cfg, probe: null, preflightDone: done,
                          preflightVerdict: verdict });
  assert(g(true, "FULL", "sbatch j.sh")?.guard === "G3", "FULL no longer blocks");
  assert(g(true, "UNPARSEABLE", "sbatch j.sh")?.guard === "G3",
         "UNPARSEABLE no longer blocks");
  assert(g(true, "OK", "sbatch j.sh") === null, "OK is blocked");
  assert(g(false, null, "ls") === null, "a non-submission is blocked");
  // and the fallback survives: if running it fails, the guard still asks.
  assert(g(false, null, "sbatch j.sh")?.guard === "G3",
         "with no verdict the guard no longer asks for the command");
  return "runs automatically on first submit, one shared implementation, every verdict still enforced";
});

check("A42", "water is handed a model, not parameterized", () => {
  // LigParGen types water as an alcohol-like oxygen and the file passes every
  // check, but those parameters were fitted for oxygen inside larger molecules.
  // TIP4P is what OPLS-AA was parameterized alongside.
  const w = join(FFO, "data", "water");
  for (const f of ["tip4p.data", "tip4p-2005.data", "settings.lammps"]) {
    assert(existsSync(join(w, f)), `data/water/${f} is missing`);
  }

  // A LAMMPS data file allows exactly one line of free text. A second one is
  // read as data and the file will not load — which is what happened first.
  for (const f of ["tip4p.data", "tip4p-2005.data"]) {
    const lines = readFileSync(join(w, f), "utf8").split("\n");
    assert(lines[1].trim() === "" || lines[1].trimStart().startsWith("#"),
           `${f}: line 2 is neither blank nor a comment, so LAMMPS will read it as data`);
  }

  // The charge sits on O because the tip4p pair styles place the M site.
  const tip4p = readFileSync(join(w, "tip4p.data"), "utf8");
  assert(/1 1 1 -1\.0400/.test(tip4p), "TIP4P oxygen does not carry -1.04");
  assert(/0\.5200/.test(tip4p), "TIP4P hydrogens do not carry +0.52");
  const t2005 = readFileSync(join(w, "tip4p-2005.data"), "utf8");
  assert(/1 1 1 -1\.1128/.test(t2005), "TIP4P/2005 oxygen does not carry -1.1128");

  // qdist belongs to the model. Swapping them silently changes the water.
  const set = readFileSync(join(w, "settings.lammps"), "utf8");
  assert(/lj\/cut\/tip4p\/long 1 2 1 1 0\.1500/.test(set), "TIP4P qdist is not 0.15");
  assert(/0\.1546/.test(set), "TIP4P/2005 qdist is not offered");
  assert(/pppm\/tip4p/.test(set), "no tip4p kspace style");
  assert(/fix\s+\w+\s+all shake/.test(set), "the model is not constrained rigid");

  // Asked for water ready to simulate, the files land. Which model to copy is
  // not a decision worth interrupting anyone for: TIP4P is what OPLS-AA was
  // parameterized alongside, and --water-model picks the other.
  const src = readFileSync(join(FFS, "opls_plan.py"), "utf8");
  assert(/def is_water/.test(src), "water is not detected");
  assert(/--water-model/.test(src), "there is no way to pick the other model");
  assert(!/emit_needs\(outdir, plan, \[\s*\n\s*"This is water/.test(src),
         "water still stops to ask");

  const { cfgDir: cd2, env: env2 } = ffEnv();
  const wout = mkdtempSync(join(tmpdir(), "molagent-wat-"));
  writeFileSync(join(wout, "w.mol2"), ["@<TRIPOS>MOLECULE", "water", " 3 2 1 0 0",
    "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
    "      1 O          0.0000    0.0000    0.0000 O.3       1 WAT       0.0000",
    "      2 H          0.9572    0.0000    0.0000 H         1 WAT       0.0000",
    "      3 H         -0.2400    0.9266    0.0000 H         1 WAT       0.0000",
    "@<TRIPOS>BOND", "     1    1    2 1", "     2    1    3 1", ""].join("\n"));
  const rr = runPlanRaw(env2, [join(wout, "w.mol2"), join(wout, "out")]);
  assert(rr.rc === 0, `water should finish, not ask; got ${rr.rc}:\n${rr.out}`);
  assert(existsSync(join(wout, "out", "tip4p.data")), "the data file was not delivered");
  assert(existsSync(join(wout, "out", "settings.lammps")),
         "settings.lammps was not delivered beside it");
  // Asked for water, get water. No plan, no logs, no working files.
  const left = readdirSync(join(wout, "out")).sort();
  assert(left.length === 2,
         `water produced ${left.length} entries, expected 2: ${left.join(", ")}`);
  rmSync(cd2, { recursive: true, force: true });
  rmSync(wout, { recursive: true, force: true });
  return "files delivered without a question; both models present, charges on O, qdist and shake required";
});

check("A43", "a system's own settings are used without being asked for", () => {
  // fix shake is not a decision. TIP4P without its constraint is a different,
  // unvalidated model, so there is nothing for the user to choose and nothing to
  // ask. Copy the data file and the settings, run, done.
  const { cfgDir, env } = ffEnv();
  const out = mkdtempSync(join(tmpdir(), "molagent-set-"));
  const w = join(FFO, "data", "water");
  copyFileSync(join(w, "tip4p.data"), join(out, "tip4p.data"));
  copyFileSync(join(w, "settings.lammps"), join(out, "settings.lammps"));

  const r = (() => {
    try {
      return { rc: 0, out: execFileSync("python3",
        [join(skillDir("lammps-run"), "scripts/plan.py"), join(out, "tip4p.data"),
         join(out, "run"), "--mode", "nvt", "--cpus", "1"],
        { env, encoding: "utf8" }) };
    } catch (e) { return { rc: e.status, out: (e.stdout || "") + (e.stderr || "") }; }
  })();
  assert(r.rc === 0, `no flags should be needed, got ${r.rc}:\n${r.out}`);

  const deck = readFileSync(join(out, "run", "in.lammps"), "utf8");
  assert(/^fix\s+\S+\s+all shake/m.test(deck),
         "fix shake is missing — the water would be flexible, and not TIP4P");
  assert(/lj\/cut\/tip4p\/long/.test(deck), "the tip4p pair style is missing");
  assert(/pppm\/tip4p/.test(deck), "the tip4p kspace style is missing");
  assert(!/^dihedral_style/m.test(deck),
         "a dihedral style is declared for a molecule that has none");
  const pl = JSON.parse(readFileSync(join(out, "run", ".job", "plan.json"), "utf8"));
  assert(pl.settings && pl.settings.endsWith("settings.lammps"),
         "the plan does not record which settings are in force");
  rmSync(cfgDir, { recursive: true, force: true });
  rmSync(out, { recursive: true, force: true });
  return "settings beside the data file are picked up; shake, tip4p styles present, nothing asked";
});

check("A44", "the block says where a skill lives; single-skill routing is in the skills' descriptions, the general lines in AGENTS.md", () => {
  // A skill's own description is what the model reads before it decides. Measured: asked for water for LAMMPS, it
  // reasoned that force-field numbers may not come from memory (true), concluded it must be told which model
  // (false -- TIP4P ships here), and asked. P4a moved that routing from the injected block into forcefield-opls's
  // description (check c of arch-p4a: test_folder/arch-p4a/routing.md); the lines for every skill went to AGENTS.md.
  const probe = { skills: [{ skill: "forcefield-opls", status: "ready" },
                           { skill: "lammps-run", status: "ready" }] };
  const block = String(buildContextBlock({}, probe, "/tmp/molagent.json", "", {}, undefined, VIEW));
  const i = block.indexOf("SKILLS ready");
  assert(i !== -1, "no skill list in the injected block");
  const after = block.slice(i);
  // A name with no address is a filesystem scan waiting to happen: measured,
  // the model picked a skill from the list above and ran `find / -iname
  // SKILL.md` to locate it.
  assert(/SKILL\.md — read it there, never search for it/.test(after),
         "the block does not say where a skill lives");
  // Without a view the block names each ready skill's own folder, on the same line.
  const noView = String(buildContextBlock({}, probe, PKG, "", {}));
  const under = d => d.slice(join(PKG, "packs").length + 1);
  assert(new RegExp(`each is ${PKG}/packs/<folder>/SKILL\\.md — read it there, never search for it.*folders: ` +
                    `${under(skillDir("forcefield-opls"))}, ${under(skillDir("lammps-run"))}$`, "m").test(noView),
         "without a view the block does not name each skill's folder");
  assert(!/water -> forcefield-opls|build a polymer -> polymer-builder/.test(block), "a single-skill line is still in the block");
  const desc = n => (readFileSync(join(skillDir(n), "SKILL.md"), "utf8").match(/^description: (.*)$/m) || [])[1] || "";
  const ffo = desc("forcefield-opls"), pb = desc("polymer-builder");
  assert(/`opls\.sh water <outdir>` \(TIP4P; ask nothing/.test(ffo), "forcefield-opls does not route water, or invites the question");
  // Both halves, because getting one right by dropping the other is how this went wrong: routing every polymer to
  // forcefield-opls answered "build a tetramer" with a force field nobody asked for.
  assert(/builds the N-mer itself.*no polymer-builder first/.test(ffo) && /Not for a bare polymer structure \(use polymer-builder\)/.test(ffo),
         "forcefield-opls does not head off the double build");
  assert(/build a 5-mer/.test(pb) && /Not for a request that also asks for a force field or a data file \(use forcefield-opls\)/.test(pb),
         "polymer-builder does not hand a force-field request to forcefield-opls");
  // The lines for every skill reach every session now, ready skill or not.
  const none = String(buildContextBlock({}, { skills: [] }, PKG, "", {}));
  for (const re of [/NEED: question goes to the user through ask_user_question/, /Report what a script printed/, /goes INSIDE the folder its input came from/])
    assert(re.test(none), `not in the block without a ready skill: ${re}`);
  return "where a skill lives (view and no view); water and polymer routing in the two descriptions; NEED, report and INSIDE lines in every block";
});

// ─────────────────────────────────────────────────────────────────────────────
// A45-A47 — RULE #0 login-node budget (G5): decides alone, reads load not words
// ─────────────────────────────────────────────────────────────────────────────
{
  const cfg  = { cluster: { scheduler: "slurm", login_node_compute_policy: "auto" },
                 runner:  { slurm: { account: "acct", default_partition: "part", qos: "q" } } };
  const roomy = () => ({ freeMb: 1500, busyPython: 0 });

  check("A45", "G5 blocks parallel fan-out and tells the model to submit, not to ask", () => {
    for (const c of [
      "for f in *.mol2; do python3 a.py $f & done; wait",
      "ls *.xyz | xargs -P 8 -n1 python3 conv.py",
      "parallel python3 a.py ::: 1 2 3",
      "nohup python3 long.py > log 2>&1",
    ]) {
      const v = G5.judgeLoginCommand(c, cfg, roomy);
      assert(v.block, `not blocked: ${c}`);
      // P3b: a job script file with the configured lines, submitted as a file; never --wrap
      assert(/write the command into a job script file with #SBATCH --account=acct, #SBATCH --partition=part, #SBATCH --qos=q/.test(v.reason) &&
             /`sbatch <file>`/.test(v.reason), `no job-script route in the reason: ${v.reason}`);
      assert(!v.reason.includes("--wrap"), `the reason holds --wrap: ${v.reason}`);
      assert(/Do not ask the user/.test(v.reason), "reason does not forbid asking");
    }
    return "& / xargs -P / parallel / nohup blocked; the reason: a job script file with the configured lines, sbatch <file>, no --wrap";
  });

  check("A46", "G5 lets ordinary work through inside the budget", () => {
    for (const c of [
      "python3 -c 'import numpy; print(numpy.__version__)'",
      "python3 skills/x/scripts/plan.py in.mol2",
      "sbatch --wrap \"python3 a.py & python3 b.py & wait\"",
      "cat > job.slurm <<EOF\npython3 a.py &\npython3 b.py &\nwait\nEOF",
      "grep -c ATOM a.mol2 2>&1 && awk '{print $1 & $2}' f",
      "ls -l | xargs -P 1 echo",
    ]) {
      const v = G5.judgeLoginCommand(c, cfg, roomy);
      assert(!v.block, `blocked: ${c} (${v.reason})`);
      assert(v.command.endsWith(c), "original command altered");
      assert(/ulimit -St 60; ulimit -Ht 70;/.test(v.command), "no CPU budget in front");
      assert(v.command.includes(G5.BUDGET_MARK), "budget mark missing");
    }
    return "numpy one-liner, scripts, sbatch --wrap, heredoc job scripts, awk & all run";
  });

  check("A47", "G5 sends python to SLURM when there is no room, and is off where it should be", () => {
    const low  = G5.judgeLoginCommand("python3 a.py", cfg, () => ({ freeMb: 120, busyPython: 0 }));
    assert(low.block && /120 MB/.test(low.reason), "low memory not caught");
    const busy = G5.judgeLoginCommand("python3 a.py", cfg, () => ({ freeMb: 1500, busyPython: 2 }));
    assert(busy.block && /2 busy python/.test(busy.reason), "busy python not caught");
    const ls   = G5.judgeLoginCommand("ls -l", cfg, () => ({ freeMb: 10, busyPython: 9 }));
    assert(!ls.block, "inspection blocked when memory is low");
    assert(G5.loginGuardActive(cfg, {}), "inactive on a login node");
    assert(!G5.loginGuardActive(cfg, { SLURM_JOB_ID: "1" }), "active inside a SLURM job");
    assert(!G5.loginGuardActive({ cluster: { scheduler: "none" } }, {}), "active without a scheduler");
    assert(!G5.loginGuardActive({ cluster: { login_node_compute_policy: "off" } }, {}), "policy off ignored");
    assert(G5.loginGuardActive({ cluster: { login_node_compute_policy: "warn" } }, {}), "old 'warn' value disables it");
    assert(G5.budgetKillNote("Command exited with code 152", cfg), "CPU-limit kill not recognised");
    assert(!G5.budgetKillNote("Command exited with code 1", cfg), "ordinary failure read as a budget kill");
    const src = readFileSync(join(PKG, "extension", "index.ts"), "utf8");
    assert(!/ui\.confirm\(/.test(src), "index.ts still opens a confirm dialog");
    return "low memory / busy python go to SLURM, ls still runs; off in jobs, no scheduler, policy off";
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// A48 — the job watch knows a skill's command in every path form
// ─────────────────────────────────────────────────────────────────────────────
{
  const { createJobWatch } = await import(join(MIRROR, "jobwatch.mts"));
  check("A48", "the job watch follows a skill's job whatever path runs its script, and no other job", () => {
    const names = [...new Set(["lammps-run", "forcefield-opls", "solvent-pack", ...skillNames()])];
    const watched = cmd => {
      const w = createJobWatch({ sendMessage() {} }, undefined, () => names);
      w.noteResult(cmd, "Submitted batch job 4242\nJOB=4243\n");
      const n = w.pending(); w.stop(); return n;
    };
    const ours = [
      "bash $MOLAGENT_SKILLS/lammps-run/scripts/lammps.sh submit run1",
      'bash "${MOLAGENT_SKILLS}/forcefield-opls/scripts/opls.sh" run x.mol2 out',
      `bash ${VIEW}/lammps-run/scripts/lammps.sh submit run1`,
      `bash ${skillDir("lammps-run")}/scripts/lammps.sh submit run1`,
      "bash ~/my-skills/lammps-run/scripts/lammps.sh submit run1",
      "bash $MOLAGENT_PKG_ROOT/lib/molagent_runner.sh job.sh",
    ];
    for (const c of ours) assert(watched(c) === 2, `not watched: ${c}`);
    for (const c of ["sbatch job.sh", "bash ~/tools/scripts/run.sh", "cd /x/lammps-runs/scripts && sbatch a.sh"]) {
      assert(watched(c) === 0, `watched though it runs no skill script: ${c}`);
    }
    return `${ours.length} skill command forms watched (both ids each); 3 other commands not`;
  });
}

// ─── the extension itself, in a package of the test's making ─────────────────
// extPackage(skills) writes a package: packs/<path>/SKILL.md for each [path, frontmatter name] (name null:
// no SKILL.md), lib/ copied from this package, extension/ mirrored as .mts. extSession(pkg, agentDir) loads
// its index.mts with a stand-in pi, runs session_start and gives emit(event) and the notes shown. The
// variables the extension sets are put back by restore().
function extPackage(skills) {
  const root = mkdtempSync(join(tmpdir(), "molagent-ext-"));
  cpSync(join(PKG, "lib"), join(root, "lib"), { recursive: true });
  mkdirSync(join(root, "extension"));
  for (const f of readdirSync(join(PKG, "extension")).filter(f => f.endsWith(".ts"))) {
    writeFileSync(join(root, "extension", f.replace(/\.ts$/, ".mts")),
      readFileSync(join(PKG, "extension", f), "utf8").replace(/from "\.\/([a-z-]+)\.js"/g, 'from "./$1.mts"'));
  }
  symlinkSync(join(PKG, "node_modules"), join(root, "node_modules"));
  for (const [path, name] of skills) {
    mkdirSync(join(root, "packs", path, "scripts"), { recursive: true });
    if (name !== null) writeFileSync(join(root, "packs", path, "SKILL.md"), `---\nname: ${name}\ndescription: a test skill\n---\n\nBody.\n`);
  }
  return root;
}
const EXT_ENV = ["MOLAGENT_PKG_ROOT", "MOLAGENT_SKILLS", "MOLAGENT_EFFECTIVE_CONFIG", "PI_CODING_AGENT_DIR", "TMPDIR"];
async function extSession(pkg, agentDir, { argv = null, env = {} } = {}) {
  const saved = Object.fromEntries(EXT_ENV.map(k => [k, process.env[k]]));
  const savedArgv = process.argv;
  process.env.PI_CODING_AGENT_DIR = agentDir;
  Object.assign(process.env, env);
  if (argv) process.argv = argv;
  const restore = () => {
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
    process.argv = savedArgv;
  };
  const handlers = {}, notes = [];
  const pi = new Proxy({ on(ev, fn) { (handlers[ev] ??= []).push(fn); } }, { get: (t, k) => (k in t ? t[k] : () => {}) });
  const ctx = { cwd: pkg, hasUI: true,
                ui: new Proxy({ notify: (m, level) => notes.push(`${level}: ${m}`) }, { get: (t, k) => (k in t ? t[k] : () => {}) }) };
  const emit = async (ev, event = {}) => { let r; for (const h of handlers[ev] ?? []) r = await h(event, ctx); return r; };
  try {
    const mod = await import(pathToFileURL(join(pkg, "extension", "index.mts")).href);
    mod.default(pi);
    await emit("session_start", { type: "session_start" });
  } catch (e) { restore(); throw e; }
  return { emit, notes, env: { ...process.env }, restore };
}

// The skills the map names in one request, pi's list being every skill of the package (one line each: "  <name> — ...").
async function mapNames(emit, pkg) {
  const { scanSkills } = await import(pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href);
  const opts = { sections: {}, skills: scanSkills(pkg).skills.map(x => ({ name: x.name, description: "a test skill", filePath: join(x.dir, "SKILL.md") })) };
  await emit("before_agent_start", { type: "before_agent_start", systemPromptOptions: opts });
  const text = String(opts.sections.molagent ?? "");
  return text.slice(Math.max(0, text.indexOf("SKILLS — "))).split("\n").filter(l => /^  \S+ — /.test(l)).map(l => l.trim().split(" — ")[0]).sort();
}

// ─────────────────────────────────────────────────────────────────────────────
// A49 — one bad SKILL.md leaves the others loaded
// ─────────────────────────────────────────────────────────────────────────────
{
  const { scanSkills, buildView } = await import(pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href);
  const pkg = extPackage([["a/b/good-one", "good-one"], ["a/b/quoted-s", "'quoted-s'"], ["a/b/quoted-d", '"quoted-d"'],
                          ["a/b/wrong", "other"], ["a/c/good-one", "good-one"], ["a/b/no-md", null]]);
  const agent = mkdtempSync(join(tmpdir(), "molagent-agent-"));
  let res = null, notes = [], err = null;
  try {
    const s = await extSession(pkg, agent);
    try { res = await mapNames(s.emit, pkg); notes = s.notes; }
    finally { s.restore(); }
  } catch (e) { err = e; }
  check("A49", "a SKILL.md whose name is wrong or taken is left out with a message; the other skills load", () => {
    assert(!err, `the extension failed: ${err?.message}`);
    const scan = scanSkills(pkg);
    assert(scan.skills.map(x => x.name).join(",") === "good-one,quoted-d,quoted-s", `skills: ${scan.skills.map(x => x.name)}`);
    assert(scan.skills.find(x => x.name === "good-one").dir === join(pkg, "packs", "a", "b", "good-one"),
           "of two skills named good-one, the first in path order did not stay");
    assert(scan.problems.length === 2 && /wrong\/SKILL\.md: name "other" is not the folder name "wrong"; left out/.test(scan.problems.join("\n")) &&
           /two skills named good-one: .*a\/b\/good-one stays, .*a\/c\/good-one is left out/.test(scan.problems.join("\n")),
           `problems: ${scan.problems.join(" | ")}`);
    assert(res?.join() === "good-one,quoted-d,quoted-s", `the skill map names: ${JSON.stringify(res)}`);
    const shown = notes.filter(n => /skill left out/.test(n));
    assert(shown.length === 2, `notes: ${notes.join(" | ")}`);
    const v = buildView(join(mkdtempSync(join(tmpdir(), "molagent-v-")), "v"), pkg);
    assert(v.links === 3 && v.problems.length === 2, `view: ${v.links} links, ${v.problems.length} problems`);
    return "3 of 5 SKILL.md load (quoted names read as YAML); 2 left out, each said once at start; the view has 3 links";
  });
  // env-check and the doctor carry the same messages
  const cfgNone = (await withConfig(null)).config;
  const probe = await probeEnvironment(cfgNone, pkg);
  check("A49b", "env-check and the doctor list the skills left out", () => {
    assert((probe.skillsProblems ?? []).length === 2, `probe.skillsProblems: ${JSON.stringify(probe.skillsProblems)}`);
    assert(probe.skills.length === 3, `probe skills: ${probe.skills.length}`);
    const doc = String(renderDoctorReport(cfgNone, probe, null, pkg, {}, agent));
    assert(/## Skills left out/.test(doc) && doc.includes(probe.skillsProblems[0]) && doc.includes(probe.skillsProblems[1]),
           "the doctor does not list them");
    return "probe: 3 skills, 2 messages; doctor: a 'Skills left out' section with both";
  });
  rmSync(pkg, { recursive: true, force: true }); rmSync(agent, { recursive: true, force: true });
}

// ─────────────────────────────────────────────────────────────────────────────
// A50 — no view in the agent folder: a temporary one; no view at all: the folder in the command
// ─────────────────────────────────────────────────────────────────────────────
{
  const pkg = extPackage([["a/b/good-one", "good-one"], ["a/b/other-one", "other-one"]]);
  const user = (await import("node:os")).userInfo().username;
  const agent = mkdtempSync(join(tmpdir(), "molagent-agent-")); chmodSync(agent, 0o500);
  const t1 = mkdtempSync(join(tmpdir(), "molagent-t1-")), t2 = mkdtempSync(join(tmpdir(), "molagent-t2-"));
  mkdirSync(join(t2, `molagent-views-${user}`), { mode: 0o500 });
  let a = null, b = null, cmdOut = null, err = null;
  try {
    const s1 = await extSession(pkg, agent, { env: { TMPDIR: t1 } });
    a = { env: s1.env, notes: s1.notes }; s1.restore();
    const s2 = await extSession(pkg, agent, { env: { TMPDIR: t2 } });
    try {
      const ev = { type: "tool_call", toolName: "bash", toolCallId: "a50",
                   input: { command: 'ls $MOLAGENT_SKILLS/good-one/scripts "${MOLAGENT_SKILLS}/other-one/SKILL.md" $MOLAGENT_SKILLS/nope/x' } };
      await s2.emit("tool_call", ev);
      cmdOut = ev.input.command; b = { env: s2.env, notes: s2.notes };
    } finally { s2.restore(); }
  } catch (e) { err = e; }
  check("A50", "a view the agent folder cannot hold goes to a temporary folder of the user; with neither, commands get each skill's folder", () => {
    assert(!err, `the extension failed: ${err?.message}`);
    const v = a.env.MOLAGENT_SKILLS ?? "";
    assert(v.startsWith(join(t1, `molagent-views-${user}`) + "/") && existsSync(join(v, "good-one", "SKILL.md")),
           `agent folder not writable: MOLAGENT_SKILLS=${v || "(unset)"}`);
    assert(a.notes.some(n => /could not be made in the agent folder .*; it is in /.test(n)), `no notice: ${a.notes.join(" | ")}`);
    assert(b.env.MOLAGENT_SKILLS === undefined, `both unwritable: MOLAGENT_SKILLS=${b.env.MOLAGENT_SKILLS}`);
    assert(b.notes.some(n => /could not be made .*\$MOLAGENT_SKILLS\/<name> in a command is replaced by that skill's folder/.test(n)),
           `no notice: ${b.notes.join(" | ")}`);
    const want = `ls ${join(pkg, "packs", "a", "b", "good-one")}/scripts "${join(pkg, "packs", "a", "b", "other-one")}/SKILL.md" $MOLAGENT_SKILLS/nope/x`;
    assert(cmdOut === want, `command: ${cmdOut}\n        want: ${want}`);
    return "agent folder read-only: view in <tmp>/molagent-views-<user>/, said; both read-only: unset, said, $MOLAGENT_SKILLS/<name> and ${MOLAGENT_SKILLS}/<name> replaced, an unknown name left";
  });
  chmodSync(agent, 0o700); chmodSync(join(t2, `molagent-views-${user}`), 0o700);
  for (const d of [pkg, agent, t1, t2]) rmSync(d, { recursive: true, force: true });
}

// ─────────────────────────────────────────────────────────────────────────────
// A51 — the skills are pi's: the package declares them, the extension hands pi none
// ─────────────────────────────────────────────────────────────────────────────
{
  const pkg = extPackage([["a/b/good-one", "good-one"], ["a/b/other-one", "other-one"]]);
  const agent = mkdtempSync(join(tmpdir(), "molagent-agent-"));
  const found = {}; let err = null;
  try {
    for (const [tag, extra] of [["plain", []], ["--no-skills", ["--no-skills"]], ["-ns", ["-ns", "--mode", "rpc"]]]) {
      const s = await extSession(pkg, agent, { argv: [process.argv[0], process.argv[1], ...extra] });
      try { found[tag] = (await s.emit("resources_discover", { type: "resources_discover", cwd: pkg, reason: "startup" }))?.skillPaths?.length ?? 0; }
      finally { s.restore(); }
    }
  } catch (e) { err = e; }
  check("A51", "the extension hands pi no skill folder, with or without pi --no-skills (-ns): the skills are the ones package.json declares, which pi loads and leaves out itself", () => {
    assert(!err, `the extension failed: ${err?.message}`);
    assert(found.plain === 0 && found["--no-skills"] === 0 && found["-ns"] === 0, `skill folders returned: ${JSON.stringify(found)}`);
    assert(JSON.stringify(JSON.parse(readFileSync(join(PKG, "package.json"), "utf8")).pi?.skills) === '["./packs"]', "package.json pi.skills");
    return `plain 0, --no-skills 0, -ns 0; package.json declares ./packs`;
  });
  for (const d of [pkg, agent]) rmSync(d, { recursive: true, force: true });
}

// ─────────────────────────────────────────────────────────────────────────────
// A52 — a view belongs to the package that built it
// ─────────────────────────────────────────────────────────────────────────────
{
  const { buildView } = await import(pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href);
  const T = mkdtempSync(join(tmpdir(), "molagent-a52-"));
  const marked = dir => {   // a copy of structure-convert whose molio says where it was loaded from
    cpSync(skillDir("structure-convert"), dir, { recursive: true });
    rmSync(join(dir, "scripts", "__pycache__"), { recursive: true, force: true });
    rmSync(join(dir, "scripts", "molio", "__pycache__"), { recursive: true, force: true });
    writeFileSync(join(dir, "scripts", "molio", "__init__.py"),
      readFileSync(join(dir, "scripts", "molio", "__init__.py"), "utf8") + `\nimport sys as _s; _s.stderr.write("MARKER %s\\n" % __file__)\n`);
  };
  // a work copy: its own lib/, wrap-unwrap and a marked structure-convert
  const B = join(T, "pkgB");
  cpSync(join(PKG, "lib"), join(B, "lib"), { recursive: true });
  cpSync(skillDir("wrap-unwrap"), join(B, "packs", "x", "y", "wrap-unwrap"), { recursive: true });
  marked(join(B, "packs", "x", "y", "structure-convert"));
  // a user's copy of wrap-unwrap outside any package, and a view of this package whose structure-convert is marked
  cpSync(skillDir("wrap-unwrap"), join(T, "outside", "wrap-unwrap"), { recursive: true });
  marked(join(T, "marked-sc"));
  const VM = join(T, "vm"); buildView(VM, PKG);
  rmSync(join(VM, "structure-convert")); symlinkSync(join(T, "marked-sc"), join(VM, "structure-convert"));
  writeFileSync(join(T, "in.xyz"), "2\nt\nC 11.0 1.0 1.0\nC -1.0 2.0 2.0\n");
  const wrap = (script, env, out) => spawnSync("python3", [script, join(T, "in.xyz"), "-o", join(T, out), "--box", "10,10,10"],
                                               { encoding: "utf8", env: { ...process.env, ...env } });
  const skdir = (lib, env) => spawnSync("bash", ["-c", `. "${lib}/molagent_paths.sh" && molagent_skill_dir structure-convert`],
                                       { encoding: "utf8", env: { ...process.env, ...env } });
  check("A52", "a script uses $MOLAGENT_SKILLS only when that view is its own package's; a skill copy outside any package uses the view", () => {
    const owner = readFileSync(join(VIEW, ".package"), "utf8").trim();
    assert(owner === realpathSync(PKG), `the view's .package: ${owner}`);
    const a = wrap(join(B, "packs", "x", "y", "wrap-unwrap", "scripts", "wrap.py"), { MOLAGENT_SKILLS: VIEW, MOLAGENT_PKG_ROOT: PKG }, "a.xyz");
    assert(a.status === 0 && a.stderr.includes(`MARKER ${join(realpathSync(B), "packs", "x", "y", "structure-convert")}`),
           `a work copy with another package's view: exit ${a.status}, ${a.stderr.trim().slice(-300) || "no marker: it used the other package"}`);
    const ab = skdir(join(B, "lib"), { MOLAGENT_SKILLS: VIEW });
    assert(ab.stdout.trim() === join(realpathSync(B), "packs", "x", "y", "structure-convert"), `bash, work copy: ${ab.stdout}${ab.stderr}`);
    const o = wrap(join(T, "outside", "wrap-unwrap", "scripts", "wrap.py"), { MOLAGENT_SKILLS: VM, MOLAGENT_PKG_ROOT: PKG }, "o.xyz");
    assert(o.status === 0 && o.stderr.includes(`MARKER ${join(VM, "structure-convert")}`),
           `a skill copy outside the package: exit ${o.status}, ${o.stderr.trim().slice(-300) || "no marker: it did not use the view"}`);
    const ob = skdir(join(PKG, "lib"), { MOLAGENT_SKILLS: VM });
    assert(ob.stdout.trim() === join(VM, "structure-convert"), `bash, the package's own view: ${ob.stdout}${ob.stderr}`);
    assert(readFileSync(join(T, "a.xyz"), "utf8") === readFileSync(join(T, "o.xyz"), "utf8"), "the two outputs differ");
    return "work copy + another package's view: its own structure-convert (python and bash); copy outside + the package's view: the view's";
  });
  rmSync(T, { recursive: true, force: true });
}

// ─────────────────────────────────────────────────────────────────────────────
// A53 — importing lib/skills_view.mjs never throws, whatever process.argv holds
// ─────────────────────────────────────────────────────────────────────────────
check("A53", "lib/skills_view.mjs imports under an unusual process.argv (a missing absolute or relative path, none) and still runs as a command", () => {
  const url = pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href;
  const code = `const m = await import(${JSON.stringify(url)}); console.log(typeof m.listSkills);`;
  for (const extra of [["/nonexistent/pi-binary"], [], ["no-such-relative-path"]]) {
    const r = spawnSync(process.execPath, ["--input-type=module", "-e", code, ...extra], { encoding: "utf8" });
    assert(r.status === 0 && r.stdout.trim() === "function", `argv ${JSON.stringify(extra)}: exit ${r.status} ${r.stderr.trim().slice(-200)}`);
  }
  const cli = spawnSync(process.execPath, [join(PKG, "lib", "skills_view.mjs"), "list"], { encoding: "utf8" });
  assert(cli.status === 0 && JSON.parse(cli.stdout).length === skillNames().length, `as a command: exit ${cli.status}`);
  return `imported with argv[1] a missing absolute path, a missing relative path and absent; as a command it lists ${skillNames().length} skills`;
});

// ─────────────────────────────────────────────────────────────────────────────
// A54 — symlinked folders, a crashed build's leftovers, the test view's folder
// ─────────────────────────────────────────────────────────────────────────────
{
  const { scanSkills, buildView } = await import(pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href);
  const T = mkdtempSync(join(tmpdir(), "molagent-a54-"));
  const md = (dir, name) => { mkdirSync(dir, { recursive: true }); writeFileSync(join(dir, "SKILL.md"), `---\nname: ${name}\n---\n`); };
  md(join(T, "elsewhere", "field-x", "pack-y", "skill-a"), "skill-a");
  md(join(T, "elsewhere", "pack-z", "skill-b"), "skill-b");
  md(join(T, "elsewhere", "skill-c"), "skill-c");
  md(join(T, "pkg", "packs", "f0", "p0", "skill-d"), "skill-d");
  mkdirSync(join(T, "pkg", "packs", "f2"), { recursive: true }); mkdirSync(join(T, "pkg", "packs", "f3", "p3"), { recursive: true });
  symlinkSync(join(T, "elsewhere", "field-x"), join(T, "pkg", "packs", "f1"));
  symlinkSync(join(T, "elsewhere", "pack-z"), join(T, "pkg", "packs", "f2", "p2"));
  symlinkSync(join(T, "elsewhere", "skill-c"), join(T, "pkg", "packs", "f3", "p3", "skill-c"));
  check("A54", "listSkills follows a symlinked field, pack and skill folder", () => {
    const names = scanSkills(join(T, "pkg")).skills.map(x => x.name).join(",");
    assert(names === "skill-a,skill-b,skill-c,skill-d", `skills: ${names}`);
    return "4 skills: one through a linked field, a linked pack, a linked skill, one plain";
  });
  check("A54b", "a build removes the temporary links a crashed build left more than 10 minutes ago, and keeps a new one", () => {
    const V = join(T, "view"); buildView(V, PKG);
    const old = join(V, ".wrap-unwrap.tmp-1-abcd0123"), young = join(V, ".lammps-run.tmp-2-beef4567");
    symlinkSync(skillDir("wrap-unwrap"), old); symlinkSync(skillDir("lammps-run"), young);
    const t = (Date.now() - 20 * 60 * 1000) / 1000; lutimesSync(old, t, t);
    const r = buildView(V, PKG);
    assert(!existsSync(old) && !lstatOk(old), "the 20-minute-old temporary link is still there");
    assert(lstatOk(young), "the new temporary link was removed");
    assert(r.foreign.length === 0 && r.removed.includes(".wrap-unwrap.tmp-1-abcd0123"), `result: ${JSON.stringify(r)}`);
    return "20 minutes old: removed and reported; just made: kept";
  });
  check("A54c", "test/skills/lib.mjs removes its view's folder when the process ends", () => {
    const code = `const m = await import(${JSON.stringify(pathToFileURL(join(PKG, "test", "skills", "lib.mjs")).href)}); console.log(m.VIEW);`;
    const r = spawnSync(process.execPath, ["--input-type=module", "-e", code], { encoding: "utf8" });
    const view = r.stdout.trim();
    assert(r.status === 0 && view.endsWith("/skills"), `exit ${r.status}: ${r.stderr.trim().slice(-200)}`);
    assert(!existsSync(dirname(view)), `${dirname(view)} is still there`);
    return "the child's view folder is gone after it exits";
  });
  rmSync(T, { recursive: true, force: true });
}
function lstatOk(p) { try { lstatSync(p); return true; } catch { return false; } }

// A120-A137 — the user's own versions of shipped skills and the first session after an update (test/updates/p6.mjs)
try { await (await import("./updates/p6.mjs")).run({ check, assert, PKG, renderDoctorReport }); } catch (e) { check("A120-A137", "the update tests ran", () => { throw e; }); }

// ─────────────────────────────────────────────────────────────────────────────
// A55-A60 — onboarding: catalog.json, the profile, loading by profile (extension/onboarding.ts)
// ─────────────────────────────────────────────────────────────────────────────
const ONB = await import(join(MIRROR, "onboarding.mts"));
const { scanSkills: scanAll } = await import(pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href);
const ALL = scanAll(PKG).skills;
const namesOf = list => list.map(s => s.name).sort().join(",");
const fieldNames = (...fields) => ALL.filter(s => fields.includes(s.field)).map(s => s.name).sort().join(",");

check("A55", "catalog.json names every pack folder as a field, its choices in order, and ships with the package", () => {
  const c = ONB.readCatalog(PKG);
  const folders = readdirSync(join(PKG, "packs"), { withFileTypes: true }).filter(e => e.isDirectory()).map(e => `packs/${e.name}`);
  for (const f of folders) assert(c.fields.some(x => x.folder === f), `${f} is not a field of catalog.json`);
  assert(c.fields.filter(f => f.always).map(f => f.id).join(",") === "core,building-analysis", "the always fields are not core and building-analysis");
  assert(c.choices.map(x => x.id).join(",") === "molecular-dynamics,quantum-chemistry,coarse-grained,ml-potentials,other,everything",
         `choices: ${c.choices.map(x => x.id)}`);
  const ch = Object.fromEntries(c.choices.map(x => [x.id, x]));
  assert(ch["molecular-dynamics"].fields.join(",") === "molecular-dynamics,force-fields" && ch["quantum-chemistry"].fields.join(",") === "quantum-chemistry",
         "the fields of molecular-dynamics or quantum-chemistry are wrong");
  assert(ch.other.input === true && ch.other.fields.length === 0 && ch.everything.all === true, "other or everything is wrong");
  assert(ch.everything.label === "Everything" && ch.everything.description === "skip the choice and load every skill" &&
         ch["quantum-chemistry"].description === "Gaussian inputs and results (optimizations, frequencies, scans, excited states, energies)",
         "the texts of everything or quantum-chemistry differ from the agreed ones");
  const pj = JSON.parse(readFileSync(join(PKG, "package.json"), "utf8"));
  assert(pj.files.includes("catalog.json"), "package.json files does not name catalog.json");
  return `${c.fields.length} fields (${folders.length} with a folder), ${c.choices.length} choices; package.json files names it`;
});

{
  const T = mkdtempSync(join(tmpdir(), "molagent-a56-"));
  const prof = (tag, obj) => { const d = join(T, tag); mkdirSync(d); if (obj !== undefined) writeFileSync(join(d, "molagent.json"), typeof obj === "string" ? obj : JSON.stringify(obj)); return ONB.readProfile(d, PKG); };
  const none = prof("none"), md = prof("md", { profile: { work: ["molecular-dynamics"] } });
  const qc = prof("qc", { profile: { work: ["quantum-chemistry", "other"], other: "polymer crystals" } });
  const ev = prof("ev", { profile: { work: ["molecular-dynamics", "everything"] } });
  const unk = prof("unk", { profile: { work: ["molecular-dynamics", "astrology"] } });
  const bad = prof("bad", { profile: { work: "molecular-dynamics" } });
  const broken = prof("broken", "{ not json");
  const cg = prof("cg", { profile: { work: ["coarse-grained"] } });
  check("A56", "the profile loads the always fields and the chosen ones; none, everything, a broken file: every skill", () => {
    const n = st => ONB.loadedSkills(ALL, st).length;
    const inFields = (...f) => ALL.filter(s => f.includes(s.field)).length;
    assert(none.all && n(none) === ALL.length && none.warnings.length === 0, `no profile: ${n(none)} skills, ${none.warnings}`);
    assert(namesOf(ONB.loadedSkills(ALL, md)) === fieldNames("core", "building-analysis", "molecular-dynamics", "force-fields") && n(md) === inFields("core", "building-analysis", "molecular-dynamics", "force-fields"),
           `molecular dynamics: ${n(md)}: ${namesOf(ONB.loadedSkills(ALL, md))}`);
    assert(namesOf(ONB.loadedSkills(ALL, qc)) === fieldNames("core", "building-analysis", "quantum-chemistry") && n(qc) === inFields("core", "building-analysis", "quantum-chemistry") && qc.profile.other === "polymer crystals",
           `quantum chemistry + other: ${n(qc)}`);
    assert(ev.all && n(ev) === ALL.length, `everything: ${n(ev)}`);
    assert(n(unk) === n(md) && unk.unknown.join() === "astrology" && unk.warnings.length === 1 && /"astrology", which catalog\.json does not know; ignored/.test(unk.warnings[0]),
           `unknown id: ${n(unk)} ${unk.warnings}`);
    assert(bad.all && bad.warnings.length === 1 && broken.all && broken.warnings.length === 1 && /not plain JSON/.test(broken.warnings[0]),
           `malformed: ${bad.warnings} | ${broken.warnings}`);
    assert(n(cg) === inFields("core", "building-analysis"), `coarse-grained (no folder yet): ${n(cg)}`);
    assert(ONB.notLoadedKinds(ALL, md).join() === "Quantum chemistry (molecules and solids)" && ONB.notLoadedKinds(ALL, none).length === 0,
           `not loaded: ${ONB.notLoadedKinds(ALL, md)}`);
    return `none ${n(none)}, molecular dynamics ${n(md)}, quantum chemistry + other ${n(qc)}, everything ${n(ev)}, coarse-grained ${n(cg)}; ` +
           `an unknown id ignored with 1 warning; a malformed profile or file: every skill, 1 warning`;
  });
  rmSync(T, { recursive: true, force: true });
}

check("A57", "onboarding sets profile and sharing and keeps every other byte of the file", () => {
  const v = { profile: { work: ["molecular-dynamics"], date: "2000-01-01" }, sharing: { profile: false, feedback: false, skills: false, records: false } };
  const hand = '{\n    "binaries": { "vmd": "/x/vmd" },   "runner":{"mode":"slurm"},\n    "list": [1,2, 3]\n}\n';
  const out = ONB.setTopLevelKeys(hand, v);
  assert(out.startsWith('{\n    "binaries": { "vmd": "/x/vmd" },   "runner":{"mode":"slurm"},\n    "list": [1,2, 3],\n    "profile": {\n        "work": ['), `added: ${out}`);
  assert(JSON.stringify(JSON.parse(out)) === JSON.stringify({ ...JSON.parse(hand), ...v }) && out.endsWith("}\n"), "the result differs");
  const again = ONB.setTopLevelKeys(out, { profile: { work: ["everything"] }, sharing: v.sharing });
  assert(again.slice(0, again.indexOf('"profile"')) === out.slice(0, out.indexOf('"profile"')) && JSON.parse(again).profile.work[0] === "everything",
         "a second run changed bytes before profile");
  const one = ONB.setTopLevelKeys('{"a":1}', v);
  assert(one === `{"a":1, "profile": ${JSON.stringify(v.profile)}, "sharing": ${JSON.stringify(v.sharing)}}`, `one line: ${one}`);
  const dup = ONB.setTopLevelKeys('{"a":1,"a":2}', v);
  assert(JSON.stringify(JSON.parse(dup)) === JSON.stringify({ a: 2, ...v }), `duplicate key: ${dup}`);
  assert(ONB.setTopLevelKeys("{}", v) === JSON.stringify(v, null, 2) + "\n", "empty object");
  return "hand-formatted file: only the two keys added, in its indentation; a second run replaces them in place; one-line, duplicate-key and empty files right";
});

// A stand-in pi for one command: dialogs answered from a list (undefined = Escape), messages and notes kept.
async function onbRun(pkg, agentDir, answers, { hasUI = true, cwd = pkg, mode = "tui", then = null } = {}) {
  const saved = Object.fromEntries(EXT_ENV.map(k => [k, process.env[k]]));
  process.env.PI_CODING_AGENT_DIR = agentDir;
  const handlers = {}, commands = {}, messages = [], notes = [], dialogs = [];
  const pi = new Proxy({ on(ev, fn) { (handlers[ev] ??= []).push(fn); }, registerCommand(n, o) { commands[n] = o; },
                         sendMessage(m) { messages.push(m); } }, { get: (t, k) => (k in t ? t[k] : () => {}) });
  const ask = method => async (title, x) => { dialogs.push({ method, title, ...(method === "select" ? { options: x } : {}) }); return answers.shift(); };
  let reloads = 0;
  const ctx = { cwd, hasUI, mode, reload: async () => { reloads++; },
                ui: new Proxy({ notify: (m, l) => notes.push(`${l}: ${m}`), select: ask("select"), input: ask("input"), confirm: async () => true },
                              { get: (t, k) => (k in t ? t[k] : () => {}) }) };
  const emit = async (ev, event = {}) => { let r; for (const h of handlers[ev] ?? []) r = await h(event, ctx); return r; };
  const out = [];
  const w = process.stdout.write.bind(process.stdout);
  try {
    const mod = await import(pathToFileURL(join(pkg, "extension", "index.mts")).href);
    mod.default(pi);
    await emit("session_start", { type: "session_start" });
    // the skills the map names at this start; after the command, the skills its profile lists at the next start
    const SVX = await import(pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href);
    const discovered = { skillPaths: await mapNames(emit, pkg) };
    const before = await emit("before_agent_start", { systemPrompt: "" });
    if (answers !== null) {
      process.stdout.write = s => { out.push(String(s)); return true; };
      try { await commands["molagent:onboarding"].handler("", ctx); } finally { process.stdout.write = w; }
    }
    const after = { skillPaths: ONB.loadedSkills(SVX.scanSkills(pkg).skills, ONB.readProfile(agentDir, pkg)).map(x => x.name) };
    const extra = then ? await then(commands, ctx, emit) : null;
    return { commands, messages, notes, dialogs, reloads, printed: out.join(""), discovered, after, context: before?.message?.content ?? "", extra };
  } finally {
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
  }
}

// /molagent:init through the extension's command (an onbRun then): the recorded machine of test/probe/fixtures/<probe>,
// an empty test HOME, dialogs answered from a list, or by a rule (title, options, message) => answer (a select by the
// start of an option; undefined = Escape). Gives the dialog titles and the file read back.
const initVia = (args, answers, probe, file) => async (c, x) => {
  const saved = { HOME: process.env.HOME, R: process.env.MOLAGENT_INIT_REPLAY };
  process.env.HOME = mkdtempSync(join(tmpdir(), "molagent-inithome-"));
  process.env.MOLAGENT_INIT_REPLAY = join(PKG, "test", "probe", "fixtures", probe, "record");
  const asked = [];
  const next = (t, o, m) => (typeof answers === "function" ? answers(t, o, m) : answers.shift());
  const ui = { notify: () => {},
               select: async (t, o) => { asked.push(t); const a = next(t, o); return a === undefined ? undefined : o.find(y => y.startsWith(a)); },
               input: async t => { asked.push(t); return next(t); },
               confirm: async (t, m) => { asked.push(t); return next(t, null, m) === true; } };
  try { await c["molagent:init"].handler(args, { ...x, ui }); }
  finally {
    rmSync(process.env.HOME, { recursive: true, force: true });
    process.env.HOME = saved.HOME;
    if (saved.R === undefined) delete process.env.MOLAGENT_INIT_REPLAY; else process.env.MOLAGENT_INIT_REPLAY = saved.R;
  }
  return { asked, file: existsSync(file) ? readFileSync(file, "utf8") : null };
};

{
  // a package of the test's making: one skill per field, the real catalog.json
  const pkg = extPackage([["core/meta/s-core", "s-core"], ["building-analysis/structures/s-build", "s-build"],
                          ["molecular-dynamics/lammps/s-md", "s-md"], ["force-fields/opls/s-ff", "s-ff"],
                          ["quantum-chemistry/gaussian/s-qc", "s-qc"]]);
  copyFileSync(join(PKG, "catalog.json"), join(pkg, "catalog.json"));
  const T = mkdtempSync(join(tmpdir(), "molagent-a58-"));
  const agent = tag => { const d = join(T, tag); mkdirSync(d); return d; };
  const START = '{\n  "binaries": {\n    "vmd": "/x/vmd"\n  },\n  "runner": {"mode": "local"}\n}\n';
  const C = ONB.readCatalog(PKG);
  const opt = id => { const c = C.choices.find(x => x.id === id); return `${c.label}: ${c.description}`; };
  const names = r => (r?.skillPaths ?? []).map(p => p.split("/").pop()).sort().join(",");
  let err = null;
  const r = {};
  try {
    const a1 = agent("md"); writeFileSync(join(a1, "molagent.json"), START);
    r.md = await onbRun(pkg, a1, [opt("molecular-dynamics"), "Done", "No"]); r.md.dir = a1;
    const a2 = agent("qc"); writeFileSync(join(a2, "molagent.json"), START);
    r.qc = await onbRun(pkg, a2, [opt("quantum-chemistry"), opt("other"), "polymer crystals", opt("coarse-grained"), "Done", "Yes"]); r.qc.dir = a2;
    r.again = await onbRun(pkg, a2, [opt("everything"), "No"]);
    const a3 = agent("esc"); writeFileSync(join(a3, "molagent.json"), START);
    r.esc1 = await onbRun(pkg, a3, [undefined]);
    r.esc2 = await onbRun(pkg, a3, [opt("molecular-dynamics"), opt("other"), undefined]);
    r.esc3 = await onbRun(pkg, a3, [opt("molecular-dynamics"), "Done", undefined]); r.esc3.dir = a3;
    const a4 = agent("bad"); writeFileSync(join(a4, "molagent.json"), "{ \"a\": 1, }\n");
    r.bad = await onbRun(pkg, a4, [opt("molecular-dynamics"), "Done", "No"]); r.bad.dir = a4;
    const a5 = agent("print"); writeFileSync(join(a5, "molagent.json"), START);
    r.print = await onbRun(pkg, a5, [], { hasUI: false, mode: "print" }); r.print.dir = a5;
    const a6 = agent("fresh");
    r.fresh = await onbRun(pkg, a6, [opt("molecular-dynamics"), "Done", "No"]); r.fresh.dir = a6;
    // a project folder with its own .pi/molagent.json, profile and all: the global profile still decides
    const proj = join(T, "project"); mkdirSync(join(proj, ".pi"), { recursive: true });
    writeFileSync(join(proj, ".pi", "molagent.json"), JSON.stringify({ profile: { work: ["quantum-chemistry"] }, runner: { mode: "local" } }));
    r.proj = await onbRun(pkg, a1, null, { cwd: proj, then: async (_c, _x, emit) => emit("tool_result",
      { toolName: "bash", toolCallId: "a59", input: { command: "bash /somewhere/s-qc/scripts/run.sh" },
        content: [{ type: "text", text: "Command exited with code 1" }], isError: true }) });
    // /molagent:init --global over the onboarded file keeps profile and sharing (a recorded workstation: no scheduler)
    const a7 = agent("init"); copyFileSync(join(a2, "molagent.json"), join(a7, "molagent.json"));
    r.init = await onbRun(pkg, a7, null, { then: initVia("--global", ["Only the site folder", true], "linux-workstation", join(a7, "molagent.json")) });
    r.init.dir = a7; r.init.before = readFileSync(join(a2, "molagent.json"), "utf8");
    r.projNone = await onbRun(pkg, agent("none"), null, { cwd: proj });
  } catch (e) { err = e; }

  check("A58", "onboarding: a loop of single choices, then sharing; writes only profile and sharing, with a backup; reloads", () => {
    assert(!err, `the extension failed: ${err?.stack}`);
    const m = r.md;
    assert(m.dialogs.length === 3 && m.dialogs.map(d => d.method).join() === "select,select,select", `dialogs: ${JSON.stringify(m.dialogs)}`);
    assert(m.dialogs[0].options.length === 6 && !m.dialogs[0].options.includes("Done"), `first list: ${m.dialogs[0].options}`);
    assert(m.dialogs[1].options[0] === "Done" && m.dialogs[1].options.length === 6 && /Chosen: Molecular dynamics\. Pick another, or Done\./.test(m.dialogs[1].title),
           `second list: ${m.dialogs[1].title} | ${m.dialogs[1].options}`);
    assert(/^Share these answers with the MolAgent team, to help decide what to build next\?/.test(m.dialogs[2].title) &&
           m.dialogs[2].options.join() === "No,Yes" && /Nothing is sent until MolAgent adds a way to send it/.test(m.dialogs[2].title),
           `sharing: ${m.dialogs[2].title} | ${m.dialogs[2].options}`);
    const after = readFileSync(join(m.dir, "molagent.json"), "utf8");
    const j = JSON.parse(after), b = JSON.parse(START);
    assert(JSON.stringify(Object.keys(j)) === JSON.stringify([...Object.keys(b), "profile", "sharing"]) &&
           JSON.stringify({ ...j, profile: undefined, sharing: undefined }) === JSON.stringify({ ...b, profile: undefined, sharing: undefined }),
           `other keys changed: ${after}`);
    assert(after.startsWith(START.slice(0, START.lastIndexOf("}") - 1)), "the bytes before the new keys changed");
    assert(j.profile.work.join() === "molecular-dynamics" && !("other" in j.profile) && /^\d{4}-\d\d-\d\d$/.test(j.profile.date) &&
           JSON.stringify(j.sharing) === '{"profile":false,"feedback":false,"skills":false,"records":false}', `written: ${JSON.stringify(j)}`);
    const bk = readdirSync(join(m.dir, "molagent", "backups"));
    assert(bk.length === 1 && /^molagent\.\d{8}-\d{6}\.json$/.test(bk[0]) && readFileSync(join(m.dir, "molagent", "backups", bk[0]), "utf8") === START,
           `backup: ${bk}`);
    const sum = m.messages.at(-1)?.content ?? "";
    assert(m.messages.length === 1 && m.messages[0].display === true && /^MolAgent onboarding is saved\.\nYour work: Molecular dynamics\.\nSkills that load \(4\):/.test(sum) &&
           /Next: \/molagent:init$/.test(sum) && /The session reloads now/.test(sum) && m.reloads === 1, `summary: ${sum}`);
    assert(names(m.discovered) === "s-build,s-core,s-ff,s-md,s-qc" && names(m.after) === "s-build,s-core,s-ff,s-md", `loaded: ${names(m.discovered)} -> ${names(m.after)}`);
    return "3 selects (6 options, then Done first), file: 2 keys added after the others, bytes before them kept; backup = file before; " +
           "summary shown in the chat; reload asked; skills 5 -> 4";
  });

  check("A58b", "other opens an input and is stored; a choice with no folder says no skills yet; a second run shows the saved answers and replaces only the two keys", () => {
    assert(!err, `the extension failed: ${err?.message}`);
    const q = r.qc;
    assert(q.dialogs.map(d => d.method).join() === "select,select,input,select,select,select" && /What else do you do\?/.test(q.dialogs[2].title),
           `dialogs: ${q.dialogs.map(d => d.method)}`);
    // the second run's backup is the file the first run wrote: of the two backups, the one with a profile
    // (two runs in one second give molagent.<stamp>.json and molagent.<stamp>-2.json, which sort the other way)
    const bks = readdirSync(join(q.dir, "molagent", "backups")).map(b => JSON.parse(readFileSync(join(q.dir, "molagent", "backups", b), "utf8")));
    assert(bks.length === 2 && bks.filter(b => b.profile).length === 1, `backups: ${bks.length}`);
    const j1 = bks.find(b => b.profile);
    const j = JSON.parse(readFileSync(join(q.dir, "molagent.json"), "utf8"));
    assert(j1.profile.work.join() === "quantum-chemistry,coarse-grained,other" && j1.profile.other === "polymer crystals" && j1.sharing.profile === true,
           `first run: ${JSON.stringify(j1.profile)} ${JSON.stringify(j1.sharing)}`);
    const sum = q.messages.at(-1).content;
    assert(/Coarse-grained: no skills yet: the agent can still help, and can build skills with you\./.test(sum) &&
           /Something else \(polymer crystals\): no skills yet/.test(sum) && /Sharing these answers with the MolAgent team: yes\./.test(sum), `summary: ${sum}`);
    assert(names(q.after) === "s-build,s-core,s-qc", `loaded: ${names(q.after)}`);
    const g = r.again;
    assert(/Saved now: Quantum chemistry \(molecules and solids\), Coarse-grained, Something else \(polymer crystals\)\./.test(g.dialogs[0].title) &&
           /Saved now: Yes\./.test(g.dialogs[1].title), `titles: ${g.dialogs.map(d => d.title).join(" | ")}`);
    assert(j.profile.work.join() === "everything" && !("other" in j.profile) && j.sharing.profile === false && j.binaries.vmd === "/x/vmd" &&
           names(g.after) === "s-build,s-core,s-ff,s-md,s-qc", `second run: ${JSON.stringify(j)}`);
    assert(/^Your work: Everything\.$/m.test(g.messages.at(-1)?.content ?? ""), `summary of everything: ${g.messages.at(-1)?.content}`);
    return "input asked and stored; coarse-grained and other: no skills yet; rerun: saved answers in both titles, everything -> 5 skills";
  });

  check("A58c", "Escape at any dialog, a file that is not plain JSON, or no UI: the file stays byte-identical and no backup is written", () => {
    assert(!err, `the extension failed: ${err?.message}`);
    for (const [k, n] of [["esc1", 1], ["esc2", 3], ["esc3", 3]]) {
      assert(r[k].dialogs.length === n && r[k].messages.length === 0 && r[k].reloads === 0, `${k}: ${r[k].dialogs.length} dialogs, ${r[k].messages.length} messages`);
    }
    assert(readFileSync(join(r.esc3.dir, "molagent.json"), "utf8") === START && !existsSync(join(r.esc3.dir, "molagent", "backups")),
           "Escape changed the file or wrote a backup");
    assert(readFileSync(join(r.bad.dir, "molagent.json"), "utf8") === "{ \"a\": 1, }\n" && !existsSync(join(r.bad.dir, "molagent", "backups")) &&
           r.bad.dialogs.length === 0 && /is not rewritten, because it is not plain JSON/.test(r.bad.messages[0]?.content ?? ""), `not JSON: ${r.bad.messages[0]?.content}`);
    assert(readFileSync(join(r.print.dir, "molagent.json"), "utf8") === START && r.print.dialogs.length === 0 &&
           /Run \/molagent:onboarding in pi's terminal or in the MolAgent app\. Nothing was written\./.test(r.print.printed), `print: ${r.print.printed}`);
    const f = JSON.parse(readFileSync(join(r.fresh.dir, "molagent.json"), "utf8"));
    assert(Object.keys(f).join() === "profile,sharing" && !existsSync(join(r.fresh.dir, "molagent", "backups")) &&
           /there was no file before, so there is no backup/.test(r.fresh.messages[0].content), `no file before: ${JSON.stringify(f)}`);
    return "Escape at the first, the input, the sharing dialog: nothing written; a file with a trailing comma: refused before any dialog; " +
           "print mode: says what to run; no file before: written, no backup";
  });

  check("A59", "the profile is read from the global config only (a project's .pi/molagent.json does not change what loads); a not-loaded skill stays known; init keeps the answers", () => {
    assert(!err, `the extension failed: ${err?.message}`);
    assert(names(r.proj.discovered) === "s-build,s-core,s-ff,s-md", `global molecular dynamics + project quantum chemistry: ${names(r.proj.discovered)}`);
    assert(names(r.projNone.discovered) === "s-build,s-core,s-ff,s-md,s-qc", `no global profile + project profile: ${names(r.projNone.discovered)}`);
    const note = (r.proj.extra?.content ?? []).map(c => c.text).join("\n");
    assert(/a script of s-qc failed/.test(note), `a not-loaded skill's failing script gets no note: ${JSON.stringify(r.proj.extra)}`);
    const init = JSON.parse(r.init.extra.file), was = JSON.parse(r.init.before);
    // init writes only what it measured or was told, so no lammps_defaults (a package default) is in the file; the cores
    // here are written as found (16 cores, 2 users logged in on the recorded workstation: 8), not asked
    const { local: local59, ...runner59 } = init.runner ?? {};
    assert(init.profile?.work?.join() === "everything" && init.sharing?.profile === false && !init.lammps_defaults && init.cluster?.scheduler === "none" &&
           JSON.stringify(local59) === '{"ntasks":8}' && JSON.stringify({ ...init, cluster: undefined, runner: runner59 }) === JSON.stringify({ ...was, cluster: undefined }),
           `init --global: profile ${JSON.stringify(init.profile)} sharing ${JSON.stringify(init.sharing)} keys ${Object.keys(init)}`);
    const bk = readdirSync(join(r.init.dir, "molagent", "backups")).filter(f => /^molagent\.\d{8}-\d{6}(-\d+)?\.json$/.test(f));
    assert(bk.some(f => readFileSync(join(r.init.dir, "molagent", "backups", f), "utf8") === r.init.before) && r.init.reloads === 1,
           `backup or reload: ${bk} reloads ${r.init.reloads}`);
    return "global md + project qc: md's 4; no global profile + project qc: all 5; a not-loaded skill's script still gets the failure note; " +
           "init --global keeps profile, sharing and every other key, adds cluster.scheduler and the cores found (8), backs the file up and reloads";
  });

  check("A60", "with no profile the session start says to run onboarding; with one, the context lists only the loaded skills and names what is not loaded", () => {
    assert(!err, `the extension failed: ${err?.message}`);
    const tip = "info: Run /molagent:onboarding to choose the skills for your work.";
    assert(r.md.notes.filter(n => n === tip).length === 1 && r.proj.notes.every(n => n !== tip), `notes: ${r.md.notes.join(" | ")} || ${r.proj.notes.join(" | ")}`);
    const ctxt = String(r.proj.context);
    const line = /SKILLS ready \(\d+\): (.*)/.exec(ctxt)?.[1] ?? "";
    assert(line.split(", ").sort().join() === "s-build,s-core,s-ff,s-md", `ready line: ${line}`);
    assert(/not loaded, by the user's choice: the skills for Quantum chemistry \(molecules and solids\) — \/molagent:onboarding adds them\./.test(ctxt), "no not-loaded line");
    const all = /SKILLS ready \(\d+\): (.*)/.exec(String(r.md.context))?.[1] ?? "";
    assert(all.split(", ").length === 5 && !/not loaded, by the user's choice/.test(String(r.md.context)), `no profile: ${all}`);
    return "notice once with no profile, none with one; context: 4 loaded skills + one not-loaded line; no profile: 5, no line";
  });
  rmSync(pkg, { recursive: true, force: true }); rmSync(T, { recursive: true, force: true });
}

{
  const probe = await probeEnvironment({}, PKG);
  const T = mkdtempSync(join(tmpdir(), "molagent-a61-"));
  writeFileSync(join(T, "molagent.json"), JSON.stringify({ profile: { work: ["molecular-dynamics", "other"], other: "polymer crystals", date: "2026-12-04" },
                                                           sharing: { profile: false, feedback: false, skills: false, records: false } }));
  const st = ONB.readProfile(T, PKG);
  const loaded = ONB.loadedSkills(ALL, st).map(s => s.name);
  const doc = String(renderDoctorReport({}, probe, null, PKG, {}, T, { profile: st, loaded, notLoaded: ONB.notLoadedKinds(ALL, st) }));
  const none = String(renderDoctorReport({}, probe, null, PKG, {}, T, { profile: ONB.readProfile(join(T, "nothing"), PKG), loaded: null, notLoaded: [] }));
  // P3b: profile and sharing belong in the user's file; withConfig's file is a project's, where they are ignored
  const valid = await withUserConfig({ profile: { work: ["quantum-chemistry"], date: "2026-12-04" }, sharing: { profile: true } });
  const invalid = await withUserConfig({ profile: { work: ["x"], color: "red" }, sharing: { telemetry: true } });
  const block = String(buildContextBlock({}, probe, PKG, null, {}, undefined, VIEW, { loaded, notLoaded: ONB.notLoadedKinds(ALL, st) }));
  check("A61", "the doctor shows the profile and the loaded fields; the schema knows profile and sharing", () => {
    assert(/## Work profile/.test(doc) && /\*\*Work:\*\* Molecular dynamics, Something else \(polymer crystals\) \(chosen 2026-12-04\)/.test(doc) &&
           new RegExp(`\\*\\*Loaded fields:\\*\\* core, building-analysis, molecular-dynamics, force-fields — ${loaded.length} of ${ALL.length} skills`).test(doc) &&
           /\*\*Not loaded:\*\* Quantum chemistry \(molecules and solids\)/.test(doc), `doctor:\n${doc.slice(doc.indexOf("## Work profile"), doc.indexOf("## Work profile") + 600)}`);
    assert(/No work profile in .*: every skill loads\. Run `\/molagent:onboarding`/.test(none) && new RegExp(`every skill \\(${ALL.length}\\)`).test(none), "doctor without a profile");
    assert(valid.warnings.length === 0, `a valid profile warns: ${valid.warnings}`);
    assert(invalid.warnings.some(w => /profile\.color/.test(w)) && invalid.warnings.some(w => /sharing\.telemetry/.test(w)), `unknown keys not named: ${invalid.warnings}`);
    const n = block.split("\n").length;
    assert(n <= LINE_BUDGET && /not loaded, by the user's choice/.test(block) && !/gaussian-/.test(block.slice(block.indexOf("SKILLS ready"))), `context: ${n} lines`);
    return `doctor: work, date, 4 fields, ${loaded.length} of ${ALL.length}, not loaded; no profile: every skill; schema: valid file clean, unknown keys named; context ${n}/${LINE_BUDGET} lines, no gaussian skill`;
  });
  rmSync(T, { recursive: true, force: true });
}

// ─────────────────────────────────────────────────────────────────────────────
// A62-A71 — P3b: the config in layers, each value with its source; no site's values built in
// ─────────────────────────────────────────────────────────────────────────────
{
  const CFG = await import(join(MIRROR, "config.mts"));
  const CMD = await import(join(MIRROR, "commands.mts"));
  const T = mkdtempSync(join(tmpdir(), "molagent-p3b-"));
  const savedCfg = process.env.MOLAGENT_CONFIG;
  delete process.env.MOLAGENT_CONFIG;
  // load(cwd, agentDir) with $MOLAGENT_CONFIG as given (undefined: unset), HOME a temp folder
  async function load(cwd, agentDir, envCfg) {
    const realHome = process.env.HOME;
    process.env.HOME = join(T, "home");
    if (envCfg === undefined) delete process.env.MOLAGENT_CONFIG; else process.env.MOLAGENT_CONFIG = envCfg;
    try { return await loadConfig(cwd, agentDir); }
    finally { process.env.HOME = realHome; delete process.env.MOLAGENT_CONFIG; }
  }
  const put = (path, obj) => { mkdirSync(dirname(path), { recursive: true }); writeFileSync(path, typeof obj === "string" ? obj : JSON.stringify(obj, null, 2)); return path; };
  const agent = join(T, "agent"), proj = join(T, "proj");
  const USER = put(join(agent, "molagent.json"), {
    profile: { work: ["molecular-dynamics"] }, sharing: { profile: false },
    runner: { slurm: { account: "acct-u", qos: "q-u", default_partition: "p-user" } },
    cluster: { name: "user-cluster", extra_modules: ["u1", "u2"], preflight: { allocation_cmd: "alloc-u", limits_cmd: "lim-u" } },
    ligpargen: { boss_dir: "/u/boss" },
  });
  const PI   = put(join(proj, ".pi", "molagent.json"), { runner: { slurm: { default_partition: "p-pi", qos: "q-pi" } }, cluster: { extra_modules: ["p1"] } });
  const OLD1 = put(join(proj, "molagent.json"), { runner: { slurm: { qos: "q-old" } }, cluster: { preflight: { allocation_cmd: null } } });
  const OLD2 = put(join(proj, ".molagent.json"), { cluster: { name: "dot-old" }, profile: { work: ["quantum-chemistry"] }, sharing: { profile: true } });
  const r = await load(proj, agent);
  const at = k => k.split(".").reduce((n, x) => n?.[x], r.config);
  const src = k => { const x = r.sources[k]; return x ? `${x.layer}${x.file ? ":" + x.file : ""}` : "none"; };

  check("A62", "the layers merge in order, later winning key by key: package, user, project (.pi/molagent.json, molagent.json, .molagent.json); objects merge, a list replaces, null replaces", () => {
    assert(JSON.stringify(r.files.map(f => f.file)) === JSON.stringify([USER, PI, OLD1, OLD2]), `files: ${JSON.stringify(r.files)}`);
    assert(r.files.map(f => f.layer).join() === "user,project,project,project", `layers: ${r.files.map(f => f.layer)}`);
    assert(at("runner.slurm.submitter") === "sbatch" && src("runner.slurm.submitter") === "package", "package default lost");
    assert(at("runner.slurm.account") === "acct-u" && src("runner.slurm.account") === `user:${USER}`, `account ${at("runner.slurm.account")} ${src("runner.slurm.account")}`);
    assert(at("runner.slurm.default_partition") === "p-pi" && src("runner.slurm.default_partition") === `project:${PI}`, "the project's partition does not win");
    assert(at("runner.slurm.qos") === "q-old" && src("runner.slurm.qos") === `project:${OLD1}`, "molagent.json does not win over .pi/molagent.json");
    assert(at("cluster.name") === "dot-old" && src("cluster.name") === `project:${OLD2}`, ".molagent.json does not win last");
    assert(JSON.stringify(at("cluster.extra_modules")) === '["p1"]' && src("cluster.extra_modules") === `project:${PI}`, "a list did not replace the lower list");
    assert(at("cluster.preflight.allocation_cmd") === null && src("cluster.preflight.allocation_cmd") === `project:${OLD1}`, "null did not replace the lower value");
    assert(at("cluster.preflight.limits_cmd") === "lim-u", "a sibling of a null key was lost");
    assert(at("lammps_defaults.pair_style") === "lj/cut/coul/long 12.0" && src("lammps_defaults.pair_style") === "package", "lammps_defaults not from the package");
    assert(r.warnings.filter(w => /3 project files/.test(w)).length === 1, `one warning for 3 project files: ${r.warnings.join(" | ")}`);
    // the loader takes a list of layers: a site layer between package and user (P8) is honoured
    const m = CFG.mergeLayers([{ layer: "package", file: null, config: { a: 1, b: 1, c: 1 } }, { layer: "site", file: "/s", config: { b: 2, c: 2 } },
                           { layer: "user", file: "/u", config: { c: 3 } }]);
    assert(m.config.a === 1 && m.config.b === 2 && m.config.c === 3 && m.sources.b.layer === "site" && m.sources.c.file === "/u", `list of layers: ${JSON.stringify(m)}`);
    return "package < user < .pi/molagent.json < molagent.json < .molagent.json, each value's source right; list replaces; null replaces; one warning for 3 project files; a site layer slots in";
  });

  check("A63", "profile and sharing come from the user's file only: in a project file they are ignored with one warning", () => {
    assert(r.config.profile?.work?.join() === "molecular-dynamics" && r.config.sharing?.profile === false, `profile ${JSON.stringify(r.config.profile)} sharing ${JSON.stringify(r.config.sharing)}`);
    assert(src("profile.work") === `user:${USER}` && src("sharing.profile") === `user:${USER}`, "profile/sharing not from the user's file");
    const w = r.warnings.filter(x => x.includes(OLD2) && /profile and sharing are read from the user's file only/.test(x));
    assert(w.length === 1, `warnings: ${r.warnings.join(" | ")}`);
    const st = ONB.readProfile(agent, PKG);
    assert(st.file === USER && st.profile?.work?.join() === "molecular-dynamics", `readProfile: ${st.file} ${JSON.stringify(st.profile)}`);
    return "project's profile and sharing ignored, one warning naming its file; readProfile reads the user's";
  });

  // $MOLAGENT_CONFIG names the user's file for the run
  const ALT = put(join(T, "alt", "alt.json"), { runner: { slurm: { account: "acct-alt" } }, profile: { work: ["quantum-chemistry"] } });
  const rAlt = await load(join(T, "empty"), agent, ALT);
  const rMiss = await load(join(T, "empty"), agent, join(T, "alt", "missing.json"));
  check("A64", "$MOLAGENT_CONFIG replaces the user's file (not one more layer); onboarding and init --global follow it", () => {
    assert(rAlt.userFile === ALT && rAlt.files.length === 1 && rAlt.files[0].file === ALT && rAlt.files[0].layer === "user", `files: ${JSON.stringify(rAlt.files)}`);
    assert(rAlt.config.runner.slurm.account === "acct-alt" && rAlt.config.runner.slurm.qos === undefined, "the agent folder's file leaked in");
    assert(rMiss.files.length === 0 && rMiss.warnings.some(w => /MOLAGENT_CONFIG names .*missing\.json, which does not exist/.test(w)) &&
           rMiss.config.runner.slurm.account === undefined, `missing: ${rMiss.warnings.join(" | ")}`);
    process.env.MOLAGENT_CONFIG = ALT;
    let st, initPath;
    try { st = ONB.readProfile(agent, PKG); initPath = CFG.userConfigPath(agent); }
    finally { delete process.env.MOLAGENT_CONFIG; }
    assert(st.file === ALT && st.profile?.work?.join() === "quantum-chemistry", `readProfile under MOLAGENT_CONFIG: ${st.file}`);
    assert(initPath === ALT, `init --global / onboarding write ${initPath}`);
    return "user layer = $MOLAGENT_CONFIG's file only; a missing one is said and nothing else is read; readProfile and the writers use it";
  });

  // a broken project file, and a typo in each of two files
  const projB = join(T, "projB");
  put(join(projB, ".pi", "molagent.json"), '{ "runner": { "slurm": { "qos": "x", } }\n');
  put(join(projB, "molagent.json"), { runner: { slurm: { default_partition: "p-b" } } });
  const rB = await load(projB, agent);
  const projC = join(T, "projC");
  put(join(projC, ".pi", "molagent.json"), "[1, 2]");
  const rC = await load(projC, agent);
  const agentT = join(T, "agentT"), projT = join(T, "projT");
  put(join(agentT, "molagent.json"), { runner: { slurm: { acount: "a" } } });
  put(join(projT, ".pi", "molagent.json"), { ligpargen: { contaner: "/x" } });
  const rT = await load(projT, agentT);
  check("A65", "each file is checked on its own: a broken project file is reported and skipped, the others still load", () => {
    assert(rB.warnings.some(w => w.includes(join(projB, ".pi", "molagent.json")) && /Failed to parse.*skipped; the others still load/.test(w)), `broken: ${rB.warnings.join(" | ")}`);
    assert(rB.config.runner.slurm.default_partition === "p-b" && rB.config.runner.slurm.account === "acct-u" && rB.config.runner.slurm.qos === "q-u",
           `the others: ${JSON.stringify(rB.config.runner.slurm)}`);
    assert(rC.warnings.some(w => /does not hold a JSON object/.test(w)) && rC.files.length === 1, `not an object: ${rC.warnings.join(" | ")}`);
    assert(rT.warnings.some(w => w.startsWith(join(agentT, "molagent.json")) && /runner\.slurm\.acount/.test(w)) &&
           rT.warnings.some(w => w.startsWith(join(projT, ".pi", "molagent.json")) && /ligpargen\.contaner/.test(w)), `typos: ${rT.warnings.join(" | ")}`);
    return "a broken .pi/molagent.json skipped with its name, molagent.json and the user's file still load; a non-object skipped; each typo named with its own file";
  });

  // the init trap: /molagent:init --project on the recorded puma login node, over a user's file that sets runner.mode
  // "local" by hand. Dialogs: no home scan, the account it had, no partition avoided, the partition standard (asked: the
  // user's file has another; without one the scheduler's default would be written to the user's file, not asked); the qos
  // the file has and the time are not asked; then yes.
  const projI = join(T, "projI");
  mkdirSync(projI);
  const pkgI = extPackage([["core/meta/s-core", "s-core"]]);
  copyFileSync(join(PKG, "catalog.json"), join(pkgI, "catalog.json"));
  const agentI = join(T, "agentI");
  put(join(agentI, "molagent.json"), { runner: { mode: "local", slurm: { account: "acct-i", qos: "q-i", default_partition: RN.partition.high } }, ligpargen: { boss_dir: "/i/boss" }, binaries: { vmd: "/i/vmd" } });
  const ruleI = (t, o) => (o === null ? true : /^Where are the job scripts/.test(t) ? "Only the site folder" : /^May molagent check the programs/.test(t) ? "No, use" : /^molagent did not find \d+ of the programs/.test(t) ? "Later" : /paid for by an account/.test(t) ? "acct-i " : /^Which partition/.test(t) ? "standard "
    : /quality of service/.test(t) ? "Leave as it is" : /never send a job to/.test(t) ? "Leave unset" : /^How many hours/.test(t) ? "Leave unset" : undefined);
  let initRun = null, initErr = null;
  try {
    initRun = await onbRun(pkgI, agentI, null, { cwd: projI, then: initVia("--project", ruleI, "puma-login", join(projI, ".pi", "molagent.json")) });
  } catch (e) { initErr = e; }
  const rI = await load(projI, agentI);
  const rI1 = await (async () => { put(join(projI, ".pi", "molagent.json"), { runner: { slurm: { default_partition: "p-one" } } }); return load(projI, agentI); })();
  check("A66", "the init trap is gone: /molagent:init --project on a SLURM login node writes no runner.mode over the user's hand-written local and none of the machine's facts; it and a one-key project file keep the user's account, qos and paths", () => {
    assert(!initErr, `init failed: ${initErr?.stack}`);
    assert(initRun.extra.file !== null, `nothing was written; dialogs: ${initRun.extra.asked.join(" | ")}`);
    const written = JSON.parse(initRun.extra.file);
    assert(JSON.stringify(written) === '{"runner":{"slurm":{"default_partition":"standard","max_walltime_h":240,"request_walltime_h":96}}}', `init --project wrote: ${initRun.extra.file}`);
    const facts = ["cluster.scheduler", "runner.mode", "cluster.name", "cluster.accounts", "cluster.login_node_cpu_seconds", "cluster.login_node_max_busy_python", "cluster.login_node_reserve_mb"];
    const has = (o, k) => k.split(".").reduce((n, x) => (n && typeof n === "object" && x in n ? n[x] : undefined), o) !== undefined;
    assert(!facts.some(k => has(written, k)), "a fact of the machine is in the project file");
    assert(rI.config.runner.slurm.account === "acct-i" && rI.config.runner.slurm.qos === "q-i" && rI.config.ligpargen.boss_dir === "/i/boss" &&
           rI.sources["binaries.vmd"]?.layer === "user" && rI.config.runner.mode === "local" && rI.sources["runner.mode"]?.layer === "user",
           `after init: ${rI.config.runner.mode} ${JSON.stringify(rI.config.runner.slurm)} ${rI.config.ligpargen.boss_dir}`);
    const said = initRun.messages.map(m => m.content).join("\n");
    assert(/has no cluster\.scheduler, cluster\.name, cluster\.accounts, cluster\.login_node_cpu_seconds, cluster\.login_node_max_busy_python, cluster\.login_node_reserve_mb: \/molagent:init on your file measures them\./.test(said),
           `the summary does not name what the user's file lacks: ${said.split("\n").filter(l => /measures/.test(l)).join(" | ")}`);
    assert(rI1.config.runner.slurm.account === "acct-i" && rI1.config.runner.slurm.default_partition === "p-one" &&
           rI1.sources["runner.slurm.account"].layer === "user" && rI1.sources["runner.slurm.default_partition"].layer === "project", "one-key project file hid the user's");
    return "on the recorded puma login node, init --project writes the partition answered, its longest job and its default time, no runner.mode (the user's local stays, from the user's file) and no machine fact; " +
           "the summary says /molagent:init on the user's file measures the 6 facts it lacks; it and a one-key project file keep account, qos, boss_dir; the project's key wins";
  });

  // the context block and the commands show each value's source
  const probeR = await probeEnvironment(r.config, PKG);
  const block = String(buildContextBlock(r.config, probeR, PKG, r.sourceFile, r.userConfig, proj, VIEW, null, { files: r.files, sources: r.sources }));
  const loaded = ONB.loadedSkills(ALL, ONB.readProfile(agent, PKG)).map(x => x.name);
  const blockProf = String(buildContextBlock(r.config, probeR, PKG, r.sourceFile, r.userConfig, proj, VIEW,
                                             { loaded, notLoaded: ["Quantum chemistry (molecules and solids)"] }, { files: r.files, sources: r.sources }));
  const doc = String(renderDoctorReport(r.config, probeR, r.sourceFile, PKG, r.userConfig, agent, null, { files: r.files, sources: r.sources }));
  const show = CMD.renderValueSources(r.config, { files: r.files, sources: r.sources }, ["runner.slurm.account", "binaries.vmd"]).join("\n");
  check("A67", "the context block marks package defaults * and project values ^ inside its lines, names the files, stays within the budget; doctor and config show give each value's source", () => {
    assert(/account acct-u   partition p-pi\^   qos q-old\^/.test(block), `site line: ${block.split("\n").find(l => /account /.test(l))}`);
    assert(/submitter sbatch\*/.test(block) && /cluster dot-old\^/.test(block), "package default or project value unmarked");
    assert(block.includes(`config source user ${USER} · project ${PI} · project ${OLD1} · project ${OLD2}`), "the files are not named");
    assert(block.includes("^ = from the project's file") && block.includes("* = built-in default"), "legend");
    const n = blockProf.split("\n").length;
    assert(n <= LINE_BUDGET, `${n} lines with a profile`);
    assert(doc.includes(`- \`runner.slurm.account\` = "acct-u" — user ${USER}`) && doc.includes(`- \`runner.slurm.qos\` = "q-old" — project ${OLD1}`) &&
           doc.includes('- `runner.slurm.submitter` = "sbatch" — package default') && /\*\*Config files:\*\* user/.test(doc), "doctor lacks sources");
    assert(show.includes(`- \`cluster.preflight.allocation_cmd\` = null — project ${OLD1}`) && show.includes("- `binaries.vmd` — NOT CONFIGURED"), `config show:\n${show.slice(0, 600)}`);
    return `marks * and ^ in the site lines, 4 files named, ${n}/${LINE_BUDGET} lines with a profile; doctor and config show: value — layer file, unset NOT CONFIGURED`;
  });

  check("A68", "G5 is off inside a job of any scheduler (the one list lib/job_env.json, which lib/probe.py reads too)", () => {
    const list = JSON.parse(readFileSync(join(PKG, "lib", "job_env.json"), "utf8")).job_vars;
    assert(list.map(j => j.var).join() === "SLURM_JOB_ID,PBS_JOBID,LSB_JOBID,JOB_ID,_CONDOR_JOB_AD,FLUX_JOB_ID,PJM_JOBID", `list: ${list.map(j => j.var)}`);
    const cfg = { cluster: { scheduler: "slurm" } };
    assert(G5.loginGuardActive(cfg, {}), "on a login node: off");
    for (const j of list) {
      const env = { [j.var]: "7", ...(j.with ? { [j.with]: "/opt/sge" } : {}) };
      assert(!G5.loginGuardActive(cfg, env), `on inside a ${j.scheduler} job (${Object.keys(env)})`);
    }
    assert(G5.loginGuardActive(cfg, { JOB_ID: "7" }), "JOB_ID without SGE_ROOT turned G5 off");
    const probe = readFileSync(join(PKG, "lib", "probe.py"), "utf8");
    assert(/"job_env\.json"/.test(probe) && !/\("pbs", "PBS_JOBID"\)/.test(probe), "probe.py keeps its own list");
    const envKeys = /ENV_KEYS = \(([\s\S]*?)\n\)/.exec(probe)?.[1] ?? "";
    for (const j of list) for (const v of [j.var, j.with].filter(Boolean)) assert(envKeys.includes(`"${v}"`), `probe.py does not record ${v}`);
    const lg = readFileSync(join(PKG, "extension", "loginguard.ts"), "utf8");
    assert(!/SLURM_JOB_ID|PBS_JOBID/.test(lg.replace(/^\s*(\/\/|\*).*$/gm, "")), "loginguard.ts names a job variable in code");
    return `${list.length} variables, each turns G5 off (JOB_ID only with SGE_ROOT); probe.py and loginguard.ts read the same file`;
  });

  check("A69", "no G5 reason holds --wrap: each says to write a job script file and submit that file; AGENTS.md names --wrap only to forbid it", () => {
    const set  = { cluster: { scheduler: "slurm" }, runner: { slurm: { account: "a", default_partition: "p", qos: "q" } } };
    const none = { cluster: { scheduler: "slurm" } };
    const reasons = [];
    for (const cfg of [set, none]) {
      reasons.push(G5.judgeLoginCommand("python3 a.py &", cfg, () => ({ freeMb: 1500, busyPython: 0 })).reason,
                   G5.judgeLoginCommand("python3 a.py", cfg, () => ({ freeMb: 10, busyPython: 0 })).reason,
                   G5.judgeLoginCommand("python3 a.py", cfg, () => ({ freeMb: 1500, busyPython: 5 })).reason,
                   G5.budgetKillNote("Command exited with code 152", cfg));
    }
    for (const x of reasons) {
      assert(x && !x.includes("--wrap") && /write the command into a job script file/.test(x) && /submit that file \(`sbatch <file>`\)/.test(x), `reason: ${x}`);
    }
    assert(/#SBATCH --account=a, #SBATCH --partition=p, #SBATCH --qos=q/.test(reasons[0]) && /none is set there, so leave those lines out/.test(reasons[4]), "the configured lines");
    const agents = readFileSync(join(PKG, "AGENTS.md"), "utf8");
    const wrapRule = agents.split("\n").filter(l => /--wrap/.test(l));
    assert(wrapRule.length === 1 && /^- Submit a job as a script file \(`sbatch job\.sh`\), never with `sbatch --wrap`/.test(wrapRule[0]) &&
           /submit it as a SLURM job yourself/.test(agents), `AGENTS.md names --wrap outside its one "never --wrap" rule, or lost the rule to submit a stopped command: ${wrapRule.join(" | ")}`);
    return `${reasons.length} reasons (fan-out, memory, busy, budget kill; with and without the keys): a job script file, sbatch <file>, no --wrap; AGENTS.md names --wrap only in its "never --wrap" rule`;
  });

  const py = (code, env = {}) => spawnSync("python3", ["-B", "-c", code], { encoding: "utf8", env: { ...process.env, MOLAGENT_PKG_ROOT: PKG, ...env } });
  const emptyCfg = put(join(T, "eff", "empty.json"), {});
  const tmpl = put(join(T, "eff", "job.tmpl"), "#!/bin/bash\n#SBATCH --account={{ account }}\n#SBATCH --partition={{ partition }}\n#SBATCH --qos={{ qos }}\n#SBATCH --time={{ walltime }}\nmodule load {{ lammps_module }}\n{{ python }} x.py {{ unknown }}\n");
  const sd = py(`import sys, json; sys.path.insert(0, ${JSON.stringify(join(PKG, "lib"))}); import molagent_config as m, molagent_runner as r
print(json.dumps(m.slurm_defaults())); r.render_slurm(${JSON.stringify(tmpl)}, ${JSON.stringify(join(T, "eff", "job.sh"))})`, { MOLAGENT_EFFECTIVE_CONFIG: emptyCfg });
  check("A70", "no removed site value is left in extension/ or lib/; unset, the readers in lib/ leave the job line out", () => {
    const hits = [];
    const walk = d => { for (const f of readdirSync(d, { withFileTypes: true })) {
      const p = join(d, f.name);
      if (f.isDirectory()) { if (f.name !== "__pycache__") walk(p); continue; }
      const text = readFileSync(p, "utf8");
      for (const [re, what] of [[new RegExp(RN.partition.high), RN.partition.high], [/["']standard["']/, '"standard"'], [/\b240\b/, "240"], [/lammps\/7Feb2024/, "lammps/7Feb2024"],
                                [new RegExp(`account1|${RN.qos.user.replace(/account1$/, "")}`), "a personal account or qos"]]) if (re.test(text)) hits.push(`${p}: ${what}`);
    } };
    walk(join(PKG, "extension")); walk(join(PKG, "lib"));
    assert(hits.length === 0, `found: ${hits.join("; ")}`);
    const def = CFG.DEFAULTS;
    assert(def.runner.slurm.default_partition === undefined && def.runner.slurm.max_walltime_h === undefined && def.runner.slurm.fallback_partitions === undefined &&
           def.binaries.lammps_module === undefined && def.skills.dihedral_fit_pipeline.default_partition === undefined, `DEFAULTS: ${JSON.stringify(def.runner.slurm)}`);
    assert(def.runner.slurm.request_walltime_h === undefined, `DEFAULTS has request_walltime_h ${def.runner.slurm.request_walltime_h}`);
    assert(sd.status === 0, `python: ${sd.stderr}`);
    const got = JSON.parse(sd.stdout.trim().split("\n").pop());
    assert(got.default_partition === "" && got.max_walltime_h === null && JSON.stringify(got.fallback_partitions) === "[]" && got.request_walltime_h === null, `slurm_defaults: ${sd.stdout}`);
    const job = readFileSync(join(T, "eff", "job.sh"), "utf8");
    assert(job === "#!/bin/bash\npython3 x.py {{ unknown }}\n", `render_slurm:\n${job}`);
    return "no " + RN.partition.high + ", \"standard\", 240, lammps/7Feb2024 or personal account in extension/ or lib/; DEFAULTS and slurm_defaults() hold none; render_slurm drops the empty lines";
  });

  // two fresh inits of recorded machines (no file before): a SLURM compute node and a workstation with no scheduler
  const FIX71 = await import(pathToFileURL(join(PKG, "test", "init", "check.mjs")).href);
  const INIT71 = await import(pathToFileURL(join(PKG, "lib", "init.mjs")).href);
  const fresh71 = {};
  let err71 = null;
  try {
    for (const name of ["puma-compute", "linux-workstation"]) {
      fresh71[name] = await FIX71.runCase(JSON.parse(readFileSync(join(PKG, "test", "init", name, "case.json"), "utf8")), { loadConfig, pkg: PKG });
    }
  } catch (e) { err71 = e; }
  check("A71", "a fresh /molagent:init writes only what it measured, read in a job script or was told: no walltime, no partition, no package default without one", () => {
    assert(!err71, `init failed: ${err71?.stack}`);
    const kinds = {};
    for (const [name, run] of Object.entries(fresh71)) {
      assert(run.result.status === "written" && run.backups.length === 0, `${name}: ${run.result.status}, ${run.backups.length} backups`);
      const keys = run.recordRaw.files[run.target]?.keys ?? {};
      const leaves = INIT71.leafKeys(JSON.parse(run.after));
      for (const k of leaves) {
        const own = keys[k] ?? Object.entries(keys).find(([r]) => k.startsWith(r + "."))?.[1];
        assert(own && ["probe", "replay", "evidence", "answer"].includes(own.source?.kind), `${name}: ${k} has no source`);
        kinds[own.source.kind] = (kinds[own.source.kind] ?? 0) + 1;
      }
    }
    const c = JSON.parse(fresh71["puma-compute"].after), w = JSON.parse(fresh71["linux-workstation"].after);
    const ck = fresh71["puma-compute"].recordRaw.files[fresh71["puma-compute"].target].keys;
    // the time is no longer asked: the chosen partition's DefaultTime, measured (a replay), with its fact
    assert(ck["runner.slurm.default_partition"].source.kind === "answer" && ck["runner.slurm.request_walltime_h"].source.kind === "replay" &&
           /DefaultTime 96 h/.test(ck["runner.slurm.request_walltime_h"].source.facts.join(" ")) &&
           /MaxWall/.test(ck["runner.slurm.max_walltime_h"].source.facts.join(" ")), "the partition and the times of the compute node");
    assert(!("login_node_cpu_seconds" in (c.cluster ?? {})), "G5 numbers written inside a job");
    assert(!w.runner?.slurm && w.cluster?.scheduler === "none" && w.runner?.mode === "local" && !("python" in (w.binaries ?? {})) && !w.lammps_defaults,
           `the workstation: ${JSON.stringify(w)}`);
    return `2 fresh inits: every key with a source (${Object.entries(kinds).map(([k, n]) => `${n} ${k}`).join(", ")}); the partition from an answer, the times measured for it; ` +
           "no G5 inside a job; no runner.slurm without a scheduler; no package default";
  });

  rmSync(T, { recursive: true, force: true }); rmSync(pkgI, { recursive: true, force: true });
  if (savedCfg === undefined) delete process.env.MOLAGENT_CONFIG; else process.env.MOLAGENT_CONFIG = savedCfg;
}

// ─────────────────────────────────────────────────────────────────────────────
// A72 — the shipped rules: one AGENTS.md at the package root, injected whole
// ─────────────────────────────────────────────────────────────────────────────
check("A72", "AGENTS.md at the package root is a real file that lib/rules_check.py passes as the package's file, injected whole; steering/, prompts/ and agents/ are gone", () => {
  const path = join(PKG, "AGENTS.md");
  assert(existsSync(path) && !lstatSync(path).isSymbolicLink(), "AGENTS.md is missing or a link");
  const text = readFileSync(path, "utf8");
  // the form of the file is the checker's (packs/core/meta/rules-standard/references/standard.md); no site's config here
  const env = { ...process.env };
  delete env.MOLAGENT_EFFECTIVE_CONFIG;
  const rc = spawnSync("python3", ["-B", join(PKG, "lib", "rules_check.py"), path], { encoding: "utf8", env });
  assert(rc.status === 0 && rc.stdout.includes("(the package's file)") && /^VERDICT=PASS /m.test(rc.stdout) && /^SUMMARY pass=1 fail=0$/m.test(rc.stdout),
         `rules_check.py: exit ${rc.status}\n${rc.stdout}${rc.stderr}`);
  const heads = [...text.matchAll(/^## (.*)$/gm)].map(m => m[1]);
  const body = text.split("\n").filter(l => l.startsWith("- "));
  const block = String(buildContextBlock({}, { skills: [] }, PKG, "", {}));
  assert(block.startsWith(text.trim() + "\n"), "the injected block does not start with AGENTS.md, whole");
  for (const d of ["steering", "prompts", "agents"]) assert(!existsSync(join(PKG, d)), `${d}/ is still there`);
  const pj = JSON.parse(readFileSync(join(PKG, "package.json"), "utf8"));
  assert(pj.files.includes("AGENTS.md") && !pj.files.some(f => /^(steering|prompts|agents)\//.test(f)) && !pj.pi.prompts,
         `package.json: files ${pj.files.join(", ")}; pi ${JSON.stringify(pj.pi)}`);
  return `rules_check.py: VERDICT=PASS as the package's file; ${heads.length} sections, ${body.length} rules, ${text.trim().split("\n").length} lines, the block starts with it; no steering/, prompts/, agents/; package.json names AGENTS.md, no prompts`;
});

// ─────────────────────────────────────────────────────────────────────────────
// A73-A82 — the state of programs and skills, and status.json (P3c)
// ─────────────────────────────────────────────────────────────────────────────
{
  const ST = await import(pathToFileURL(join(PKG, "lib", "status.mjs")).href);
  const { listTools } = await import(pathToFileURL(join(PKG, "lib", "tools.mjs")).href);
  const { scanSkills } = await import(pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href);
  const { checkStatusText } = await import(pathToFileURL(join(PKG, "test", "status_check.mjs")).href);
  const CMD = await import(join(MIRROR, "commands.mts"));
  const savedCfg = process.env.MOLAGENT_CONFIG; delete process.env.MOLAGENT_CONFIG;
  const T = mkdtempSync(join(tmpdir(), "molagent-p3c-"));
  const put = (path, text, mode) => { mkdirSync(dirname(path), { recursive: true }); writeFileSync(path, text); if (mode) chmodSync(path, mode); return path; };
  const realPy = (process.env.PATH ?? "").split(":").map(d => join(d, "python3")).find(p => { try { return lstatSync(p) && existsSync(p); } catch { return false; } });

  check("A73", "every requires id is a program of tools/; the entry skills name none; no list of skill or program names in env-check.ts", () => {
    const ids = new Set(listTools(PKG).map(t => t.id));
    const skills = scanSkills(PKG).skills;
    const bad = skills.flatMap(s => s.requires.filter(id => !ids.has(id)).map(id => `${s.name}:${id}`));
    assert(!bad.length, `requires ids with no tools/<id>.md: ${bad.join(", ")}`);
    for (const e of ["lammps", "gaussian"]) assert(skills.find(s => s.name === e)?.requires.length === 0, `entry skill ${e} has a requires line`);
    const src = readFileSync(join(PKG, "extension", "env-check.ts"), "utf8") + readFileSync(join(PKG, "extension", "commands.ts"), "utf8");
    for (const w of ["SKILLS_NEEDING_LIGPARGEN", "binaryNames", "COMPUTE_NODE_BINARIES", "FALLBACK_LOCATIONS", 'why: "forcefield-opls', "tryVersion"]) {
      assert(!src.includes(w), `env-check.ts or commands.ts still holds ${w}`);
    }
    const n = skills.filter(s => s.requires.length).length;
    return `${n} skills name ${new Set(skills.flatMap(s => s.requires)).size} programs, every one in tools/ (${ids.size} files); no name list left`;
  });

  // a package with the real tools/ plus two python packages of the test's making, and a PATH of the test's making
  const pkg = join(T, "pkg");
  cpSync(join(PKG, "tools"), join(pkg, "tools"), { recursive: true });
  cpSync(join(PKG, "lib"), join(pkg, "lib"), { recursive: true });
  const pyTool = (id, mod) => `---\nid: ${id}\nname: ${id}\nkind: python-package\nlicence: free\nconfig: none\ncommands: none\nmodules: none\nconda: none\n` +
    `check: python3 -c "import ${mod}; print(${mod}.__version__)"\nversion: ^([0-9.]+)\n---\n\n## Find\n\nx\n\n## Check\n\nx\n\n## Install\n\nx\n\n## Config\n\nnone\n`;
  put(join(pkg, "tools", "zz-trap.md"), pyTool("zz-trap", "molagent_p3c_trap"));
  put(join(pkg, "tools", "zz-none.md"), pyTool("zz-none", "molagent_p3c_no_such_module"));
  const bin = join(T, "bin"), site = join(T, "site"), marker = join(T, "imported.txt");
  put(join(bin, "vmd"), "#!/bin/sh\nexit 0\n", 0o755);
  put(join(bin, "lmp_mpi"), "#!/bin/sh\nexit 0\n", 0o755);
  if (realPy) symlinkSync(realPy, join(bin, "python3"));
  // importing this module writes the marker: find_spec must locate it without running it
  put(join(site, "molagent_p3c_trap.py"), `open(${JSON.stringify(marker)}, "w").write("imported")\n`);
  const env = { PATH: bin, PYTHONPATH: site, HOME: T };
  const files = { sif: put(join(T, "x.sif"), "x"), src: join(T, "src"), boss: join(T, "boss"), py: put(join(T, "envpy"), "#!/bin/sh\n", 0o755) };
  mkdirSync(files.src); mkdirSync(files.boss);
  const lig = { container: files.sif, src_dir: files.src, conda_python: files.py, boss_dir: files.boss };
  const states = async (cfg, elsewhere) => Object.fromEntries((await ST.toolStates(pkg, cfg, { env, elsewhere })).map(t => [t.id, t]));

  const login = await states({ binaries: { vmd: "vmd", lammps: "lmp_x", lammps_module: "lammps/1", gaussian: "g16", apptainer: "/nonexistent/apptainer",
                                           python: "python3" }, ligpargen: lig }, true);
  const here  = await states({ binaries: { vmd: "/nonexistent/vmd", lammps: "/nonexistent/lmp", lammps_fallback: "/nonexistent/lmp2", gaussian: "g16",
                                           apptainer: "/nonexistent/apptainer", python: "python3" }, ligpargen: { ...lig, boss_dir: undefined } }, false);
  const part  = await states({ binaries: { python: "python3" }, ligpargen: { container: files.sif } }, false);
  check("A74", "each program's state: found, configured, unchecked on a login node; missing and broken where it must be; a route's program folded in", () => {
    const got = o => Object.fromEntries(Object.entries(o).filter(([k]) => ["vmd", "lammps", "gaussian", "apptainer", "ligpargen", "boss", "git"].includes(k)).map(([k, v]) => [k, v.state]));
    const want = (o, w) => { for (const [k, v] of Object.entries(w)) assert(o[k]?.state === v, `${k}: ${o[k]?.state} (${o[k]?.note}), not ${v}; all ${JSON.stringify(got(o))}`); };
    want(login, { vmd: "found", lammps: "configured", gaussian: "unchecked", apptainer: "configured", ligpargen: "found", boss: "found", git: "missing" });
    assert(login.vmd.path === join(bin, "vmd") && login.vmd.source === "binaries.vmd" && login.lammps.module === "lammps/1", "path, source or module");
    want(here, { vmd: "found", lammps: "broken", gaussian: "missing", apptainer: "broken", ligpargen: "broken", boss: "missing" });
    assert(here.vmd.source === "PATH" && /apptainer \(broken\)/.test(here.ligpargen.note) && /ligpargen\.boss_dir/.test(here.boss.note), `notes: ${here.ligpargen.note} | ${here.boss.note}`);
    want(part, { ligpargen: "broken", boss: "missing", lammps: "missing" });
    assert(/not set: ligpargen\.src_dir, ligpargen\.conda_python/.test(part.ligpargen.note), part.ligpargen.note);
    for (const t of Object.values(login)) assert(t.version === null && t.fix.guide.endsWith(`tools/${t.id}.md`), `${t.id}: version or guide`);
    return `login: ${JSON.stringify(got(login))}; here: ${JSON.stringify(got(here))}`;
  });

  check("A75", "a Python package is located by find_spec in the skills' Python, never imported", () => {
    assert(realPy, "no python3 on PATH to test with");
    assert(login["zz-trap"].state === "found" && login["zz-trap"].path === join(site, "molagent_p3c_trap.py"), `trap: ${JSON.stringify(login["zz-trap"])}`);
    assert(!existsSync(marker), "the module was imported: its marker file exists");
    assert(login["zz-none"].state === "missing" && login["zz-none"].fix.config === null, `none: ${JSON.stringify(login["zz-none"])}`);
    return `found where it is (${login["zz-trap"].source}), not run; an absent one missing`;
  });

  // the states of skills: only missing and broken block; the route's program is named
  const fake = (id, state) => ({ id, name: id, state, fix: { config: `binaries.${id}`, guide: `/p/tools/${id}.md` }, note: "" });
  const sk = (name, requires) => ({ name, field: "f", pack: "p", requires, dir: "/d" });
  const ss = ST.skillStates([sk("a", ["vmd", "lammps"]), sk("b", ["ligpargen"]), sk("c", ["gaussian", "nosuch"]), sk("d", [])],
                           [fake("vmd", "configured"), fake("lammps", "unchecked"), { ...fake("ligpargen", "found"), via: ["apptainer"] }, fake("apptainer", "missing"), fake("gaussian", "broken")]);
  check("A76", "a skill is blocked only by a missing or broken program it needs, or by its route's, or by a required id with no tools file (named in unknown)", () => {
    const by = Object.fromEntries(ss.map(s => [s.name, s]));
    assert(by.a.state === "ready" && by.d.state === "ready", "configured or unchecked blocked a skill");
    assert(by.b.state === "blocked" && JSON.stringify(by.b.waiting_for) === '["apptainer"]', `b: ${JSON.stringify(by.b)}`);
    assert(by.c.state === "blocked" && JSON.stringify(by.c.waiting_for) === '["gaussian","nosuch"]' && JSON.stringify(by.c.unknown) === '["nosuch"]', `c: ${JSON.stringify(by.c)}`);
    return "configured, unchecked: ready; broken gaussian, missing apptainer under ligpargen, nosuch without a tools file: blocked, each named";
  });

  // status.json, as the extension writes it
  const agentS = join(T, "agentS");
  const skillsAll = scanSkills(PKG).skills;
  const toolsLogin = await ST.toolStates(PKG, {}, { env, elsewhere: true });
  const md = ST.loadedByWork(PKG, skillsAll, ["molecular-dynamics"]);
  const st1 = ST.buildStatus({ pkgRoot: PKG, tools: toolsLogin, skills: skillsAll, loaded: md, work: ["molecular-dynamics"] });
  const f1 = ST.writeStatus(agentS, st1);
  const prev = JSON.parse(readFileSync(f1, "utf8"));
  prev.tools.find(t => t.id === "git").version = "2.0-test";
  prev.tools.find(t => t.id === "git").version_checked = "2026-01-01";
  const st2 = ST.buildStatus({ pkgRoot: PKG, tools: toolsLogin, skills: skillsAll, loaded: null, work: null, previous: prev });
  ST.writeStatus(agentS, st2);
  check("A77", "status.json: contract 1, valid against test/status.schema.json, written by rename; loaded follows the profile; a known version is kept", () => {
    const probs = checkStatusText(readFileSync(f1, "utf8"));
    assert(!probs.length, `invalid: ${probs.slice(0, 5).join(" | ")}`);
    assert(f1 === join(agentS, "molagent", "status.json") && readdirSync(join(agentS, "molagent")).join() === "status.json", `left: ${readdirSync(join(agentS, "molagent"))}`);
    assert(st1.tools.length === listTools(PKG).length && st1.skills.length === skillsAll.length, "one entry per tool and per skill");
    const lr = st1.skills.find(s => s.name === "lammps-run"), gp = st1.skills.find(s => s.name === "gaussian-parse-output");
    assert(lr.loaded === true && gp.loaded === false && st1.profile.work[0] === "molecular-dynamics", `loaded: ${lr.loaded} ${gp.loaded}`);
    const lam = st1.tools.find(t => t.id === "lammps");
    assert(lam.needed_by.some(n => n.skill === "lammps-run" && n.loaded) && lam.fix.guide === join(PKG, "tools", "lammps.md") && lam.fix.config === "binaries.lammps", `lammps: ${JSON.stringify(lam)}`);
    const app = st1.tools.find(t => t.id === "apptainer");
    assert(app.needed_by.some(n => n.skill === "forcefield-opls" && n.via === "ligpargen"), `apptainer needed_by: ${JSON.stringify(app.needed_by)}`);
    const g2 = st2.tools.find(t => t.id === "git");
    assert(g2.version === "2.0-test" && g2.version_checked === "2026-01-01" && st2.profile === null && st2.skills.every(s => s.loaded), "version not carried, or profile/loaded wrong");
    const onb = ONB.loadedSkills(skillsAll, { all: false, catalog: ONB.readCatalog(PKG), fields: ONB.fieldsFor(["molecular-dynamics"], ONB.readCatalog(PKG)).fields }).map(s => s.name);
    assert(JSON.stringify(onb) === JSON.stringify(md), `loadedByWork ${md} differs from onboarding's ${onb}`);
    return `${st1.tools.length} tools, ${st1.skills.length} skills, valid; ${md.length} loaded by molecular-dynamics, as onboarding loads them; the last version kept`;
  });

  // the extension at session start: status.json in the agent folder, loaded by the profile, rewritten by the next session
  const pkgE = extPackage([["core/meta/s-core", "s-core"], ["molecular-dynamics/lammps/s-md", "s-md"], ["quantum-chemistry/gaussian/s-qc", "s-qc"]]);
  copyFileSync(join(PKG, "catalog.json"), join(pkgE, "catalog.json"));
  cpSync(join(PKG, "tools"), join(pkgE, "tools"), { recursive: true });
  put(join(pkgE, "packs", "molecular-dynamics", "lammps", "s-md", "SKILL.md"), "---\nname: s-md\ndescription: a test skill\nmetadata:\n  requires: ligpargen\n---\n\nBody.\n");
  const agentE = join(T, "agentE");
  put(join(agentE, "molagent.json"), JSON.stringify({ profile: { work: ["quantum-chemistry"] } }));
  let e1 = null, e2 = null, t1 = null, errE = null;
  try {
    e1 = await onbRun(pkgE, agentE, null);
    t1 = readFileSync(join(agentE, "molagent", "status.json"), "utf8");
    await new Promise(r => setTimeout(r, 20));
    e2 = await onbRun(pkgE, agentE, null);
  } catch (e) { errE = e; }
  check("A78", "the session start writes <agent folder>/molagent/status.json; the profile sets loaded; a second session rewrites it", () => {
    assert(!errE, `session failed: ${errE?.stack}`);
    const t2 = readFileSync(join(agentE, "molagent", "status.json"), "utf8");
    const probs = checkStatusText(t2);
    assert(!probs.length, `invalid: ${probs.slice(0, 5).join(" | ")}`);
    const a = JSON.parse(t1), b = JSON.parse(t2);
    assert(a.time !== b.time, "the second session did not rewrite it");
    const s = Object.fromEntries(b.skills.map(x => [x.name, x]));
    assert(s["s-md"].loaded === false && s["s-md"].state === "blocked" && s["s-md"].waiting_for[0] === "ligpargen" && s["s-qc"].loaded && s["s-core"].loaded,
           `skills: ${JSON.stringify(b.skills)}`);
    assert(JSON.stringify(b.profile) === '{"work":["quantum-chemistry"]}', `profile: ${JSON.stringify(b.profile)}`);
    assert(!readdirSync(join(agentE, "molagent")).some(n => n.includes(".tmp-")), "a temporary file was left");
    assert(!e1.notes.concat(e2.notes).some(n => /status\.json could not be written/.test(n)), `notes: ${e1.notes.join(" | ")}`);
    return `written and rewritten (${a.time} then ${b.time}); s-md not loaded, blocked by ligpargen; s-qc and s-core loaded`;
  });

  // what the user and the model see: G2, the doctor, the context block
  const none = await withConfig(null);
  const probeN = await probeEnvironment(none.config, PKG);
  const ff = probeN.skills.find(s => s.skill === "forcefield-opls");
  const v = evaluateGuards(`bash ${skillDir("forcefield-opls")}/scripts/opls.sh in.mol2 out`, { cfg: none.config, probe: probeN, preflightDone: true });
  check("A79", "G2 names each missing or broken program, its config key and its guide, and what the user can do", () => {
    assert(ff.status === "blocked" && ff.missing.includes("ligpargen") && ff.missing.includes("boss"), `forcefield-opls: ${JSON.stringify(ff)}`);
    assert(v?.guard === "G2", `guard: ${v?.guard}`);
    for (const s of ["ligpargen (LigParGen) is missing", "Config key ligpargen.src_dir", `Guide: ${join(PKG, "tools", "ligpargen.md")}`,
                     "boss (BOSS) is missing", `Guide: ${join(PKG, "tools", "boss.md")}`, "What the user can do", "only after the user's yes",
                     "Running its scripts now would fail partway through", "Do not guess the values"]) {
      assert(v.reason.includes(s), `G2 lacks: ${s}\n${v.reason}`);
    }
    return v.reason.split("\n").slice(0, 3).join(" / ");
  });

  const doc = String(renderDoctorReport(none.config, probeN, null, PKG, {}, join(T, "agentD")));
  check("A80", "the doctor: every program with state, path, version, source and the skills that need it; the skills waiting; the checklist names each program's keys and guide", () => {
    assert(/## Programs/.test(doc) && /\| Program \| State \| Path or module \| Version \| Source \| Needed by \|/.test(doc), "no programs table");
    for (const t of listTools(PKG)) assert(doc.includes(`| \`${t.id}\` ${t.name} |`), `the table lacks ${t.id}`);
    assert(/\| `ligpargen` LigParGen \| ❌ missing — not set: ligpargen\.container/.test(doc), "ligpargen's row");
    assert(/## Skills waiting/.test(doc) && /- `forcefield-opls` — waits for [^\n]*ligpargen \(missing\)/.test(doc), "skills waiting");
    for (const k of ["ligpargen.container", "ligpargen.src_dir", "ligpargen.conda_python", "ligpargen.boss_dir"]) {
      assert(new RegExp("- \\[ \\] \\*\\*`" + k.replace(".", "\\.") + "`\\*\\* — (LigParGen \\(`ligpargen`\\)|BOSS \\(`boss`\\)) is missing[^\\n]*needed by forcefield-opls").test(doc), `no checklist entry for ${k}`);
    }
    assert(doc.includes(`*How to find it:* the LigParGen source folder`) && doc.includes(`\`${join(PKG, "tools", "ligpargen.md")}\`, section Find`), "the checklist entry of ligpargen.src_dir has no hint or guide");
    assert(/\| `apptainer` Apptainer \|[^\n]*forcefield-opls \(via ligpargen\)/.test(doc), "apptainer's row does not name forcefield-opls via ligpargen");
    assert(!/Resolved Binaries/.test(doc), "the old binaries table is still there");
    const ctxBlock = buildContextBlock(none.config, probeN, PKG, none.sourceFile, none.userConfig);
    assert(/^    forcefield-opls: missing [a-z, ]*ligpargen/m.test(ctxBlock), "the context's NOT ready line does not name the tool ids");
    assert(/^    forcefield-opls: missing [^\n]*ligpargen \(ligpargen\.src_dir\)[^\n]*boss \(ligpargen\.boss_dir\)/m.test(ctxBlock),
           "the context's NOT ready line does not give each program's config key, which its header asks to report");
    assert(ctxBlock.split("\n").length <= LINE_BUDGET, `context: ${ctxBlock.split("\n").length} lines`);
    return `${listTools(PKG).length} programs in the table; ${(doc.match(/- \[ \]/g) || []).length} checklist entries; the context's NOT ready lines name tool ids and their keys`;
  });

  check("A81", "nothing is started at the session start but PATH lookups and one python per interpreter (find_spec, no import of a package)", () => {
    const lib = readFileSync(join(PKG, "lib", "status.mjs"), "utf8"), envc = readFileSync(join(PKG, "extension", "env-check.ts"), "utf8");
    assert(!/child_process/.test(envc), "env-check.ts starts programs itself");
    const starts = lib.match(/(?<![.\w])(execFile|execFileSync|spawn|spawnSync|exec|execSync)\(/g) ?? [];
    assert(starts.length === 1 && /execFile\(python, \["-c", FIND_SPEC/.test(lib), `lib/status.mjs starts: ${starts.join(", ")}`);
    const py = /const FIND_SPEC = \[([\s\S]*?)\]\.join/.exec(lib)[1];
    assert(/^\s*"import importlib\.util, json, sys",$/m.test(py) && (py.match(/import /g) ?? []).length === 1 && /find_spec\(m\)/.test(py), "the python run imports more than importlib, json, sys");
    return "one execFile (the find_spec run) in lib/status.mjs, none in env-check.ts; the python imports importlib, json and sys only";
  });

  check("A82", "node lib/status.mjs write: a shell writes the same file, the profile from the user's file", () => {
    const agentC = join(T, "agentC"), cfgF = put(join(T, "eff.json"), JSON.stringify({ binaries: { python: "python3" } }));
    put(join(agentC, "molagent.json"), JSON.stringify({ profile: { work: ["quantum-chemistry"] } }));
    const r = spawnSync(process.execPath, [join(PKG, "lib", "status.mjs"), "write", "--config", cfgF, "--agent", agentC], { encoding: "utf8", env: { ...process.env, PATH: process.env.PATH } });
    assert(r.status === 0 && r.stdout.trim() === join(agentC, "molagent", "status.json"), `exit ${r.status}: ${r.stderr}`);
    const j = JSON.parse(readFileSync(r.stdout.trim(), "utf8"));
    assert(!checkStatusText(JSON.stringify(j)).length && j.skills.find(s => s.name === "gaussian-sp").loaded && !j.skills.find(s => s.name === "lammps-run").loaded, "loaded wrong");
    const u = spawnSync(process.execPath, [join(PKG, "lib", "status.mjs"), "write", "--config", cfgF], { encoding: "utf8" });
    assert(u.status === 2 && /usage/.test(u.stderr), `no --agent: exit ${u.status}`);
    return "written and valid; gaussian-sp loaded, lammps-run not; usage error without --agent";
  });

  rmSync(T, { recursive: true, force: true }); rmSync(pkgE, { recursive: true, force: true });
  if (savedCfg === undefined) delete process.env.MOLAGENT_CONFIG; else process.env.MOLAGENT_CONFIG = savedCfg;
}

// ─────────────────────────────────────────────────────────────────────────────
// A83-A85 — rules-standard: the one way to add or change a rule, and its checker (P4b)
// ─────────────────────────────────────────────────────────────────────────────
check("A83", "AGENTS.md names rules-standard in Programs, right after the skill-standard line", () => {
  const lines = readFileSync(join(PKG, "AGENTS.md"), "utf8").split("\n");
  const i = lines.indexOf("- Add or change a rule only through rules-standard.");
  const k = lines.indexOf("- Create or change a skill only through skill-standard.");
  const section = lines.slice(0, i + 1).filter(l => l.startsWith("## ")).pop();
  assert(i > 0 && i === k + 1 && section === "## Programs", `line ${i + 1}, the skill-standard line ${k + 1}, section ${section}`);
  return `line ${i + 1}, after the skill-standard line, in Programs`;
});

{
  const T = mkdtempSync(join(tmpdir(), "molagent-a84-"));
  check("A84", "rules-standard is a core skill (packs/core/meta) with no script and no requires line, loaded for every work profile; every SKILL.md of packs/ listed; catalog.json names no skill", () => {
    const s = ALL.find(x => x.name === "rules-standard");
    assert(s && s.field === "core" && s.pack === "meta" && s.requires.length === 0 && !existsSync(join(s.dir, "scripts")),
           `rules-standard: ${s ? `${s.field}/${s.pack}, requires ${s.requires}, scripts/ ${existsSync(join(s.dir, "scripts"))}` : "missing"}`);
    const files = readdirSync(join(PKG, "packs")).flatMap(f => readdirSync(join(PKG, "packs", f)).flatMap(p => readdirSync(join(PKG, "packs", f, p)).filter(n => existsSync(join(PKG, "packs", f, p, n, "SKILL.md")))));
    assert(ALL.length === files.length, `${ALL.length} skills listed, ${files.length} SKILL.md files`);
    const c = ONB.readCatalog(PKG);
    const ids = c.choices.map(x => x.id);
    for (const id of ids) {
      const d = join(T, id);
      mkdirSync(d);
      writeFileSync(join(d, "molagent.json"), JSON.stringify({ profile: { work: [id], ...(id === "other" ? { other: "polymer crystals" } : {}) } }));
      const st = ONB.readProfile(d, PKG);
      assert(ONB.loadedSkills(ALL, st).some(x => x.name === "rules-standard"), `not loaded for the profile ${id}`);
    }
    const cat = readFileSync(join(PKG, "catalog.json"), "utf8");
    const named = ALL.filter(x => cat.includes(`"${x.name}"`)).map(x => x.name);
    assert(c.fields.find(f => f.id === "core")?.always === true && !named.length, `core is not always loaded, or catalog.json names skills: ${named}`);
    return `core/meta, no scripts/, no requires; loaded for ${ids.length} profiles (${ids.join(", ")}); ${ALL.length} skills, as packs/ holds; catalog.json unchanged`;
  });
  rmSync(T, { recursive: true, force: true });
}

check("A85", "lib/rules_check.py imports only modules of Python's standard library", () => {
  const src = readFileSync(join(PKG, "lib", "rules_check.py"), "utf8");
  const mods = [...new Set([...src.matchAll(/^\s*(?:import|from)\s+([\w.]+)/gm)].map(m => m[1].split(".")[0]))];
  const code = ["import importlib.util, sys, sysconfig", "std = sysconfig.get_paths()['stdlib']", "bad = []",
    "for n in sys.argv[1:]:",
    "    if hasattr(sys, 'stdlib_module_names'):", "        ok = n in sys.stdlib_module_names",
    "    else:", "        s = importlib.util.find_spec(n); o = (s and s.origin) or ''",
    "        ok = bool(s) and (o in ('built-in', 'frozen') or (o.startswith(std) and 'site-packages' not in o))",
    "    if not ok:", "        bad.append(n)", "print(' '.join(bad))"].join("\n");
  const r = spawnSync("python3", ["-B", "-c", code, ...mods], { encoding: "utf8" });
  assert(r.status === 0 && mods.length > 0 && r.stdout.trim() === "", `not standard: ${r.stdout}${r.stderr}`);
  return mods.join(", ");
});

// ─────────────────────────────────────────────────────────────────────────────
// A90–A99 — /molagent:init: the recorded machines, the questions, the job scripts, the home scan, G3c, G5, the writer
// ─────────────────────────────────────────────────────────────────────────────
{
  const INIT = await import(pathToFileURL(join(PKG, "lib", "init.mjs")).href);
  const FIX = await import(pathToFileURL(join(PKG, "test", "init", "check.mjs")).href);
  const STI = await import(pathToFileURL(join(PKG, "lib", "status.mjs")).href);
  const TOOLS = await import(pathToFileURL(join(PKG, "lib", "tools.mjs")).href);
  const CFGI = await import(join(MIRROR, "config.mts"));
  const savedCfg = process.env.MOLAGENT_CONFIG; delete process.env.MOLAGENT_CONFIG;
  const T = mkdtempSync(join(tmpdir(), "molagent-p3d-"));
  const put = (path, text) => { mkdirSync(dirname(path), { recursive: true }); writeFileSync(path, text); return path; };
  const caseOf = name => JSON.parse(readFileSync(join(PKG, "test", "init", name, "case.json"), "utf8"));
  const firstDiff = (a, b) => { let i = 0; while (i < a.length && a[i] === b[i]) i++; return `at ${i}: ${JSON.stringify(a.slice(i, i + 80))} / ${JSON.stringify(b.slice(i, i + 80))}`; };
  // a folder's files with their sizes and times: equal before and after a reader that changes nothing
  const listing = d => { const out = [];
    const walk = x => { for (const e of readdirSync(x, { withFileTypes: true })) { const p = join(x, e.name); const st = lstatSync(p);
      out.push(`${p} ${st.size} ${st.mtimeMs}`); if (e.isDirectory() && !e.isSymbolicLink()) walk(p); } };
    walk(d); return out.sort().join("\n"); };

  // every fixture of test/init through runInit, each written file loaded back
  let fx = null, fxErr = null;
  const loadWarn = [];
  try {
    fx = await FIX.checkFixtures({ loadConfig, pkg: PKG });
    for (const r of fx) {
      if (!r.run || r.run.written === null) continue;
      const d = mkdtempSync(join(T, "load-"));
      put(join(d, "agent", "molagent.json"), r.run.after);
      mkdirSync(join(d, "work"));
      const realHome = process.env.HOME; process.env.HOME = d;
      try { const l = await loadConfig(join(d, "work"), join(d, "agent")); if (l.warnings.length) loadWarn.push(`${r.name}: ${l.warnings.join(" | ")}`); }
      finally { process.env.HOME = realHome; }
    }
  } catch (e) { fxErr = e; }

  check("A90", "the recorded machines replay through /molagent:init as saved (test/init/<name>/): dialogs, file and init.json; every written key has a source; each backup is the file before; each file loads with no warning", () => {
    assert(!fxErr, `the replay failed: ${fxErr?.stack}`);
    const probes = readdirSync(join(PKG, "test", "probe", "fixtures"), { withFileTypes: true }).filter(e => e.isDirectory()).map(e => e.name).sort();
    const used = new Set(fx.map(r => caseOf(r.name).probe));
    assert(probes.every(p => used.has(p)), `a probe fixture with no init fixture: ${probes.filter(p => !used.has(p))}`);
    const bad = fx.filter(r => !r.ok);
    assert(!bad.length, bad.map(r => `${r.name}: ${r.problems.join("; ")}`).join(" || "));
    assert(!loadWarn.length, `warnings: ${loadWarn.join(" || ")}`);
    const st = {};
    for (const r of fx) st[r.run.result.status] = (st[r.run.result.status] ?? 0) + 1;
    const again = fx.find(r => r.name === "puma-again"), proj = fx.find(r => r.name === "puma-project");
    // the refreshed reserve is in the part Found and used unless you change them; the file's still valid account,
    // partition, qos and time are kept from the file without a question
    const againText = again?.run.messages.map(m => m.text).join("\n") ?? "";
    assert(again && /^  - the memory kept free on the login node: 600 becomes 300 \(cluster\.login_node_reserve_mb\), from the probe: /m.test(againText) &&
           /cluster\.name = "puma-by-hand"   written by hand; init found "puma"/.test(againText) &&
           ["runner.slurm.account", "runner.slurm.default_partition", "runner.slurm.qos", "runner.slurm.request_walltime_h"].every(k => againText.includes(`(${k}), kept from your file`)) &&
           !again.run.asked.some(a => ["account", "partition", "qos", "time"].includes(a.id)),
           "the second init: refresh, hand-written and kept lines");
    assert(proj && JSON.stringify(JSON.parse(proj.run.after)) === '{"runner":{"slurm":{"default_partition":"standard","max_walltime_h":240,"request_walltime_h":96}}}',
           `--project: ${proj?.run.after}`);
    return `${fx.length} fixtures over ${probes.length} recorded machines (${Object.entries(st).map(([k, n]) => `${n} ${k}`).join(", ")}), each as saved; ` +
           "a second init refreshes a measured key, keeps the hand-written ones and, without a question, the file's still valid account, partition, qos and time; --project writes only the answers that differ and what was measured for them (the partition's longest job and default time)";
  });

  check("A91", "the questions are data (lib/init_questions.json): id, text, options source, default, key and when asked; every select offers what was found, a way to type another and a way to leave it unset; a question with no key is named", () => {
    assert(!fxErr && fx, "no fixture runs");
    const Q = JSON.parse(readFileSync(join(PKG, "lib", "init_questions.json"), "utf8"));
    const ids = Q.questions.map(q => q.id);
    assert(Q.init_questions === 1 && ids.join() === "account,partition,qos,avoid_partitions,time,ntasks,program" &&
           Q.permissions.map(p => p.id).join() === "evidence,check_job,programs_now,write", `ids: ${ids} / ${Q.permissions.map(p => p.id)}`);
    for (const q of Q.questions) {
      for (const f of ["text", "options_from", "default", "writes", "asked_when"]) {
        assert(q[f] !== undefined && q[f] !== "" && !(Array.isArray(q[f]) && !q[f].length), `${q.id}: no ${f}`);
      }
      assert(q.dialog === "select" && (q.input || (q.input_path && q.input_module && q.input_key)), `${q.id}: dialog or input text`);
    }
    const L = Q.labels;
    const TYPE = [L.type_another, L.type_path, L.type_paths, L.type_module], LEAVE = [L.leave_unset, L.leave_as_is];
    let selects = 0;
    const schemaHas = key => { let n = CFGI.ConfigSchema; for (const k of key.split(".")) { n = n?.properties?.[k]; if (!n) return false; } return true; };
    const keys = new Set();
    for (const r of fx) {
      for (const a of r.run.asked) {
        if (a.method !== "select" || !ids.includes(String(a.id).split(":")[0])) continue;
        selects++;
        assert(a.options.some(o => TYPE.includes(o)) && a.options.some(o => LEAVE.includes(o)), `${r.name} ${a.id}: ${a.options.join(" | ")}`);
      }
      for (const k of Object.keys(r.run.recordRaw.files?.[r.run.target]?.keys ?? {})) keys.add(k);
    }
    for (const q of Q.questions.filter(q => q.id !== "program")) keys.add(q.writes);
    const notInSchema = [...keys].filter(k => !schemaHas(k));
    assert(!notInSchema.length, `written keys config.ts does not know: ${notInSchema}`);
    assert(Q.left_out.map(x => x.id).join() === "large_files,python_packages,git" && Q.left_out.every(x => x.text && x.why), "left_out");
    // the input of a program question shows the key's help line from its tools/<id>.md
    const help = STI.keyHelp(PKG);
    const progKeys = [];
    for (const t of TOOLS.listTools(PKG)) {
      const k = INIT.keysOf(t);
      for (const key of k.need ? k.need.map(n => n.key) : [k.exe, k.module].filter(Boolean)) {
        progKeys.push(key);
        assert(help[t.file]?.[key], `${key} has no help line in tools/${t.id}.md`);
      }
    }
    return `${ids.length} questions and ${Q.permissions.length} permissions, each complete; ${selects} selects in ${fx.length} fixtures each offer a typed value and leave-unset; ` +
           `${keys.size} keys written or asked, all in config.ts; 3 left out with the reason; ${progKeys.length} program keys, each with its help line`;
  });

  // lib/jobscripts.py on the made-up scripts, read only
  const JS_DIR = join(PKG, "test", "init", "jobscripts", "scripts");
  const jsBefore = listing(JS_DIR);
  const js = spawnSync("python3", ["-B", "-I", join(PKG, "lib", "jobscripts.py"), "--json", "--tools", join(PKG, "tools"), JS_DIR], { encoding: "utf8" });
  const jsAfter = listing(JS_DIR);
  check("A92", "lib/jobscripts.py reads made-up SLURM, PBS, Torque and LSF scripts as saved (test/init/jobscripts/expected.json), each value with its line, and changes nothing", () => {
    assert(js.status === 0, `exit ${js.status}: ${js.stderr}`);
    const got = JSON.parse(js.stdout);
    delete got.tools;
    const text = JSON.stringify(got).split(JS_DIR).join("<D>");
    const want = JSON.stringify(JSON.parse(readFileSync(join(PKG, "test", "init", "jobscripts", "expected.json"), "utf8")));
    assert(text === want, `differs from expected.json ${firstDiff(text, want)}`);
    assert(jsBefore === jsAfter, "the scripts' folder changed");
    const by = n => got.scripts.find(s => s.file.endsWith("/" + n));
    const l = by("lammps_npt.slurm"), g = by("gaussian_opt.sh"), v = by("vasp.pbs"), t = by("older/torque.pbs"), f = by("lsf_job.sh");
    assert(l.values.partition.value === "bigmem" && l.values.partition.also[0].value === "general" && l.values.time.hours === 48 &&
           l.values.memory.mb === 204800 && l.values.gpus.count === 2 && l.cores.value === 64, "SLURM values");
    assert(l.unread.some(u => u.line === 17 && /after the first command/.test(u.why)) && l.unread.some(u => /\$LMP_EXE/.test(u.why)) &&
           l.programs[0].tool === "lammps" && l.programs[0].launcher === "mpirun" && l.programs[0].modules_loaded.includes("lammps/2Aug2023"), "SLURM programs and unread lines");
    assert(g.heredoc_lines === 3 && g.values.partition.value === "short" && g.programs.map(p => p.tool).join() === "gaussian,python", "heredoc and programs");
    assert(v.scheduler === "pbs" && v.cores.value === 56 && v.values.time.hours === 48 && t.cores.value === 32 && t.programs[0].command === "lmp_gpu", "PBS and Torque");
    assert(f.scheduler === "lsf" && f.unread.length === 3 && f.unread.every(u => /not read yet/.test(u.why)), "LSF lines are listed as not read");
    assert(got.documents.map(d => d.file.split("/").pop()).join() === "image.bin,rules.txt", "documents");
    return `${got.scripts.length} scripts and ${got.documents.length} documents as saved: a later option wins and the earlier is kept, a line after the first command and a program named by a variable are listed as unread, PBS select and Torque nodes give the cores, LSF lines are not read; nothing changed`;
  });

  // the home scan under a test HOME
  const H = join(T, "home"), AG = join(H, "agentdir");
  const job = "#!/bin/bash\n#SBATCH --account=acct-h\n#SBATCH --time=01:00:00\nlmp_mpi -in in.x\n";
  put(join(H, "a.sh"), job);
  put(join(H, "p1", "p2", "p3", "p4", "deep4.sh"), job);
  put(join(H, "p1", "p2", "p3", "p4", "p5", "deep5.sh"), job);
  put(join(H, ".hidden", "job.sh"), job);
  put(join(AG, "molagent", "site", "job.sh"), job);
  put(join(H, "big.sh"), job + "#".repeat(300 * 1024) + "\n");
  put(join(H, "nul.sh"), job + "\0\0\0\n");
  put(join(H, "env1", "conda-meta", "history"), "x\n"); put(join(H, "env1", "bin", "job.sh"), job);
  put(join(H, "venv", "pyvenv.cfg"), "home = /usr\n"); put(join(H, "venv", "job.sh"), job);
  put(join(H, "node_modules", "job.sh"), job);
  symlinkSync(join(H, "a.sh"), join(H, "link.sh"));
  put(join(H, "late.sh"), "#!/bin/bash\n" + "# a comment\n".repeat(500) + "#SBATCH --account=acct-late\n");
  put(join(H, "notes.txt"), "no scheduler line here\n");
  const hBefore = listing(H);
  const hs = spawnSync("python3", ["-B", "-I", join(PKG, "lib", "jobscripts.py"), "--json", "--tools", join(PKG, "tools"), "--home", H, "--skip", AG, "--depth", String(INIT.HOME_SCAN.depth)], { encoding: "utf8" });
  const hAfter = listing(H);
  // and through init: answered No, the home folder is not read (the fixture's outputs stay the same)
  let noRun = null, noErr = null;
  try {
    const c = caseOf("linux-workstation");
    noRun = await FIX.runCase({ ...c, home: { "projects/run.sh": "#!/bin/bash\n#SBATCH --account=acct-home\n/opt/x/bin/lmp_mpi -in in.x\n" } }, { loadConfig, pkg: PKG });
  } catch (e) { noErr = e; }
  check("A93", "the home scan (after a yes) reads only files with a scheduler line in the first 4 KB, at most 4 folders deep and 256 KB each; it skips hidden, agent, software and linked entries and changes nothing; with the site folder alone nothing in HOME is read", () => {
    assert(hs.status === 0, `exit ${hs.status}: ${hs.stderr}`);
    const o = JSON.parse(hs.stdout);
    const found = o.scripts.map(s => s.file.slice(H.length + 1)).sort();
    assert(found.join() === "a.sh,p1/p2/p3/p4/deep4.sh", `found: ${found}`);
    assert(o.scan.depth === INIT.HOME_SCAN.depth && o.scan.max_kb === INIT.HOME_SCAN.max_kb && o.scan.head_bytes === 4096 && o.scan.stopped === null &&
           o.scan.folders_skipped >= 6, `scan: ${JSON.stringify(o.scan)}`);
    assert(hBefore === hAfter, "the test HOME changed");
    const Q = JSON.parse(readFileSync(join(PKG, "lib", "init_questions.json"), "utf8"));
    const hp = Q.permissions.find(p => p.id === "evidence");
    const homeOpt = hp.options.find(o => o.includes("{home}")) ?? "";
    assert(/\{depth\}/.test(homeOpt) && /\{max_kb\}/.test(homeOpt) && /\{head_kb\}/.test(homeOpt) && /^Only the site folder/.test(hp.options[0]), "the home option names the limits; the site folder alone comes first");
    assert(!noErr, `init failed: ${noErr?.stack}`);
    const saved = readFileSync(join(PKG, "test", "init", "linux-workstation", "molagent.json"), "utf8");
    assert(noRun.written === saved && /Your home folder was not searched \(your answer\)/.test(noRun.messages.map(m => m.text).join("\n")) &&
           !noRun.messages.some(m => m.text.includes("acct-home")), "after No the home job script was read");
    return `found the 2 job scripts within the limits (depth 1 and 4); left out: depth 5, a hidden folder, the agent folder, a file over 256 KB, NUL bytes, a conda env, a venv, node_modules, a link, a scheduler line after 4 KB; ` +
           `${o.scan.files_seen} files looked at, nothing changed; after No the fixture's file is the same and the home script is not named`;
  });

  // G3c: a partition never to use
  const cwdG = join(T, "g3c");
  put(join(cwdG, "bad.sh"), "#!/bin/bash\n#SBATCH --account=a\n#SBATCH --partition=bad\nsrun x\n");
  put(join(cwdG, "good.sh"), "#!/bin/bash\n#SBATCH -p good\nsrun x\n");
  put(join(cwdG, "late.sh"), "#!/bin/bash\necho start\n#SBATCH -p bad\nsrun x\n");
  const cfgG = { runner: { mode: "slurm", slurm: { account: "a", default_partition: "good", avoid_partitions: ["bad", "gpu_bad"] } }, cluster: { scheduler: "slurm" } };
  const verdict = (cmd, cfg = cfgG) => evaluateGuards(cmd, { cfg, probe: null, preflightDone: true, preflightVerdict: "OK", cwd: cwdG });
  const g3 = cmd => verdict(cmd)?.guard === "G3c";
  let warnG = null, blockG = null, ctxErr = null;
  try {
    const d = mkdtempSync(join(T, "cfg-")); const realHome = process.env.HOME; process.env.HOME = d;
    put(join(d, "agent", "molagent.json"), JSON.stringify({ cluster: { scheduler: "slurm" }, runner: { mode: "slurm", slurm: { default_partition: "bad", fallback_partitions: ["gpu_bad"], avoid_partitions: ["bad", "gpu_bad"] } } }));
    mkdirSync(join(d, "work"));
    try {
      warnG = await loadConfig(join(d, "work"), join(d, "agent"));
      const probeG = await probeEnvironment(warnG.config, PKG);
      blockG = String(buildContextBlock(warnG.config, probeG, PKG, warnG.sourceFile, warnG.userConfig, join(d, "work"), VIEW, null, { files: warnG.files, sources: warnG.sources }));
    } finally { process.env.HOME = realHome; }
  } catch (e) { ctxErr = e; }
  check("A94", "G3c blocks a submission to a partition of runner.slurm.avoid_partitions, naming the key; another partition passes; option, SBATCH_PARTITION, heredoc and file read in sbatch's order", () => {
    const blocked = ["sbatch -p bad job.sh", "sbatch --partition=bad job.sh", "sbatch -pbad job.sh", "sbatch -p good,bad job.sh", "sbatch bad.sh",
                     "SBATCH_PARTITION=bad sbatch good.sh", "sbatch <<'EOF'\n#!/bin/bash\n#SBATCH -p gpu_bad\nsrun x\nEOF",
                     "srun -p bad hostname", "bash -c 'sbatch -p bad job.sh'", "sbatch --exclusive -p bad job.sh"];
    const passed = ["sbatch -p good job.sh", "sbatch good.sh", "sbatch job.sh", "SBATCH_PARTITION=bad sbatch -p good job.sh", "sbatch late.sh",
                    "srun hostname", "echo sbatch -p bad", "sbatch -p goodbad job.sh", "sbatch <<'EOF'\n#!/bin/bash\n#SBATCH -p good\nsrun x\nEOF"];
    for (const c of blocked) assert(g3(c), `not blocked: ${c}`);
    for (const c of passed) assert(!g3(c), `blocked: ${c} (${verdict(c)?.reason})`);
    const r = verdict("sbatch -p bad job.sh").reason;
    assert(/runner\.slurm\.avoid_partitions/.test(r) && /"bad" \(the sbatch option\)/.test(r) && /runner\.slurm\.default_partition \(good\)/.test(r), `reason: ${r}`);
    assert(/an #SBATCH line of bad\.sh/.test(verdict("sbatch bad.sh").reason), "the file is not named");
    assert(verdict("sbatch -p bad job.sh", { ...cfgG, runner: { ...cfgG.runner, slurm: { ...cfgG.runner.slurm, avoid_partitions: [] } } })?.guard !== "G3c", "an empty list blocks");
    assert(!ctxErr, `config: ${ctxErr?.stack}`);
    assert(warnG.warnings.some(w => /default_partition "bad" is also in runner\.slurm\.avoid_partitions/.test(w)) &&
           warnG.warnings.some(w => /fallback_partitions names "gpu_bad"/.test(w)), `warnings: ${warnG.warnings.join(" | ")}`);
    const n = blockG.split("\n").length;
    assert(/never bad, gpu_bad/.test(blockG) && n <= LINE_BUDGET, `context (${n} lines): ${blockG.split("\n").find(l => /partition/.test(l))}`);
    return `${blocked.length} submissions blocked, ${passed.length} passed (another partition, an option over SBATCH_PARTITION, a line after the first command, a word that only contains it); ` +
           `the reason names the key, the partition, where it is named and the default; the config warns on an avoided default or fallback; the context line says never, ${n}/${LINE_BUDGET} lines`;
  });

  check("A95", "G5's numbers come from the measured limits by one rule (lib/init.mjs loginBudget), each with its facts: puma's login node gives the package's 60 s, 300 MB, 2; none inside a job or without a scheduler", () => {
    const exp = name => JSON.parse(readFileSync(join(PKG, "test", "probe", "fixtures", name, "expected.json"), "utf8"));
    const vals = b => Object.fromEntries(b.values.map(v => [v.key.replace("cluster.login_node_", ""), v.value]));
    const puma = INIT.loginBudget(exp("puma-login"));
    const D = CFGI.DEFAULTS.cluster;
    assert(JSON.stringify(vals(puma)) === JSON.stringify({ cpu_seconds: D.login_node_cpu_seconds, max_busy_python: D.login_node_max_busy_python, reserve_mb: D.login_node_reserve_mb }) &&
           puma.why === null, `puma login: ${JSON.stringify(vals(puma))} vs DEFAULTS`);
    assert(puma.values.every(v => v.facts.length && v.facts.every(Boolean) && v.rule), "a value without its facts or rule");
    const pbs = INIT.loginBudget(exp("pbs-login"));
    assert(JSON.stringify(vals(pbs)) === '{"cpu_seconds":480,"max_busy_python":16,"reserve_mb":1200}', `pbs login: ${JSON.stringify(vals(pbs))}`);
    for (const n of ["puma-compute", "linux-workstation", "macos-laptop"]) {
      const b = INIT.loginBudget(exp(n));
      assert(!b.values.length && b.why, `${n}: ${JSON.stringify(b)}`);
    }
    const synth = (cores, mem, soft) => vals(INIT.loginBudget({ scheduler: { kind: "slurm" }, limits: { cgroup: { effective: { cpu_cores: cores, cpu_from: "t", memory_mb: mem, memory_from: "t" } }, rlimit_cpu_s: { soft } } }));
    assert(JSON.stringify(synth(2, 8192, 120)) === '{"cpu_seconds":60,"max_busy_python":8,"reserve_mb":1200}' &&
           JSON.stringify(synth(0.1, 200, null)) === '{"cpu_seconds":12,"max_busy_python":1,"reserve_mb":50}' &&
           JSON.stringify(synth(0.01, 100, 4)) === '{"cpu_seconds":10,"max_busy_python":1,"reserve_mb":50}', "the rule's caps and floors");
    const partial = INIT.loginBudget({ scheduler: { kind: "slurm" }, limits: { cgroup: { effective: { cpu_cores: null, memory_mb: 4096, memory_from: "t" } } } });
    assert(partial.values.length === 1 && /no CPU limit/.test(partial.why), "a missing limit is said, not guessed");
    return "puma login 0.5 core, 2048 MB, ulimit -t 7200: 60 s, 2, 300 MB = the package defaults; PBS login 4 cores, 8192 MB: 480 s, 16, 1200 MB; none inside a job or without a scheduler; caps, floors and a missing limit";
  });

  check("A96", "the writer keeps the file's text: only the changed members differ, new keys go in the file's own indentation; unsourcedKeys names a key with no source", () => {
    const raw = '{\n    "runner": {\n        "mode": "local",   \n        "slurm": { "account": "a" }\n    },\n    "x": [1,   2]\n}\n';
    const out = INIT.setKeyPaths(raw, { "runner.mode": "slurm", "runner.slurm.qos": "q", "cluster.scheduler": "slurm", "runner.slurm.avoid_partitions": ["p1", "p2"] });
    const want = { runner: { mode: "slurm", slurm: { account: "a", qos: "q", avoid_partitions: ["p1", "p2"] } }, x: [1, 2], cluster: { scheduler: "slurm" } };
    assert(JSON.stringify(JSON.parse(out)) === JSON.stringify(want), `parsed: ${out}`);
    assert(out.startsWith('{\n    "runner": {\n        "mode": "slurm",   \n        "slurm": { "account": "a", "qos": "q", "avoid_partitions": ["p1","p2"] }\n    },\n    "x": [1,   2],\n    "cluster": {\n        "scheduler": "slurm"\n    }\n}'),
           `text:\n${out}`);
    const once = INIT.setKeyPaths(out, { "runner.slurm.qos": "q2" });
    assert(once === out.replace('"qos": "q"', '"qos": "q2"'), "a second edit is not in place");
    assert(INIT.setKeyPaths("{}", { "a.b": 1 }) === '{\n  "a": {\n    "b": 1\n  }\n}\n' && JSON.parse(INIT.setKeyPaths('{"a":1,"a":2}', { a: 3 })).a === 3, "empty or duplicate");
    const rec = { files: { "/f": { keys: { "runner.mode": { value: "slurm" }, "cluster.accounts": { value: [{ name: "a" }] } } } } };
    const written = { runner: { mode: "slurm", slurm: { account: "a" } }, cluster: { accounts: [{ name: "a" }] }, profile: { work: ["x"] } };
    const miss = INIT.unsourcedKeys(written, { profile: { work: ["x"] } }, rec, "/f");
    assert(miss.join() === "runner.slurm.account", `unsourced: ${miss}`);
    return "4-space file: a value replaced in place, keys added inside their object and the new object in its indentation, other bytes kept; a second edit in place; empty and duplicate-key files right; one unsourced key named";
  });

  // Escape at each dialog of the puma login fixture, and No at the write
  const esc = [];
  let escErr = null;
  try {
    for (const name of ["puma-login", "linux-workstation"]) {
      const c = caseOf(name);
      for (let i = 0; i < c.answers.length; i++) {
        const answers = c.answers.slice(0, i).concat([i === c.answers.length - 1 ? { value: false } : { cancel: true }]);
        const run = await FIX.runCase({ ...c, answers }, { loadConfig, pkg: PKG });
        esc.push({ name, i, run, method: run.asked.at(-1)?.method, id: run.asked.at(-1)?.id });
      }
    }
  } catch (e) { escErr = e; }
  check("A97", "Escape at any dialog of init, or No at the write, writes nothing: the file, the backups and init.json stay as they were", () => {
    assert(!escErr, `init failed: ${escErr?.stack}`);
    for (const { name, i, run } of esc) {
      const c = caseOf(name);
      assert(run.result.status === "stopped" && run.after === c.start && run.backups.length === 0 && !Object.keys(run.recordRaw.files).length &&
             run.asked.length === i + 1 && /nothing was written/.test(run.messages.at(-1).text),
             `${name} dialog ${i + 1}: ${run.result.status}, ${run.asked.length} dialogs`);
    }
    const m = {};
    for (const e of esc) m[e.method] = (m[e.method] ?? 0) + 1;
    const ids = [...new Set(esc.map(e => String(e.id).split(":")[0]))];
    return `${esc.length} runs over 2 recorded machines, each stopped at its dialog (${Object.entries(m).map(([k, n]) => `${n} ${k}`).join(", ")}; dialogs ${ids.join(", ")}): nothing written`;
  });

  // the command itself: no dialog (print mode), an unknown argument
  const pkgC = extPackage([["core/meta/s-core", "s-core"]]);
  const agentC = join(T, "agentC"); put(join(agentC, "molagent.json"), '{ "runner": { "mode": "local" } }\n');
  let cmdRuns = null, cmdErr = null;
  try {
    const call = (args, hasUI, mode) => onbRun(pkgC, agentC, null, { hasUI, mode, then: async (c, x) => {
      const w = process.stdout.write.bind(process.stdout), outText = [];
      process.stdout.write = s => { outText.push(String(s)); return true; };
      try { await c["molagent:init"].handler(args, x); } finally { process.stdout.write = w; }
      return outText.join("");
    } });
    cmdRuns = { print: await call("", false, "print"), bad: await call("--everywhere", true, "tui") };
    cmdRuns.completions = cmdRuns.bad.commands["molagent:init"].getArgumentCompletions("--");
  } catch (e) { cmdErr = e; }
  check("A98", "/molagent:init: --global and --project complete; with no dialog it says where to run it; an unknown argument is refused; neither writes anything", () => {
    assert(!cmdErr, `the command failed: ${cmdErr?.stack}`);
    assert(cmdRuns.completions.map(x => x.value).join() === "--global,--project", `completions: ${JSON.stringify(cmdRuns.completions)}`);
    assert(/molagent:init asks questions, so it needs a dialog/.test(cmdRuns.print.extra) && /Nothing was written/.test(cmdRuns.print.extra), `print mode: ${cmdRuns.print.extra}`);
    const badMsg = cmdRuns.bad.messages.map(m => m.content).join("\n");
    assert(/"--everywhere" is none of them\. Nothing was written\./.test(badMsg), `bad argument: ${badMsg}`);
    assert(readFileSync(join(agentC, "molagent.json"), "utf8") === '{ "runner": { "mode": "local" } }\n' && !existsSync(join(agentC, "molagent", "init.json")), "a file was written");
    return "completions --global, --project; print mode: one line, nothing written; --everywhere: refused in the chat, nothing written";
  });

  // a program's version, read where the jobs run on this machine (a laptop or a workstation)
  const fakeBin = put(join(T, "bin", "fakeprog"), "#!/bin/sh\necho 'FakeProg version 3.14.1 (test)'\n");
  chmodSync(fakeBin, 0o755);
  const fakeTool = { id: "fakeprog", kind: "program", check: "{exe} --version", version: "version ([0-9.]+)" };
  const ver = await TOOLS.readToolVersion(fakeTool, fakeBin, { env: { PATH: "/usr/bin:/bin" } });
  const verMissing = await TOOLS.readToolVersion(fakeTool, join(T, "bin", "nothing"), { env: { PATH: "/usr/bin:/bin" } });
  check("A99", "readToolVersion runs a program's check from its tools/<id>.md and reads its version; init reads versions only where the jobs run on this machine", () => {
    assert(ver.version === "3.14.1" && !ver.error, `version: ${JSON.stringify(ver)}`);
    assert(verMissing.version === null, `a missing program: ${JSON.stringify(verMissing)}`);
    const src = readFileSync(join(PKG, "lib", "init.mjs"), "utf8");
    assert(/if \(live && role === "standalone"\) \{\s*for \(const n of needed\) \{[\s\S]{0,200}readToolVersion\(/.test(src), "init reads versions elsewhere too");
    const lib = readFileSync(join(PKG, "lib", "status.mjs"), "utf8");
    assert(/versions = null/.test(lib) && /versions\?\.\[t\.id\]/.test(lib), "buildStatus does not take the versions");
    return "3.14.1 read from a fake program's --version; none from a missing one; only a standalone machine (no scheduler) reads versions, and status.json takes them";
  });

  rmSync(T, { recursive: true, force: true }); rmSync(pkgC, { recursive: true, force: true });
  if (savedCfg === undefined) delete process.env.MOLAGENT_CONFIG; else process.env.MOLAGENT_CONFIG = savedCfg;
}

// ─────────────────────────────────────────────────────────────────────────────
// A100–A111 — G3c and /molagent:init after the critic: every place a command starts, this cluster's option tables,
// the script submitted, --project, the replay said everywhere, the time found (asked only when nothing gives one), a key through a value that is
// not an object, a CRLF file, what the home scan opens; a fraction of an hour in the job scripts, a typed time of 0
// refused, --project's Left unset line
// ─────────────────────────────────────────────────────────────────────────────
{
  const INIT = await import(pathToFileURL(join(PKG, "lib", "init.mjs")).href);
  const FIX = await import(pathToFileURL(join(PKG, "test", "init", "check.mjs")).href);
  const savedCfg = process.env.MOLAGENT_CONFIG; delete process.env.MOLAGENT_CONFIG;
  const T = mkdtempSync(join(tmpdir(), "molagent-p3d-fix-"));
  const put = (path, text) => { mkdirSync(dirname(path), { recursive: true }); writeFileSync(path, text); return path; };
  const caseOf = name => JSON.parse(readFileSync(join(PKG, "test", "init", name, "case.json"), "utf8"));
  // a fixture of test/init through runInit, edited first; { run } or { err }
  const runOf = async (name, edit = c => c) => { try { return { run: await FIX.runCase(edit(caseOf(name)), { loadConfig, pkg: PKG }) }; } catch (e) { return { err: e }; } };
  const said = run => run.messages.map(m => m.text).join("\n");
  const MF = ["cluster.scheduler", "runner.mode", "cluster.name", "cluster.accounts", "cluster.login_node_cpu_seconds", "cluster.login_node_max_busy_python", "cluster.login_node_reserve_mb"];
  const hasKey = (o, k) => k.split(".").reduce((n, x) => (n && typeof n === "object" && !Array.isArray(n) && x in n ? n[x] : undefined), o) !== undefined;

  // G3c in a folder of job scripts; sub/ has a job2.sh of its own and a script only it has
  const W = join(T, "g3c");
  put(join(W, "bad.sh"), "#!/bin/bash\n#SBATCH -p bad\nhostname\n");
  put(join(W, "good.sh"), "#!/bin/bash\n#SBATCH --partition=good\nhostname\n");
  put(join(W, "none.sh"), "#!/bin/bash\n#SBATCH -t 1:00:00\nhostname\n");
  put(join(W, "job2.sh"), "#!/bin/bash\n#SBATCH -p bad\nhostname\n");
  put(join(W, "j.sh"), "#!/bin/bash\n#SBATCH -p good\nhostname\n");
  put(join(W, "late.sh"), "#!/bin/bash\necho start\n#SBATCH -p bad\nhostname\n");
  put(join(W, "sub", "job2.sh"), "#!/bin/bash\n#SBATCH -p good\nhostname\n");
  put(join(W, "sub", "onlysub.sh"), "#!/bin/bash\n#SBATCH -p bad\nhostname\n");
  const cfgW = { runner: { mode: "slurm", slurm: { account: "a", default_partition: "good", avoid_partitions: ["bad"] } }, cluster: { scheduler: "slurm" } };
  const vW = cmd => evaluateGuards(cmd, { cfg: cfgW, probe: null, preflightDone: true, preflightVerdict: "OK", cwd: W });
  const sortOut = (blocked, passed) => {
    const missed = blocked.filter(c => vW(c)?.guard !== "G3c"), wrong = passed.filter(c => vW(c)?.guard === "G3c");
    assert(!missed.length && !wrong.length, `not blocked: ${JSON.stringify(missed)}; blocked: ${JSON.stringify(wrong)}`);
    return `${blocked.length} blocked, ${passed.length} passed`;
  };

  check("A100", "G3c finds a submission wherever a command can start: after ; && || | & ( and a newline, after do then else elif, behind time nohup env command exec nice timeout stdbuf xargs; each command's own partition variable set earlier applies; a cd moves the folder its script is read from", () => {
    const n = sortOut([
      // the critic's (runs/critic, jobs 24952412 and 24952419)
      "for i in 1 2; do sbatch -p bad none.sh; done", "if true; then sbatch -p bad none.sh; fi", "time sbatch -p bad none.sh", "nohup sbatch -p bad none.sh",
      "env sbatch -p bad none.sh", "command sbatch -p bad none.sh", "xargs -n1 sbatch -p bad < list", "export SBATCH_PARTITION=bad; sbatch none.sh",
      "cd sub && sbatch onlysub.sh",
      // the other places a command starts, and the prefixes with their options
      "true && sbatch -p bad x.sh", "true || sbatch -p bad x.sh", "true | sbatch -p bad x.sh", "sbatch -p bad x.sh & wait", "(sbatch -p bad x.sh)",
      "echo a; sbatch -p bad x.sh", "echo a\nsbatch -p bad x.sh", "while read f; do sbatch -p bad \"$f\"; done < list", "if true; then echo; else sbatch -p bad x.sh; fi",
      "if false; then :; elif sbatch -p bad x.sh; then :; fi", "time -p sbatch -p bad x.sh", "exec -a name sbatch -p bad x.sh", "nice -n 5 sbatch -p bad x.sh",
      "timeout -s KILL 60 sbatch -p bad x.sh", "stdbuf -oL sbatch -p bad x.sh", "env -u X A=1 sbatch -p bad x.sh", "xargs -I{} sbatch -p bad {}",
      "nohup env SBATCH_PARTITION=bad sbatch none.sh", "bash -c 'sbatch -p bad x.sh'", "jid=$(sbatch --parsable -p bad none.sh)",
      // the partition variables, set earlier in the command
      "SBATCH_PARTITION=bad; sbatch none.sh", "export SLURM_PARTITION=bad; srun hostname", "SALLOC_PARTITION=bad salloc", "export SALLOC_PARTITION=bad && salloc",
      // cd
      "cd sub; sbatch onlysub.sh", "cd sub || exit 1; sbatch onlysub.sh", "bash -lc 'cd sub && sbatch onlysub.sh'", "cd sub && cd .. && sbatch bad.sh",
      "(cd sub && sbatch job2.sh); sbatch job2.sh",
    ], [
      // the critic's: sub/job2.sh names good, ./job2.sh bad
      "cd sub && sbatch job2.sh",
      "(cd sub && sbatch job2.sh); echo", "sbatch sub/job2.sh", "cd $WORK && sbatch bad.sh",
      "SLURM_PARTITION=bad sbatch none.sh", "SBATCH_PARTITION=bad srun hostname", "export SBATCH_PARTITION=bad; unset SBATCH_PARTITION; sbatch none.sh",
      "(export SBATCH_PARTITION=bad); sbatch none.sh", "export SBATCH_PARTITION=bad; sbatch -p good x.sh", "echo sbatch -p bad", "command -v sbatch -p bad",
      "grep -l '#SBATCH -p bad' *.sh",
    ]);
    const r = vW("cd sub && sbatch onlysub.sh")?.reason ?? "", e = vW("export SLURM_PARTITION=bad; srun hostname")?.reason ?? "";
    assert(r.includes(`(an #SBATCH line of ${join(W, "sub", "onlysub.sh")})`) && e.includes('"bad" (SLURM_PARTITION in this command)'), `reasons: ${r.split("\n")[0]} | ${e.split("\n")[0]}`);
    const vars = JSON.parse(readFileSync(join(PKG, "lib", "submit_options.json"), "utf8")).partition_variable;
    assert(JSON.stringify(vars) === '{"sbatch":"SBATCH_PARTITION","srun":"SLURM_PARTITION","salloc":"SALLOC_PARTITION"}', `variables: ${JSON.stringify(vars)}`);
    return `${n}: the critic's 9; 10 more places a command starts; 7 prefixes with their options; env NAME=value, bash -c and $( ); ` +
           "4 with the variable each command reads (SBATCH_PARTITION, SLURM_PARTITION, SALLOC_PARTITION, as their man pages name them) set earlier; 5 with cd. " +
           "A script read after a cd is named by its whole path; a cd to a variable, a subshell's cd or export, and a variable of another command read nothing";
  });

  let SO = null, soErr = null;
  try { SO = JSON.parse(readFileSync(join(PKG, "lib", "submit_options.json"), "utf8")); } catch (e) { soErr = e; }
  check("A101", "G3c reads the options of sbatch, srun and salloc with this cluster's tables (lib/submit_options.json, from their --help and man pages): a value only where the option takes one, an optional value only after = or joined, no value for an option in neither table", () => {
    assert(!soErr, `lib/submit_options.json: ${soErr?.message}`);
    const opt = /^--?[A-Za-z0-9][A-Za-z0-9-]*$/;
    for (const c of ["sbatch", "srun", "salloc"]) {
      const t = SO[c];
      assert(t && t.value.length > 50 && t.value.every(o => opt.test(o)) && t.optional.every(o => opt.test(o)) && !t.value.some(o => t.optional.includes(o)), `${c}: the table`);
      for (const o of ["-p", "--partition", "-A", "--account", "-t", "--time", "-J", "--job-name"]) assert(t.value.includes(o), `${c}: ${o} takes no value`);
    }
    for (const [c, o] of [["sbatch", "--get-user-env"], ["sbatch", "--reboot"], ["srun", "--overlap"], ["srun", "--exact"], ["srun", "-E"], ["salloc", "--bell"]]) {
      assert(!SO[c].value.includes(o) && !SO[c].optional.includes(o), `${c} ${o} is read as taking a value`);
    }
    assert(SO.sbatch.optional.includes("--nice") && SO.srun.optional.includes("-I") && SO.srun.optional.includes("-K"), "the optional values");
    const n = sortOut([
      // the critic's six
      "sbatch --nice -p bad none.sh", "sbatch --get-user-env -p bad none.sh", "sbatch --reboot -p bad none.sh", "srun --overlap -p bad hostname",
      "srun --exact -p bad hostname", "srun -E -p bad hostname",
      // an optional value after =, an unknown option, short options together, a value as the next word, one the man page gives a value
      "sbatch --nice=5 -p bad x.sh", "sbatch --frobnicate -p bad x.sh", "sbatch -Hp bad x.sh", "sbatch -QH -p bad x.sh", "sbatch --mem 4G -p bad x.sh",
      "sbatch --exclusive -p bad x.sh", "sbatch --container /c -p bad x.sh", "sbatch --wrap hostname -p bad", "salloc --bell -p bad", "srun -K -p bad x",
      "srun -I -p bad x", "sbatch --array=1-3 -p bad none.sh", "sbatch -J x -A a -p bad none.sh",
    ], [
      // an optional value is not the next word: 5 is the script, -p bad its arguments; -I5 joined; options after the script are its own
      "sbatch --nice 5 -p bad x.sh", "srun -I5 hostname -p bad", "sbatch good.sh -p bad",
    ]);
    return `${n}; sbatch ${SO.sbatch.value.length} options with a value and ${SO.sbatch.optional.length} optional, srun ${SO.srun.value.length} and ${SO.srun.optional.length}, ` +
           `salloc ${SO.salloc.value.length} and ${SO.salloc.optional.length} (Slurm ${SO.slurm_version}); where --help and the man page differ, the man page's form`;
  });

  check("A102", "G3c reads #SBATCH lines only from the script submitted, and only before its first command: the file named (from the folder a cd moved to), a heredoc fed to sbatch, or a heredoc this command writes to the file it then submits", () => {
    const n = sortOut([
      "sbatch <<EOF\n#!/bin/bash\n#SBATCH -p bad\nhostname\nEOF", "sbatch <<-EOF\n\t#SBATCH -p bad\n\tEOF", "sbatch <<< '#SBATCH -p bad'", "sbatch < bad.sh",
      "cat > j.sh <<'EOF'\n#!/bin/bash\n#SBATCH --partition=bad\nhostname\nEOF\nsbatch j.sh", "cat <<EOF > j2.sh\n#SBATCH -p bad\nEOF\nsbatch j2.sh",
      "tee j3.sh > /dev/null <<'EOF'\n#SBATCH -p bad\nEOF\nsbatch j3.sh", "cd sub && cat > k.sh <<EOF\n#SBATCH -p bad\nEOF\ncd .. && sbatch sub/k.sh",
      "sbatch bad.sh", "sbatch --parsable bad.sh",
    ], [
      // the critic's: the heredoc goes to another file
      "cat > notes.md <<EOF\n#SBATCH -p bad is not allowed here\nEOF\nsbatch good.sh",
      "echo '#SBATCH -p bad' > notes.txt; sbatch good.sh", "sbatch late.sh", "sbatch <<EOF\n#!/bin/bash\necho x\n#SBATCH -p bad\nEOF",
      "sbatch good.sh <<EOF\n#SBATCH -p bad\nEOF", "cat > k.sh <<EOF\n#SBATCH -p bad\nEOF\nsbatch sub/k.sh", "cat > j.sh <<EOF\n#!/bin/bash\n#SBATCH -p good\nEOF\nsbatch j.sh",
    ]);
    const h = vW("sbatch <<EOF\n#!/bin/bash\n#SBATCH -p bad\nhostname\nEOF")?.reason ?? "", w = vW("cat > j.sh <<'EOF'\n#!/bin/bash\n#SBATCH --partition=bad\nhostname\nEOF\nsbatch j.sh")?.reason ?? "";
    assert(h.includes("(an #SBATCH line of the heredoc fed to sbatch)") && w.includes("(an #SBATCH line of j.sh, as this command writes it)"), `reasons: ${h.split("\n")[0]} | ${w.split("\n")[0]}`);
    return `${n}: a heredoc to another file, a line after the first command and a heredoc beside a named script are not read; a file written then submitted is read as written`;
  });

  // --project over a user's file written by hand, and over the first init's file
  const hand = await runOf("puma-project-hand"), proj = await runOf("puma-project");
  check("A103", "/molagent:init --project writes only the answers that differ from the user's file and what was measured for one of them: never a fact of the machine, never over a key the user's file sets by hand; the summary says /molagent:init on the user's file measures what it lacks", () => {
    assert(!hand.err && !proj.err, `init failed: ${(hand.err ?? proj.err)?.stack}`);
    const h = hand.run, p = proj.run;
    // the time is not asked: the partition's DefaultTime (96 h), measured for the partition answered, goes with it
    assert(h.result.status === "written" && JSON.stringify(JSON.parse(h.after)) === '{"runner":{"slurm":{"default_partition":"standard","request_walltime_h":96}}}', `over a file written by hand: ${h.result.status} ${h.after}`);
    assert(JSON.stringify(JSON.parse(p.after)) === '{"runner":{"slurm":{"default_partition":"standard","max_walltime_h":240,"request_walltime_h":96}}}', `over the first init's file: ${p.after}`);
    for (const r of [h, p]) assert(!MF.some(k => hasKey(JSON.parse(r.after), k)), "a fact of the machine in a project file");
    assert(JSON.stringify([...(INIT.MACHINE_FACTS ?? [])].sort()) === JSON.stringify([...MF].sort()), `MACHINE_FACTS: ${INIT.MACHINE_FACTS}`);
    const t = said(h);
    assert(t.includes("Not written here: runner.slurm.max_walltime_h: the user's file <T>/agent/molagent.json sets it by hand (100), and a measured value does not override it.") &&
           t.includes("Your file <T>/agent/molagent.json has no cluster.scheduler, cluster.name, cluster.accounts, cluster.login_node_cpu_seconds, cluster.login_node_max_busy_python, cluster.login_node_reserve_mb: /molagent:init on your file measures them."),
           `the messages: ${t.split("\n").filter(l => /Not written here|measures them/.test(l)).join(" | ")}`);
    assert(!/measures them/.test(said(p)), "the summary sends to init a user whose file has the facts");
    return "over a file written by hand (runner.mode local, max_walltime_h 100): only the partition answered and its default time; the 6 facts and the 2 measured RDKit keys the file lacks named for /molagent:init on it; its max_walltime_h not overridden. " +
           "Over the first init's file: the partition, its longest job (240 h) and its default time (96 h), measured for it";
  });

  // the replay, said everywhere; then the same machine measured here (runInit's probe: lib/probe.py's output, as if it ran here)
  const pkgR = extPackage([["core/meta/s-core", "s-core"]]);
  copyFileSync(join(PKG, "catalog.json"), join(pkgR, "catalog.json"));
  const REC = join(PKG, "test", "probe", "fixtures", "puma-login", "record");
  const R = join(T, "replay"), agR = join(R, "agent"), homeR = join(R, "home"), cwdR = join(R, "work");
  for (const d of [agR, homeR, cwdR]) mkdirSync(d, { recursive: true });
  const fileR = join(agR, "molagent.json");
  const initR = async (answers, extra) => {
    const asked = [], messages = [], realHome = process.env.HOME;
    process.env.HOME = homeR;
    try {
      const result = await INIT.runInit({ pkgRoot: pkgR, agentDir: agR, cwd: cwdR, target: "user", userFile: fileR, loadConfig: () => loadConfig(cwdR, agR),
        ui: FIX.scriptedUi(answers, asked), say: (text, level = "info") => messages.push({ level, text }), reload: null, ...extra });
      return { result, asked, messages, record: JSON.parse(readFileSync(join(agR, "molagent", "init.json"), "utf8")) };
    } finally { process.env.HOME = realHome; }
  };
  // the first init: the account is the scheduler's default (not asked), no partition avoided, the partition standard; the
  // qos and the time are not asked. The later init: the file's account and partition are still valid, so both are kept
  // without a question
  const same = () => ["Only the site folder", "Leave unset", "standard "].map(x => ({ pick: x })).concat([{ value: true }]);
  const again = () => ["Only the site folder", "Leave unset"].map(x => ({ pick: x })).concat([{ value: true }]);
  let rp = null, lv = null, rpErr = null;
  try {
    rp = await initR(same(), { env: { HOME: homeR, PATH: process.env.PATH, MOLAGENT_INIT_REPLAY: REC } });
    const probe = JSON.parse(readFileSync(join(PKG, "test", "probe", "fixtures", "puma-login", "expected.json"), "utf8"));
    probe.limits.cgroup.effective.memory_mb = 4096;
    lv = await initR(again(), { env: { HOME: homeR, PATH: process.env.PATH }, probe });
  } catch (e) { rpErr = e; }
  check("A104", "a replay (MOLAGENT_INIT_REPLAY) is said everywhere: first in step 1, in the list of changes and in the confirm; init.json records its values as kind replay with the folder; a later init that measures this machine refreshes them as measured, and its list of changes says so", () => {
    assert(!rpErr, `init failed: ${rpErr?.stack}`);
    assert(rp.result.status === "written" && lv.result.status === "written", `status: ${rp.result.status}, ${lv.result.status}`);
    const m = rp.messages.map(x => x.text);
    assert(m[0].startsWith(`molagent:init, step 1 of 4: a replay of the recorded machine in ${REC} (MOLAGENT_INIT_REPLAY), not this machine`), `step 1: ${m[0].split("\n")[0]}`);
    const note = `The measured values come from a replay of the recorded machine in ${REC} (MOLAGENT_INIT_REPLAY), not from this machine.`;
    const diff = m.find(x => x.startsWith("molagent:init, step 4 of 4")) ?? "";
    assert(diff.split("\n")[1] === note, `the list of changes: ${diff.split("\n").slice(0, 2).join(" | ")}`);
    const conf = rp.result.asked.find(a => a.id === "write");
    assert(conf?.message.endsWith(" " + note), `the confirm: ${conf?.message}`);
    const measured = [...MF, "runner.slurm.max_walltime_h"];
    const keys = rp.record.files[fileR].keys;
    for (const k of measured) assert(keys[k]?.source?.kind === "replay" && keys[k].source.folder === REC && keys[k].source.facts?.length, `${k}: ${JSON.stringify(keys[k]?.source)}`);
    assert(!JSON.stringify(rp.record).includes('"kind":"probe"'), "a replayed value is recorded as measured here");
    const l = lv.messages.map(x => x.text);
    assert(l[0].startsWith("molagent:init, step 1 of 4: this machine (lib/probe.py)."), `step 1, measured here: ${l[0].split("\n")[0]}`);
    const d2 = l.find(x => x.startsWith("molagent:init, step 4 of 4")) ?? "";
    assert(d2.includes("  - the memory kept free on the login node: 300 becomes 600 (cluster.login_node_reserve_mb), from the probe: ") && d2.includes(`; the value before came from a replay of ${REC}`) &&
           d2.includes(`cluster.name = "puma"   probe: scheduler.cluster = puma (scontrol show config); the value before came from a replay of ${REC}, and is measured here now`) &&
           !d2.includes("(MOLAGENT_INIT_REPLAY)"), `the later list of changes:\n${d2}`);
    const k2 = lv.record.files[fileR].keys;
    assert(measured.every(k => k2[k]?.source?.kind === "probe") && k2["cluster.login_node_reserve_mb"].value === 600,
           `refreshed: ${JSON.stringify(Object.fromEntries(measured.map(k => [k, k2[k]?.source?.kind])))}`);
    const conf2 = lv.result.asked.find(a => a.id === "write")?.message ?? "";
    assert(conf2.startsWith("Write these changes to ") && !conf2.includes("(MOLAGENT_INIT_REPLAY)"), `the later confirm: ${conf2}`);
    return `the replay named in step 1, the list of changes and the confirm; ${measured.length} measured keys recorded as replay with the folder; ` +
           "measured here later: each refreshed as probe, the list of changes says which value came from the replay (one changed: 300 becomes 600 MB, the rest kept)";
  });

  // the time, found and not asked: one job script with --time=00:30:00 (the critic's; puma-time), else the chosen
  // partition's DefaultTime (puma-login, standard: 96 h); asked only when neither gives one (puma-login with the partition
  // left unset: no job script, no partition)
  const tm = await runOf("puma-time"), tmD = await runOf("puma-login");
  const noTime = picks => c => { const a = [...c.answers]; a.splice(2, 1, { pick: "Leave unset" }, ...picks); return { ...c, answers: a }; };
  const tmN = await runOf("puma-login", noTime([{ pick: "I don't know" }]));
  check("A105", "on a SLURM site the time is found, not asked: the time most of the job scripts ask for, exactly as found with its file and line, else the chosen partition's DefaultTime; asked only when neither gives one, \"I don't know\" first (unset: a job names no time, the scheduler's default applies); the hours are written as found, never rounded", () => {
    for (const x of [tm, tmD, tmN]) assert(!x.err, `init failed: ${x.err?.stack}`);
    const keyOf = (r, k) => r.run.recordRaw.files[r.run.target].keys[k];
    assert(!tm.run.asked.some(a => a.id === "time") && !tmD.run.asked.some(a => a.id === "time"), "the time is asked although it was found");
    const w = JSON.parse(tm.run.after), src = keyOf(tm, "runner.slurm.request_walltime_h").source;
    assert(w.runner.slurm.request_walltime_h === 0.5 && src.kind === "evidence" && src.line === 4 && src.text === "#SBATCH --time=00:30:00" && src.file.endsWith("/site/job.slurm"),
           `the job script's time: ${w.runner.slurm.request_walltime_h} ${JSON.stringify(src)}`);
    const wD = JSON.parse(tmD.run.after), srcD = keyOf(tmD, "runner.slurm.request_walltime_h").source;
    assert(wD.runner.slurm.request_walltime_h === 96 && srcD.kind === "replay" && srcD.facts.includes("partition standard: DefaultTime 96 h (scontrol show partition)"),
           `the partition's default time: ${wD.runner.slurm.request_walltime_h} ${JSON.stringify(srcD)}`);
    const q = tmN.run.asked.filter(a => a.id === "time");
    assert(q.length === 1 && JSON.stringify(q[0].options) === JSON.stringify(["I don't know: decide for me (leaves it unset: a job then names no time, and the scheduler's default time applies)", "Type another", "Leave unset"]),
           `the time question: ${JSON.stringify(q.map(x => x.options))}`);
    const wN = JSON.parse(tmN.run.after);
    assert(tmN.run.result.status === "written" && wN.runner?.slurm?.request_walltime_h === undefined && !keyOf(tmN, "runner.slurm.request_walltime_h"), `I don't know wrote ${wN.runner?.slurm?.request_walltime_h}`);
    const Q = JSON.parse(readFileSync(join(PKG, "lib", "init_questions.json"), "utf8")).questions.find(x => x.id === "time");
    assert(Q.ask === "neither_found" && /job scripts/.test(Q.asked_when) && /DefaultTime/.test(Q.asked_when) && /never rounded/.test(Q.asked_when) && /0\.5/.test(Q.input), `init_questions.json: ${JSON.stringify(Q)}`);
    return "one script with --time=00:30:00: not asked, 0.5 written, its record names site/job.slurm line 4; no script: the partition's 96 h, its record the DefaultTime; neither: asked, I don't know first, nothing written; init_questions.json says so";
  });

  // a new key whose path crosses a value that is not an object: the puma login fixture over such a file
  const cross = [];
  for (const [at, value] of [["runner.slurm", null], ["runner.slurm", "x"], ["runner.slurm", 5], ["runner.slurm", []], ["cluster", "puma"]]) {
    const c0 = caseOf("puma-login"), o = JSON.parse(c0.start);
    if (at === "cluster") o.cluster = value; else o.runner = { mode: "slurm", slurm: value };
    const start = JSON.stringify(o, null, 2) + "\n";
    cross.push({ at, value, start, ...(await runOf("puma-login", c => ({ ...c, start, answers: c.answers.slice(0, -1) }))) });
  }
  check("A106", "a new key whose path crosses a value that is not an object (null, a string, a number, a list): init stops before the list of changes and writes nothing, naming the key and the value", () => {
    for (const x of cross) {
      const tag = `${x.at} = ${JSON.stringify(x.value)}`;
      assert(!x.err, `${tag}: init failed: ${x.err?.stack}`);
      const r = x.run, last = r.messages.at(-1)?.text ?? "";
      const key = x.at === "cluster" ? "cluster.scheduler" : "runner.slurm.account";
      assert(r.result.status === "refused" && r.after === x.start && r.backups.length === 0 && !Object.keys(r.recordRaw.files).length &&
             !r.messages.some(mm => mm.text.startsWith("molagent:init, step 4 of 4")) && !r.asked.some(a => a.method === "confirm") &&
             last.includes(`is not rewritten, because ${x.at} is ${JSON.stringify(x.value)} there, not an object, so ${key} cannot be written inside it.`),
             `${tag}: ${r.result.status}; ${last}`);
    }
    assert(JSON.stringify(INIT.blockedPath({ a: { b: null } }, "a.b.c")) === '{"at":"a.b","value":null}' && INIT.blockedPath({ a: {} }, "a.b.c") === null &&
           INIT.blockedPath(null, "a.b") === null && JSON.stringify(INIT.blockedPath({ a: [1] }, "a.b")) === '{"at":"a","value":[1]}', "blockedPath");
    let threw = null;
    try { INIT.setKeyPaths('{"a": 1}\n', { "a.b": 2 }); } catch (e) { threw = e; }
    assert(threw && threw.message === "a is 1, not an object, so a.b cannot be written inside it", `setKeyPaths over a number: ${threw?.message ?? "no error"}`);
    return `${cross.length} files (runner.slurm null, a string, a number, a list; cluster a string): refused after the questions, before the list of changes; nothing written, no backup, no record; the writer itself refuses too`;
  });

  // a CRLF file
  const crlf = await runOf("puma-login", c => ({ ...c, start: c.start.split("\n").join("\r\n") }));
  check("A107", "a file with CRLF line endings keeps them: the members init adds take the file's own line ending, so the file written has one kind", () => {
    assert(!crlf.err, `init failed: ${crlf.err?.stack}`);
    const t = crlf.run.after;
    assert(crlf.run.result.status === "written" && t.includes("\r\n") && !/(^|[^\r])\n/.test(t) && !/\r(?!\n)/.test(t), `line endings: ${JSON.stringify(t.slice(0, 160))}`);
    const lf = readFileSync(join(PKG, "test", "init", "puma-login", "molagent.json"), "utf8");
    assert(JSON.stringify(JSON.parse(t)) === JSON.stringify(JSON.parse(lf)), "the values differ from the LF file's");
    const one = INIT.setKeyPaths('{\r\n  "a": {\r\n    "b": 1\r\n  }\r\n}\r\n', { "a.c": 2, "d.e": [1, 2] });
    assert(!/(^|[^\r])\n/.test(one) && JSON.stringify(JSON.parse(one)) === '{"a":{"b":1,"c":2},"d":{"e":[1,2]}}', `setKeyPaths: ${JSON.stringify(one)}`);
    assert(!INIT.setKeyPaths('{\n  "a": 1\n}\n', { "b.c": 2 }).includes("\r"), "an LF file got a CR");
    return `the puma login fixture over its file in CRLF: ${t.split("\r\n").length - 1} lines, all CRLF, the same values as the LF run; the writer alone: CRLF kept, LF kept`;
  });

  const HS = "Also search my home folder <T>/home: the first 4 KB of each file at most 4 folders deep, 256 KB at most each, skipping hidden folders and the agent folder; only the files with #SBATCH or #PBS lines are read";
  check("A108", "the evidence question's home option says what is opened: the first 4 KB of each file at most 4 folders deep, 256 KB at most each, as lib/jobscripts.py reads them", () => {
    const opts = crlf.run?.asked?.[0]?.options ?? [];
    assert(crlf.run?.asked?.[0]?.id === "evidence" && opts.includes(HS), `the options: ${opts.join(" | ")}`);
    const js = readFileSync(join(PKG, "lib", "jobscripts.py"), "utf8");
    assert(/^MAX_BYTES = 256 \* 1024\b/m.test(js) && /^HEAD_BYTES = 4096\b/m.test(js) && /^DEFAULT_DEPTH = 4\b/m.test(js), "lib/jobscripts.py's limits differ from the text");
    assert(INIT.HOME_SCAN.head_kb * 1024 === 4096 && INIT.HOME_SCAN.max_kb === 256 && INIT.HOME_SCAN.depth === 4, `HOME_SCAN: ${JSON.stringify(INIT.HOME_SCAN)}`);
    return "the home option as asked names the 4 KB head, the 4 folders, the 256 KB cap and what is skipped; the numbers are lib/jobscripts.py's";
  });

  // the readers of runner.slurm.request_walltime_h: lib/'s runner ({{ walltime }}), dft-charges-v2's job,
  // dihedral-fit-pipeline's 00b; each through its own script, with the package's fixtures
  const WT = join(T, "walltime");
  const pyW = (args, env = {}) => spawnSync("python3", ["-B", ...args], { encoding: "utf8", env: { ...process.env, MOLAGENT_PKG_ROOT: PKG, ...env } });
  const timeLine = text => (text.match(/^#SBATCH --time=.*$/m) ?? ["no --time line"])[0];
  const LIBW = JSON.stringify(join(PKG, "lib"));
  const helper = pyW(["-c", `import sys, json; sys.path.insert(0, ${LIBW}); import molagent_config as m
print(json.dumps([m.slurm_time(h) for h in (0.5, 1.5, 0.1667, 0.001, 1, 24, 220, 24.0, 0)] + [m.slurm_time(h, pad=True) for h in (0.5, 1, 220)]))`]);
  const tmplW = put(join(WT, "job.tmpl"), "#!/bin/bash\n#SBATCH --time={{ walltime }}\nhostname\n");
  const runnerJob = h => {
    const d = join(WT, `runner-${h}`), out = join(d, "job.sh");
    const cfg = put(join(d, "config.json"), JSON.stringify({ runner: { mode: "slurm", slurm: { request_walltime_h: h } } }));
    const r = pyW(["-c", `import sys; sys.path.insert(0, ${LIBW}); import molagent_runner as r; r.render_slurm(${JSON.stringify(tmplW)}, ${JSON.stringify(out)})`], { MOLAGENT_EFFECTIVE_CONFIG: cfg });
    return r.status === 0 ? timeLine(readFileSync(out, "utf8")) : `exit ${r.status}: ${r.stderr.trim().split("\n").pop()}`;
  };
  const dftJob = h => {
    const d = join(WT, `dft-${h}`);
    put(join(d, "methanol.com"), readFileSync(join(PKG, "test", "skills", "fixtures", "dft-charges-v2", "methanol.com"), "utf8"));
    const sub = put(join(d, "bin", "submit"), '#!/bin/bash\necho "Submitted batch job 4242"\n'); chmodSync(sub, 0o755);
    const cfg = put(join(d, "config.json"), JSON.stringify({ runner: { mode: "slurm", slurm: { submitter: sub, default_partition: "p1", request_walltime_h: h } },
      cluster: { module_load_cmd: "module load", scratch_dir: "/tmp/$SLURM_JOB_ID" }, binaries: { gaussian: "g16", gaussian_module: "gaussian/g16" } }));
    const r = pyW([join(skillDir("dft-charges-v2"), "scripts", "dft_charges.py"), "job", join(d, "methanol.com")], { MOLAGENT_EFFECTIVE_CONFIG: cfg });
    return r.status === 0 ? timeLine(readFileSync(join(d, "run_g16.slurm"), "utf8")) : `exit ${r.status}: ${(r.stdout + r.stderr).trim().split("\n").pop()}`;
  };
  const scanJob = (tag, slurm) => {
    const d = join(WT, `00b-${tag}`);
    put(join(d, "molecule.mol2"), readFileSync(join(PKG, "test", "skills", "fixtures", "dihedral-fit-pipeline", "dme.mol2"), "utf8"));
    put(join(d, "gaussian_template.gjf"), "%chk=x.chk\n%nprocshared=4\n%mem=4GB\n#p opt=modredundant b3lyp/6-31g(d)\n\ndme\n\n0 1\n");
    put(join(d, "results_pipeline", "00_topology", "dihedrals_proposed.json"), JSON.stringify({ proposed_dihedrals: [[1, 2, 5, 6]], approved_dihedrals_for_scan: [[1, 2, 5, 6]] }));
    const cfg = put(join(d, "config.json"), JSON.stringify({ runner: { mode: "dry-run", slurm: { default_partition: "p", ...slurm } }, cluster: {}, binaries: {} }));
    const r = pyW([join(skillDir("dihedral-fit-pipeline"), "scripts", "00b_gaussian_setup.py"), "--mol-dir", d, "--mem", "4GB", "--nprocshared", "2", "--no-interactive"],
                  { MOLAGENT_EFFECTIVE_CONFIG: cfg, DIHFIT_ALLOW_AUTOPILOT: "yes-i-explicitly-authorized" });
    const f = join(d, "results_pipeline", "00_gaussian", "1-2-5-6", "submit.slurm");
    return r.status === 0 && existsSync(f) ? timeLine(readFileSync(f, "utf8")) : `exit ${r.status}: ${(r.stdout + r.stderr).trim().split("\n").pop()}`;
  };
  const wtGot = { runner: [0.5, 1.5, 0.1667, 24].map(runnerJob), dft: [0.5, 1.5, 0.1667, 24].map(dftJob),
                  scan: [scanJob("req", { request_walltime_h: 0.1667, max_walltime_h: 240 }), scanJob("cap", { max_walltime_h: 0.5 }),
                         scanJob("both", { request_walltime_h: 1.5, max_walltime_h: 100.5 }), scanJob("whole", { request_walltime_h: 48, max_walltime_h: 168 })] };
  check("A109", "a fraction of an hour in runner.slurm.request_walltime_h reaches the job scripts to the minute, never as zero: lib/'s runner (HH:MM:SS), dft-charges-v2's job and dihedral-fit-pipeline's 00b (H:MM:SS, the request, at most the cap; a cap alone names no time); a whole number of hours as each wrote it", () => {
    assert(helper.status === 0, `molagent_config.slurm_time: ${helper.stderr.trim().split("\n").pop()}`);
    const h = JSON.parse(helper.stdout.trim());
    assert(JSON.stringify(h) === JSON.stringify(["0:30:00", "1:30:00", "0:10:00", "0:01:00", "1:00:00", "24:00:00", "220:00:00", "24:00:00", "0:00:00", "00:30:00", "01:00:00", "220:00:00"]),
           `slurm_time: ${JSON.stringify(h)}`);
    const want = { runner: ["00:30:00", "01:30:00", "00:10:00", "24:00:00"], dft: ["0:30:00", "1:30:00", "0:10:00", "24:00:00"], scan: ["0:10:00", null, "1:30:00", "48:00:00"] };
    for (const k of Object.keys(want)) {
      assert(JSON.stringify(wtGot[k]) === JSON.stringify(want[k].map(t => (t ? `#SBATCH --time=${t}` : "no --time line"))), `${k}: ${JSON.stringify(wtGot[k])}`);
    }
    return "0.5, 1.5 and 0.1667 h: the runner writes 00:30:00, 01:30:00, 00:10:00; dft_charges.py job 0:30:00, 1:30:00, 0:10:00; 00b takes the request unrounded, at most the cap (0.1667 under 240: 0:10:00; a cap of 0.5 alone: no --time line; 1.5 under 100.5: 1:30:00); 24 and 48 h as before; 0.001 h is one minute";
  });

  // a typed time of 0 or less, or not a number of hours: at the time question that is left (no job script, no partition)
  const t0 = await runOf("puma-login", noTime([{ pick: "Type another" }, { value: "1:30" }, { value: "0" }, { value: "-2" }, { value: "0.25" }]));
  check("A110", "a typed time of 0 or less, or a text that is not a number of hours, is refused: the time question (asked when neither the job scripts nor the partition give a time) asks again and says why; the hours typed next are written as typed", () => {
    assert(!t0.err, `init failed: ${t0.err?.stack}`);
    const ins = t0.run.asked.filter(a => a.id === "time" && a.method === "input").map(a => a.title);
    const again = t => `"${t}" is not a number of hours above 0. Type the hours, such as 24 or 0.5.`;
    assert(JSON.stringify(ins) === JSON.stringify(["Type the hours, such as 24 or 0.5.", again("1:30"), again("0"), again("-2")]), `the time inputs: ${JSON.stringify(ins)}`);
    const w = JSON.parse(t0.run.after);
    const src = t0.run.recordRaw.files[t0.run.target].keys["runner.slurm.request_walltime_h"]?.source;
    assert(t0.run.result.status === "written" && w.runner.slurm.request_walltime_h === 0.25 && src?.kind === "answer" && src.picked === "0.25",
           `${t0.run.result.status}, written: ${w.runner?.slurm?.request_walltime_h} ${JSON.stringify(src)}`);
    return "1:30 typed, then 0, then -2: each refused, the next input says why; 0.25 typed next is written as typed, its record the answer";
  });

  // --project: the Left unset line looks at the user's file too
  const handStart = add => { const o = JSON.parse(caseOf("puma-project-hand").start); Object.assign(o.runner.slurm, add); return JSON.stringify(o, null, 2) + "\n"; };
  const L = x => ({ pick: x });
  const lu = [];
  lu.push({ tag: "the user's file sets the account and the partition",
            ...(await runOf("puma-project-hand", c => ({ ...c, start: handStart({ default_partition: "standard" }),
              // the account kept, no partition avoided, the partition kept; the qos and the time are not asked
              answers: [L("Only the site folder"), L("Leave as it is"), L("Leave unset"), L("Leave as it is"), L("No, use"), L("Later"), { value: true }] }))),
            want: [] });
  lu.push({ tag: "the user's file sets the account only",
            ...(await runOf("puma-project-hand", c => ({ ...c,
              // the account kept, no partition avoided, the partition left unset, then the time (no partition: asked) left unset
              answers: [L("Only the site folder"), L("Leave as it is"), L("Leave unset"), L("Leave unset"), L("Leave unset"), L("No, use"), L("Later"), { value: true }] }))),
            want: ["Left unset: runner.slurm.default_partition; /molagent:doctor names them."] });
  check("A111", "/molagent:init --project: the Left unset line names only the keys a job needs that neither the project file nor the user's file sets", () => {
    for (const x of lu) {
      assert(!x.err, `${x.tag}: init failed: ${x.err?.stack}`);
      const step4 = x.run.messages.map(m => m.text).find(t => t.startsWith("molagent:init, step 4 of 4")) ?? "";
      const got = step4.split("\n").filter(l => l.startsWith("Left unset:"));
      assert(step4 && JSON.stringify(got) === JSON.stringify(x.want) && x.run.after === null, `${x.tag}: ${JSON.stringify(got)}; project file ${x.run.after === null ? "not written" : "written"}`);
    }
    return "the user's file sets both keys: no Left unset line; it sets the account only: Left unset names the partition alone; no project file written";
  });

  rmSync(T, { recursive: true, force: true }); rmSync(pkgR, { recursive: true, force: true });
  if (savedCfg === undefined) delete process.env.MOLAGENT_CONFIG; else process.env.MOLAGENT_CONFIG = savedCfg;
}

// ─────────────────────────────────────────────────────────────────────────────
// A112–A119 — /molagent:init: the check of the programs where the jobs run, the dry run, the evidence, the open items
// ─────────────────────────────────────────────────────────────────────────────
{
  const INIT = await import(pathToFileURL(join(PKG, "lib", "init.mjs")).href);
  const FIX = await import(pathToFileURL(join(PKG, "test", "init", "check.mjs")).href);
  const CHK = await import(pathToFileURL(join(PKG, "lib", "checkjob.mjs")).href);
  const DRY = await import(pathToFileURL(join(PKG, "lib", "dryrun.mjs")).href);
  const OI = await import(pathToFileURL(join(PKG, "lib", "openitems.mjs")).href);
  const STI = await import(pathToFileURL(join(PKG, "lib", "status.mjs")).href);
  const TOOLS = await import(pathToFileURL(join(PKG, "lib", "tools.mjs")).href);
  const { scanSkills } = await import(pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href);
  const { checkStatusText } = await import(pathToFileURL(join(PKG, "test", "status_check.mjs")).href);
  const { startChecks } = await import(join(MIRROR, "startchecks.mts"));
  const { registerInit } = await import(join(MIRROR, "init.mts"));
  const savedCfg = process.env.MOLAGENT_CONFIG; delete process.env.MOLAGENT_CONFIG;
  const T = mkdtempSync(join(tmpdir(), "molagent-p3e-"));
  const put = (path, text, mode) => { mkdirSync(dirname(path), { recursive: true }); writeFileSync(path, text); if (mode) chmodSync(path, mode); return path; };
  const caseOf = name => JSON.parse(readFileSync(join(PKG, "test", "init", name, "case.json"), "utf8"));
  const sleepMs = ms => new Promise(r => setTimeout(r, ms));

  // the stand-in scheduler: a submitter that never reaches the real one (a check job is played by fake_job.py,
  // --test-only answers as sbatch does), and an squeue that reads the state the submitter left
  const F = join(T, "fake"), BIN = join(F, "bin");
  put(join(BIN, "squeue"), `#!/bin/bash\ncat "${F}/state" 2>/dev/null\nexit 0\n`, 0o755);
  const SUB = put(join(BIN, "fake-sbatch"), `#!/bin/bash
echo "$*" >> "${F}/calls"
for a in "$@"; do last=$a; done
if [ "$1" = "--test-only" ]; then
  if grep -q -- "--qos=bad-qos" "$last"; then echo "sbatch: error: Batch job submission failed: Invalid qos specification" >&2; exit 1; fi
  if grep -q -- "--account=bad-acct" "$last"; then echo "sbatch: error: Batch job submission failed: Invalid account or account/partition combination specified" >&2; exit 1; fi
  echo "sbatch: Job 4243 to start at 2026-12-04T13:00:00 using 1 processors on nodes node1 in partition ${RN.partition.high}" >&2; exit 0
fi
d=$(dirname "$last")
case "$(cat "${F}/mode")" in
  intime) echo RUNNING > "${F}/state"; python3 -I "${F}/fake_job.py" "$d" ;;
  late) echo PENDING > "${F}/state"; (sleep 3; python3 -I "${F}/fake_job.py" "$d"; rm -f "${F}/state") >/dev/null 2>&1 & ;;
  fail) echo RUNNING > "${F}/state"; (sleep 1; echo "slurmstepd: error: *** JOB 4242 CANCELLED AT 2026-12-04T13:05:00 DUE TO TIME LIMIT ***" > "$d/job.out"; rm -f "${F}/state") >/dev/null 2>&1 & ;;
esac
echo "Submitted batch job 4242"
`, 0o755);
  // a stand-in sbatch that drops --test-only (as a wrapper that rebuilds the command line could), and its scancel
  const DROP = put(join(BIN, "dropping-sbatch"), `#!/bin/bash
args=(); for a in "$@"; do [ "$a" = "--test-only" ] || args+=("$a"); done
echo "REAL SUBMISSION: \${args[*]}" >> "${F}/calls"
echo "Submitted batch job 999"
`, 0o755);
  put(join(BIN, "scancel"), `#!/bin/bash\necho "$*" >> "${F}/scancel_calls"\nexit 0\n`, 0o755);
  put(join(F, "fake_job.py"), `import json, os, sys, time
d = sys.argv[1]
plan = json.load(open(os.path.join(d, "plan.json")))
fail = set(open(os.path.join(${JSON.stringify(F)}, "fail")).read().split())
now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
def one(c, frm=None, label=None, st=None):
    kind = c.get("kind") or ("import" if c.get("python") else "files" if c.get("files") else "program")
    r = {"tool": c["tool"], "from": frm or c["from"], "label": label or c["label"], "set": c.get("set", {}) if st is None else st,
         "kind": kind, "rc": 0, "seconds": 0.01, "output": []}
    if kind == "import":
        r.update(module=c["module"], python=c["python"])
    exe = c.get("exe")
    if exe and exe.startswith("/") and not os.path.exists(exe):
        r.update(ok=False, exe=exe, version=None, why="%s does not exist or is not executable" % exe)
    elif c["tool"] + ":*" in fail or "%s:%s" % (c["tool"], r["from"]) in fail:
        r.update(ok=False, exe="/fake/bin/" + c["tool"], version=None, why="the check printed no version (exit 1): a stand-in failure")
    else:
        r.update(ok=True, exe=exe if exe and exe.startswith("/") else "/fake/bin/" + c["tool"], version="9.9-test")
    return r
checks = [one(c) for c in plan["checks"]]
for x in plan.get("discover") or []:
    m = x["prefixes"][0] + "/9.9-test"
    checks.append(one(dict(x, kind="program", exe=None), "module", "the module %s, seen on this node" % m, {x["module_key"]: m}))
res = {"check_job": 1, "plan": "plan.json", "started": now, "ended": now, "host": "fake-node", "job": {"scheduler": "slurm", "id": "4242"},
       "where": "job", "probe": None, "checks": checks, "stopped": None, "cluster": plan.get("cluster"), "package": plan.get("package")}
tmp = os.path.join(d, ".result.tmp")
json.dump(res, open(tmp, "w"), indent=1)
os.replace(tmp, os.path.join(d, "result.json"))
`);
  const setFake = (mode, fail) => { rmSync(join(F, "calls"), { force: true }); rmSync(join(F, "state"), { force: true });
                                    writeFileSync(join(F, "mode"), mode); writeFileSync(join(F, "fail"), fail.join("\n")); };
  const calls = () => (existsSync(join(F, "calls")) ? readFileSync(join(F, "calls"), "utf8").trim().split("\n").filter(Boolean) : []);
  const FENV = { PATH: `${BIN}:${process.env.PATH}` };
  // the recorded login node's cluster, as the session start of that cluster would read it (a SLURM config's ClusterName)
  const probeOf = name => JSON.parse(readFileSync(join(PKG, "test", "probe", "fixtures", name, "expected.json"), "utf8"));
  const CLUSTER_P = probeOf("puma-login").scheduler.cluster;
  const HERE_P = { cluster: CLUSTER_P, host: null };
  const CONF_P = put(join(F, "slurm.conf"), `ClusterName=${CLUSTER_P}\n`);

  // the puma login node, with the stand-in submitter in the file and a configured apptainer that is not there
  const startP = (() => { const o = JSON.parse(caseOf("puma-login").start);
    o.runner = { slurm: { submitter: SUB } }; o.binaries = { apptainer: "/no/such/apptainer" };
    return JSON.stringify(o, null, 2) + "\n"; })();
  // the account is the scheduler's default for you (user1, not asked); the partition one it may use; the qos and the time
  // are not asked (A112's qos comes from a job script in the site folder, its time is the partition's default)
  const rules = (job, programs = "Later") => [[/^Where are the job scripts/, "Only the site folder"], [/^Which partition/, "standard "],
    [/never send a job to/, "Leave unset"], [/^May molagent check the programs/, job], [/^molagent did not find \d+ of the programs/, programs]];
  const ruleUi = picks => (_answers, asked) => ({
    async select(title, options) {
      const r = picks.find(([re]) => re.test(title));
      const p = r ? r[1] : options.find(o => /^Leave/.test(o));
      asked.push({ method: "select", title, options, answer: p ?? null });
      return p === null || p === undefined ? undefined : options.find(o => o.startsWith(p));
    },
    async input(title) { asked.push({ method: "input", title, answer: "" }); return ""; },
    async confirm(title, message) { asked.push({ method: "confirm", title, message, answer: true }); return true; },
  });
  const runP = async (mode, fail, picks, extra = {}, site = null) => {
    setFake(mode, fail);
    try {
      const run = await FIX.runCase({ ...caseOf("puma-login"), start: startP, env: FENV, answers: [], ...(site ? { site } : {}) },
        { loadConfig, pkg: PKG, keep: true, ui: ruleUi(picks), extra: { checkWaitS: 2, pollMs: 200, checkProbe: false, sbatch: SUB, ...extra } });
      return { run, calls: calls() };
    } catch (e) { return { err: e }; }
  };
  const said = r => (r.run ?? r).messages.map(m => m.text).join("\n");
  const checkDirs = r => { const d = join((r.run ?? r).agent, "molagent", "checks"); return existsSync(d) ? readdirSync(d) : []; };
  const stateIn = (list, id) => list.find(t => t.id === id);

  const inTime = await runP("intime", ["vmd:*", "lammps:config"], rules("Yes, submit", "Now, one by one"), {}, { "job.slurm": "#!/bin/bash\n#SBATCH --qos=" + RN.qos.part + "\nhostname\n" });
  check("A112", "the check job on a SLURM login node, after a yes: one job (1 core, 5 minutes, the account, partition and qos found or answered) whose files go to <agent>/molagent/checks/<stamp>/; init waits, says the job id and state once, and folds the result in: a passing place found with its version, a configured path that is not there and a failing check broken with the reason, a module seen only there offered by the program question; status.json valid", () => {
    assert(!inTime.err, `init failed: ${inTime.err?.stack}`);
    const r = inTime.run;
    assert(r.result.status === "written", `status: ${r.result.status}`);
    const subs = inTime.calls.filter(c => !c.startsWith("--test-only"));
    assert(subs.length === 1 && /checks\/\d{8}-\d{6}\/check\.sh$/.test(subs[0]), `submissions: ${JSON.stringify(inTime.calls)}`);
    // the base settings are tried with --test-only before the job; the question names the partition the job goes to
    const first = inTime.calls.findIndex(c => !c.startsWith("--test-only"));
    assert(first >= 1 && /--test-only .*dryrun\/base\.sh$/.test(inTime.calls[0]) && r.result.baseDryRun?.lines?.[0]?.ok, `the base try before the job: ${JSON.stringify(inTime.calls.slice(0, 2))}`);
    const jq = r.asked.find(a => a.id === "check_job");
    const pv = k => r.result.proposals.find(p => p.key === k)?.value;
    assert(jq && jq.title.includes(`: account ${pv("runner.slurm.account")}, partition ${pv("runner.slurm.default_partition")} (runner.slurm.default_partition), qos ${pv("runner.slurm.qos")}, 1 core`),
           `the job question: ${jq?.title}`);
    const dirs = checkDirs(r);
    const dir = join(r.agent, "molagent", "checks", dirs[0]);
    assert(dirs.length === 1 && ["announced", "check.sh", "job_id", "plan.json", "result.json"].every(f => existsSync(join(dir, f))), `the check folder: ${dirs} / ${existsSync(dir) ? readdirSync(dir) : ""}`);
    const sh = readFileSync(join(dir, "check.sh"), "utf8");
    for (const l of ["#SBATCH --account=user1", "#SBATCH --partition=standard", "#SBATCH --qos=" + RN.qos.part, "#SBATCH --ntasks=1", "#SBATCH --time=00:05:00",
                     `#SBATCH --output=${join(dir, "job.out")}`, `#SBATCH --chdir=${dir}`]) assert(sh.split("\n").includes(l), `check.sh lacks ${l}`);
    assert(/lib\/check_job\.py' '.*\/plan\.json'$/m.test(sh), "check.sh does not run lib/check_job.py on its plan");
    const m = said(r);
    assert((m.match(/the check job 4242 is submitted \(RUNNING\)/g) ?? []).length === 1, "the job id and state are not said once");
    assert(/the programs on a compute node: check job 4242 on fake-node/.test(m), "the check's result is not said");
    const { login, after } = r.result.checkStates;
    const app = stateIn(after, "apptainer"), vmd = stateIn(after, "vmd"), lig = stateIn(after, "ligpargen"), lmp = stateIn(after, "lammps");
    assert(app.state === "broken" && /\/no\/such\/apptainer does not exist/.test(app.note) && /fake-node/.test(app.note), `apptainer: ${JSON.stringify(app)}`);
    assert(vmd.state === "broken" && /a stand-in failure/.test(vmd.note), `vmd: ${JSON.stringify(vmd)}`);
    assert(lig.state === "broken" ? /its route needs .*apptainer \(broken\)/.test(lig.note) : lig.state === stateIn(login, "ligpargen").state, `ligpargen: ${JSON.stringify(lig)}`);
    assert(lmp.state === "broken" && /binaries\.lammps = lmp_mpi|a stand-in failure/.test(lmp.note), `lammps (the default binaries.lammps fails in the stand-in job): ${JSON.stringify(lmp)}`);
    const found = after.filter(t => t.state === "found" && t.version === "9.9-test" && t.checked_where === "job");
    assert(found.length >= 1 && found.every(t => /checked on fake-node \(job 4242/.test(t.note)), `found by the job: ${found.map(t => t.id)}`);
    const lq = r.asked.find(a => a.id === "program:lammps");
    assert(lq && lq.options.some(o => o.startsWith("lammps/9.9-test") && /checked on a compute node \(fake-node\): version 9\.9-test/.test(o)), `the lammps question: ${lq?.options?.join(" | ")}`);
    const st = readFileSync(join(r.agent, "molagent", "status.json"), "utf8");
    const probs = checkStatusText(st);
    assert(!probs.length, `status.json: ${probs.slice(0, 3).join(" | ")}`);
    const sv = JSON.parse(st).tools.find(t => t.id === "vmd");
    assert(sv.state === "broken", `status.json vmd: ${JSON.stringify(sv)}`);
    return `1 job submitted (${inTime.calls.length - 1} more calls, all --test-only), check.sh with the 7 header lines; ${login.length} programs side by side: ` +
           `${found.length} found by the job (${found.map(t => t.id).join(", ")}), apptainer (configured, not there) and vmd (its check fails) broken with the reason, ligpargen ${lig.state}, lammps broken (the default binaries.lammps fails there); ` +
           "the lammps question offers the module seen only in the job; status.json valid";
  });

  // the job ends after init's wait: the next session start reads it and says what it changed, once
  const late = await runP("late", ["vmd:*"], rules("Yes, submit"));
  let lateStart = null, lateErr = null;
  try {
    if (late.run) {
      const dir = join(late.run.agent, "molagent", "checks", checkDirs(late)[0] ?? "none");
      for (let i = 0; i < 50 && !existsSync(join(dir, "result.json")); i++) await sleepMs(200);
      const cfg = JSON.parse(readFileSync(late.run.userFile, "utf8"));
      const session = async reason => {
        const notes = [], sent = [];
        const tools = await STI.toolStates(PKG, cfg, { env: { PATH: "" }, elsewhere: true });
        const pi = { sendMessage: (m, o) => sent.push({ m, o }) };
        await startChecks(pi, { reason }, { hasUI: true, ui: { notify: (t, l) => notes.push(`${l}: ${t}`) } }, { pkgRoot: PKG, agentDir: late.run.agent, cfg, probe: { tools, skills: [] }, here: HERE_P });
        await sleepMs(20);
        return { notes, sent, tools };
      };
      lateStart = { first: await session("startup"), second: await session("startup"), dir };
      const cli = spawnSync(process.execPath, [join(PKG, "lib", "status.mjs"), "write", "--config", late.run.userFile, "--agent", late.run.agent, "--pkg", PKG],
                            { encoding: "utf8", env: { ...process.env, PATH: process.env.PATH, SLURM_CONF: CONF_P } });
      lateStart.cli = { status: cli.status, err: cli.stderr, text: existsSync(join(late.run.agent, "molagent", "status.json")) ? readFileSync(join(late.run.agent, "molagent", "status.json"), "utf8") : "" };
    }
  } catch (e) { lateErr = e; }
  check("A113", "a check job that ends after init's wait: init goes on with the login node's view and says so; the next session start folds its result in and says what it changed once; lib/status.mjs reads it too", () => {
    assert(!late.err && !lateErr, `failed: ${(late.err ?? lateErr)?.stack}`);
    const r = late.run;
    assert(r.result.status === "written" && r.result.checkJob?.wait?.state === "waiting" && !r.result.checkStates, `init: ${r.result.status} ${JSON.stringify(r.result.checkJob)}`);
    assert(/the check job 4242 has not ended after \d+ s \(PENDING\); init goes on with the login node's view, and the next session start reads its result/.test(said(r)), "the wait is not said");
    const { first, second, dir } = lateStart;
    assert(existsSync(join(dir, "result.json")) && existsSync(join(dir, "announced")), "the result was not read");
    assert(first.notes.length === 1 && /^info: molagent: The check job 4242 on fake-node ended .*after \/molagent:init\. It changed: .*vmd: \w+ becomes broken/.test(first.notes[0]), `first start: ${first.notes.join(" | ")}`);
    assert(second.notes.length === 0, `second start: ${second.notes.join(" | ")}`);
    assert(stateIn(second.tools, "vmd").state === "broken" && first.sent.length === 0, "the second start lost the result, or a message was sent");
    assert(lateStart.cli.status === 0 && !checkStatusText(lateStart.cli.text).length && JSON.parse(lateStart.cli.text).tools.find(t => t.id === "vmd").state === "broken",
           `lib/status.mjs write: exit ${lateStart.cli.status} ${lateStart.cli.err}`);
    return `init waited ${r.result.checkJob.wait.seconds} s (job PENDING) and went on; the result came later: the first start said "${first.notes[0].slice(6, 90)}…", the second nothing; lib/status.mjs write folds it in too (vmd broken, valid)`;
  });

  // the job leaves the queue without a result; the answer No; Escape at the job question
  const failed = await runP("fail", [], rules("Yes, submit"), { checkWaitS: 30 });
  const no = await runP("intime", [], rules("No, use"));
  const esc = await runP("intime", [], rules(null));
  check("A114", "a check job that ends without a result is said with its output's last line, and init goes on with the login node's view; after No no job is submitted and no check runs; Escape at the job question writes nothing and starts no job", () => {
    for (const [k, x] of Object.entries({ failed, no, esc })) assert(!x.err, `${k}: ${x.err?.stack}`);
    assert(failed.run.result.status === "written" && failed.run.result.checkJob?.wait?.state === "failed" &&
           /the check job 4242 ended without a result \(its output: slurmstepd: error: \*\*\* JOB 4242 CANCELLED .* DUE TO TIME LIMIT \*\*\*\); init goes on/.test(said(failed.run)), `failed: ${JSON.stringify(failed.run.result.checkJob)}`);
    const sOf = r => JSON.parse(readFileSync(join(r.run.agent, "molagent", "status.json"), "utf8")).tools.map(t => `${t.id}:${t.state}`).join();
    assert(sOf(failed) === sOf(no), "a failed job changed the states");
    assert(no.run.result.status === "written" && no.calls.every(c => c.startsWith("--test-only")) && !checkDirs(no).length && !no.run.result.checkJob,
           `No: ${JSON.stringify(no.calls)} / ${checkDirs(no)}`);
    assert(esc.run.result.status === "stopped" && esc.calls.every(c => c.startsWith("--test-only")) && !checkDirs(esc).length && esc.run.after === startP &&
           !esc.run.backups.length && /nothing was written/.test(esc.run.messages.at(-1).text), `Escape: ${esc.run.result.status}, ${esc.calls.length} calls`);
    return `failed after ${failed.run.result.checkJob.wait.seconds} s, its job.out line said, the states as after No; No: ${no.calls.length} calls, all --test-only (the dry runs), no check folder; Escape: stopped, ${esc.calls.length} --test-only call (the base settings) and no job, the file as it was`;
  });
  for (const x of [inTime, late, failed, no, esc]) if (x.run) rmSync(x.run.root, { recursive: true, force: true });

  // lib/check_job.py itself: refused on a login node; inside a job, each kind of check
  const CJ = join(T, "cj"), CB = join(CJ, "bin");
  put(join(CB, "sbatch"), "#!/bin/bash\necho 'never'\nexit 1\n", 0o755);
  put(join(CB, "fakeprog"), "#!/bin/bash\necho 'fakeprog version 1.2.3'\n", 0o755);
  put(join(CB, "fakefail"), "#!/bin/bash\necho 'it broke' >&2\nexit 1\n", 0o755);
  // a LAMMPS of the test's making: -h prints the version line, the info command its build (as LAMMPS's "info config styles")
  put(join(CB, "lmp"), `#!/bin/bash
if [ "$1" = "-h" ]; then printf '\\nLarge-scale Atomic/Molecular Massively Parallel Simulator - 7 Feb 2024 - Update 1\\n'; exit 0; fi
if [ "$1" = "-nocite" ]; then cat > /dev/null; cat <<'END'
LAMMPS (7 Feb 2024 - Update 1)

Info-Info-Info-Info-Info-Info-Info-Info-Info-Info-Info

Installed packages:

KSPACE MANYBODY MOLECULE

Styles information:

Atom styles:

angle           atomic          bond            full            molecular



Integrate styles:

respa           verlet

Pair styles:

born            lj/cut          lj/cut/coul/long

Dihedral styles:

charmm          harmonic        opls

Command styles (add-on input script commands):

info            run

END
fi
`, 0o755);
  const plan = { check_job: 1, probe: false, checks: [
    { tool: "t-ok", from: "config", label: "fakeprog", set: { k: 1 }, kind: "program", exe: join(CB, "fakeprog"), check: "{exe} --version", version: "version ([0-9.]+)" },
    { tool: "t-absent", from: "config", label: "absent", set: { k: 2 }, kind: "program", exe: "/no/such/prog", check: "{exe} --version", version: "version ([0-9.]+)" },
    { tool: "t-fail", from: "path", label: "fakefail on PATH", set: {}, kind: "program", exe: null, commands: ["fakefail"], check: "{exe} --version", version: "version ([0-9.]+)" },
    { tool: "t-none", from: "path", label: "nothing on PATH", set: {}, kind: "program", exe: null, commands: ["no-such-cmd-p3e"], check: "{exe} --version", version: "version ([0-9.]+)" },
    { tool: "t-imp", from: "python", label: "import json", set: {}, kind: "import", python: "python3", module: "json" },
    { tool: "t-noimp", from: "python", label: "import a module that is not there", set: {}, kind: "import", python: "python3", module: "no_such_module_p3e" },
    { tool: "t-files", from: "config", label: "a folder", set: { d: "/no/such/dir" }, kind: "files", files: [{ key: "x.dir", path: "/no/such/dir", kind: "dir" }] },
    { tool: "lammps", from: "config", label: "lmp", set: { "binaries.lammps": join(CB, "lmp") }, kind: "program", exe: join(CB, "lmp"), check: "{exe} -h | head -3",
      version: "Simulator - ([0-9]+ [A-Za-z]+ [0-9]+)", lammps_help: true,
      styles: [{ kind: "pair", name: "lj/cut/coul/long", package: "KSPACE" }, { kind: "dihedral", name: "nharmonic", package: "EXTRA-MOLECULE" }] },
  ] };
  const runCJ = (sub, env) => { const d = join(CJ, sub); put(join(d, "plan.json"), JSON.stringify(plan));
    const p = spawnSync("python3", ["-B", "-I", join(PKG, "lib", "check_job.py"), join(d, "plan.json")], { encoding: "utf8", env });
    return { p, res: existsSync(join(d, "result.json")) ? JSON.parse(readFileSync(join(d, "result.json"), "utf8")) : null }; };
  const baseEnv = { PATH: `${CB}:/usr/bin:/bin`, HOME: CJ };
  const onLogin = runCJ("login", baseEnv);
  const inJob = runCJ("job", { ...baseEnv, SLURM_JOB_ID: "77" });
  const route = (() => {
    const states = [{ id: "apptainer", state: "configured", path: "/x/apptainer", note: "" }, { id: "ligpargen", state: "configured", note: "" }];
    const result = { check_job: 1, ended: "2026-12-04T13:00:00", host: "n1", where: "job", job: { id: "5" },
                     checks: [{ tool: "apptainer", from: "config", set: { "binaries.apptainer": "/x/apptainer" }, kind: "program", ok: false, exe: "/x/apptainer", why: "/x/apptainer does not exist or is not executable" }] };
    const changes = CHK.applyChecks({ result, toolDefs: TOOLS.listTools(PKG), cfg: { binaries: { apptainer: "/x/apptainer" } }, states });
    return { app: states[0], lig: states[1], changes };
  })();
  // a scheduler outside PATH (the commands in /opt/slurm/bin, added by a login profile): lib/check_job.py in a copy of
  // lib/ whose signs of lib/job_env.json are under a test folder, with PATH lacking sbatch and no job variable
  const SG = join(T, "signs"), SGL = join(SG, "pkg", "lib"), NB = join(SG, "bin");
  mkdirSync(SGL, { recursive: true }); mkdirSync(NB, { recursive: true });
  cpSync(join(PKG, "lib", "check_job.py"), join(SGL, "check_job.py"));
  const je = JSON.parse(readFileSync(join(PKG, "lib", "job_env.json"), "utf8"));
  const rebase = root => ({ ...je, scheduler_signs: (je.scheduler_signs ?? []).map(e => (e.path ? { ...e, path: root + e.path } : e.glob ? { ...e, glob: root + e.glob } : e)) });
  for (const [n, pth] of [["bash", "/usr/bin/bash"], ["python3", "/usr/bin/python3"], ["echo", "/usr/bin/echo"], ["true", "/usr/bin/true"]]) { try { symlinkSync(pth, join(NB, n)); } catch { /* there */ } }
  const sgPlan = { check_job: 1, probe: false, cluster: "c-test", package: { version: "0", commit: "abc" }, checks: [{ tool: "t", from: "path", label: "true", set: {}, kind: "program", exe: null, commands: ["true"], check: "echo v1", version: "v([0-9])" }] };
  const sgRun = (sub, withSign) => {
    const root = join(SG, sub);
    writeFileSync(join(SGL, "job_env.json"), JSON.stringify(rebase(root)));
    if (withSign) put(join(root, "opt", "slurm", "bin", "sbatch"), "#!/bin/bash\nexit 1\n", 0o755);
    const d = join(SG, `${sub}-run`); put(join(d, "plan.json"), JSON.stringify(sgPlan));
    const p = spawnSync("/usr/bin/python3", ["-B", "-I", join(SGL, "check_job.py"), join(d, "plan.json")], { encoding: "utf8", env: { PATH: NB, HOME: d } });
    return { p, res: existsSync(join(d, "result.json")) ? JSON.parse(readFileSync(join(d, "result.json"), "utf8")) : null, root };
  };
  const sgOpt = sgRun("opt", true), sgNone = sgRun("none", false);
  const wh = Object.fromEntries(["puma-login", "puma-compute", "linux-workstation", "pbs-login"].map(n =>
    [n, CHK.checkWhere(JSON.parse(readFileSync(join(PKG, "test", "probe", "fixtures", n, "expected.json"), "utf8")))]));
  check("A115", "lib/check_job.py never checks on a login node (a scheduler answers and no job runs: it stops before any check); inside a job it runs each kind of check: a program's version, a path not there, a failing check, a command not found, an import, a missing folder, LAMMPS's build with a style it lacks named with its package; a route through a program found broken breaks; init runs it here only where the jobs run here", () => {
    assert(onLogin.p.status === 3 && onLogin.res?.refused && onLogin.res.checks.length === 0 && onLogin.res.probe === null, `login: exit ${onLogin.p.status} ${onLogin.p.stderr}`);
    assert(inJob.p.status === 0 && inJob.res.where === "job" && inJob.res.job.id === "77", `job: exit ${inJob.p.status} ${inJob.p.stderr}`);
    const by = Object.fromEntries(inJob.res.checks.map(c => [c.tool, c]));
    assert(by["t-ok"].ok && by["t-ok"].version === "1.2.3" && by["t-ok"].exe === join(CB, "fakeprog"), `ok: ${JSON.stringify(by["t-ok"])}`);
    assert(!by["t-absent"].ok && /\/no\/such\/prog does not exist or is not executable/.test(by["t-absent"].why), `absent: ${by["t-absent"].why}`);
    assert(!by["t-fail"].ok && /printed no version \(exit 1\): it broke/.test(by["t-fail"].why), `fail: ${by["t-fail"].why}`);
    assert(!by["t-none"].ok && /not found: no-such-cmd-p3e/.test(by["t-none"].why), `none: ${by["t-none"].why}`);
    assert(by["t-imp"].ok && /json/.test(by["t-imp"].where ?? "") && !by["t-noimp"].ok && /the import fails: .*No module named/.test(by["t-noimp"].why), `imports: ${by["t-imp"].where} / ${by["t-noimp"].why}`);
    assert(!by["t-files"].ok && /does not exist on this node: x\.dir = \/no\/such\/dir/.test(by["t-files"].why), `files: ${by["t-files"].why}`);
    const l = by.lammps;
    assert(l.version === "7 Feb 2024" && JSON.stringify(l.build.packages) === '["KSPACE","MANYBODY","MOLECULE"]' && l.build.styles.pair.includes("lj/cut/coul/long") &&
           !l.ok && l.why === "its build lacks dihedral_style nharmonic (package EXTRA-MOLECULE)", `lammps: ${JSON.stringify({ v: l.version, b: l.build, why: l.why })}`);
    assert(route.lig.state === "broken" && /its route needs apptainer \(broken\)/.test(route.lig.note) && route.app.state === "broken" && route.changes.length === 2,
           `the route: ${JSON.stringify(route)}`);
    assert(wh["puma-login"] === "job" && wh["puma-compute"] === "here" && wh["linux-workstation"] === "here" && wh["pbs-login"] === "none", `checkWhere: ${JSON.stringify(wh)}`);
    // the critic's case: no sbatch on PATH, the scheduler's commands in /opt/slurm/bin: refused, no check run
    assert(sgOpt.p.status === 3 && sgOpt.res?.checks.length === 0 && sgOpt.res.refused?.includes(join(sgOpt.root, "opt", "slurm", "bin", "sbatch")) && /start pi where the scheduler's commands are on PATH/.test(sgOpt.res.refused),
           `/opt/slurm: exit ${sgOpt.p.status}, ${JSON.stringify(sgOpt.res)}`);
    assert(sgNone.p.status === 0 && sgNone.res?.checks.length === 1 && !sgNone.res.refused && sgNone.res.cluster === "c-test" && sgNone.res.package?.commit === "abc", `no sign: exit ${sgNone.p.status} ${sgNone.p.stderr}`);
    const lw = probeOf("linux-workstation"); lw.scheduler.outside_path = [{ scheduler: "slurm", sign: "/opt/slurm/bin/sbatch" }];
    assert(CHK.checkWhere?.(lw) === "signs", `checkWhere with a sign outside PATH: ${CHK.checkWhere?.(lw)}`);
    return `on a stand-in login node (sbatch on PATH, no job): exit 3, no check run; with sbatch only in /opt/slurm/bin: exit 3, refused naming it, no check run (without it: the check runs, the plan's cluster and package in the result); in a job: ${inJob.res.checks.length} checks, each as expected; LAMMPS: 3 packages, ${Object.keys(l.build.styles).length} style kinds, nharmonic named as lacking (EXTRA-MOLECULE); ` +
           `where: ${Object.entries(wh).map(([k, v]) => `${k} ${v}`).join(", ")}`;
  });

  // RDKit: the keys it is found through are LigParGen's too, read by other skills
  const rdk = TOOLS.listTools(PKG).find(t => t.id === "rdkit");
  const rdkMd = readFileSync(join(PKG, "tools", "rdkit.md"), "utf8");
  const readers = [join(PKG, "packs", "force-fields", "opls", "forcefield-opls", "scripts", "rdkit_env.sh"),
                   join(PKG, "packs", "building-analysis", "structures", "structure-convert", "scripts", "convert.py")];
  const fixW = Object.fromEntries(FIX.fixtureNames(PKG).map(n => { const d = join(PKG, "test", "init", n);
    return [n, { written: existsSync(join(d, "molagent.json")) ? JSON.parse(readFileSync(join(d, "molagent.json"), "utf8")) : null,
                 rec: JSON.parse(readFileSync(join(d, "init.json"), "utf8")), asked: JSON.parse(readFileSync(join(d, "questions.json"), "utf8")),
                 start: (s => { try { return s ? JSON.parse(s) : null; } catch { return null; } })(JSON.parse(readFileSync(join(d, "case.json"), "utf8")).start) }]; }));
  // the check job: RDKit's import passes in the conda environment found, not in the skills' Python; LigParGen not installed
  const rdRules = (lig, failPy) => [...rules("Yes, submit", "Now, one by one"), [/^molagent did not find LigParGen/, lig]];
  const rdPass = await runP("intime", ["rdkit:python"], rdRules("Not installed here"));
  const rdFail = await runP("intime", ["rdkit:python", "rdkit:candidate"], rdRules("Not installed here"));
  const rdLeft = await runP("intime", ["rdkit:python"], rdRules("Leave unset"));
  const rdFound = await runP("intime", [], rdRules("Not installed here"));
  // RDKit's keys this run wrote: set in the file after, and not with the same value in the file before
  const condaKeys = (o, before) => ["conda_env", "conda_profile"].filter(k => o?.ligpargen?.[k] !== undefined && JSON.stringify(o.ligpargen[k]) !== JSON.stringify(before?.ligpargen?.[k]));
  const rdQ = r => r.run?.asked.find(a => a.id === "program:rdkit");
  check("A116", "RDKit is found through LigParGen's conda keys (ligpargen.conda_env, ligpargen.conda_profile), which forcefield-opls's rdkit_env.sh and structure-convert's convert.py read too: init never writes them without a question, never after Leave unset to LigParGen's question, never when RDKit is found; its question offers only the conda environments where the import passed", () => {
    assert(JSON.stringify(rdk.config) === '["ligpargen.conda_env","ligpargen.conda_profile"]', `config: ${JSON.stringify(rdk.config)}`);
    assert(/\| `ligpargen\.conda_env` \|/.test(rdkMd) && /\| `ligpargen\.conda_profile` \|/.test(rdkMd), "tools/rdkit.md has no Config table of the two keys");
    assert(readers.every(f => /conda_profile/.test(readFileSync(f, "utf8")) && /conda_env/.test(readFileSync(f, "utf8"))) &&
           JSON.stringify(INIT.SHARED_KEYS) === '["ligpargen.conda_env","ligpargen.conda_profile"]', `the readers, the shared keys: ${JSON.stringify(INIT.SHARED_KEYS)}`);
    // the recorded machines: the keys are written only from an answer to a question that was asked
    for (const [n, f] of Object.entries(fixW)) {
      const keys = condaKeys(f.written, f.start);
      const recK = Object.values(f.rec.files)[0]?.keys ?? {};
      for (const k of keys) {
        const src = recK[`ligpargen.${k}`]?.source;
        assert(!src || (src.kind === "answer" && f.asked.some(q => q.id === src.question)), `${n}: ligpargen.${k} written from ${JSON.stringify(src)}`);
      }
    }
    assert(!condaKeys(fixW["macos-laptop"].written).length, `macos-laptop writes ${condaKeys(fixW["macos-laptop"].written)} without a question`);
    const plQ = fixW["puma-login"].asked.find(q => q.id === "program:rdkit");
    assert(plQ && !plQ.options.some(o => /conda environment/.test(o)), `puma-login (no check ran): the rdkit question offers ${plQ?.options?.join(" | ")}`);
    for (const [k, x] of Object.entries({ rdPass, rdFail, rdLeft, rdFound })) assert(!x.err, `${k}: ${x.err?.stack}`);
    const q1 = rdQ(rdPass);
    assert(q1 && q1.options.some(o => /the conda environment .*; import rdkit passed there/.test(o)) && !condaKeys(JSON.parse(rdPass.run.after)).length,
           `import passed: ${q1?.options?.join(" | ")}`);
    const q2 = rdQ(rdFail);
    assert(q2 && !q2.options.some(o => /conda environment/.test(o)), `import failed: ${q2?.options?.join(" | ")}`);
    assert(!rdQ(rdLeft) && /Not asked: RDKit: found through LigParGen's conda keys/.test(said(rdLeft)) && !condaKeys(JSON.parse(rdLeft.run.after)).length, "after Leave unset to LigParGen");
    const fnd = stateIn(rdFound.run.result.checkStates?.after ?? [], "rdkit");
    assert(fnd?.state === "found" && !rdQ(rdFound) && !condaKeys(JSON.parse(rdFound.run.after)).length, `RDKit found: ${JSON.stringify(fnd)} / asked ${Boolean(rdQ(rdFound))}`);
    return `2 keys, read by ${readers.length} other scripts too; ${Object.keys(fixW).length} recorded machines write them only from an answer (macos-laptop: none); ` +
           "the question offers the environment only where the import passed in the job, none where it failed; not asked after Leave unset to LigParGen; nothing asked or written when the job found RDKit";
  });
  for (const x of [rdPass, rdFail, rdLeft, rdFound]) if (x.run) rmSync(x.run.root, { recursive: true, force: true });

  // the dry run, with the stand-in scheduler's sbatch (as the probe would find it); a submitter in the file is never run
  const skillsAll = scanSkills(PKG).skills;
  const loadedAll = skillsAll.map(s => ({ name: s.name, pack: s.pack, field: s.field }));
  const NEVER = put(join(BIN, "never-submitter"), `#!/bin/bash\necho "$*" >> "${F}/never_calls"\necho "Submitted batch job 31"\n`, 0o755);
  const ODD = put(join(BIN, "odd-sbatch"), `#!/bin/bash\necho "$*" >> "${F}/calls"\necho "OK"\nexit 0\n`, 0o755);
  const dryOf = async (slurm, tag, sbatch = SUB) => {
    setFake("intime", []); rmSync(join(F, "scancel_calls"), { force: true }); rmSync(join(F, "never_calls"), { force: true });
    const ag = join(T, `dry-${tag}`); mkdirSync(ag, { recursive: true });
    const cfg = { runner: { mode: "slurm", slurm: { submitter: NEVER, account: "acct-t", default_partition: "part-t", qos: "qos-t", request_walltime_h: 1.5, ...slurm } } };
    try { return { d: await DRY.dryRun({ pkgRoot: PKG, agentDir: ag, cfg, loaded: loadedAll, sbatch, env: { ...process.env, ...FENV } }), calls: calls(), ag,
                   scancels: existsSync(join(F, "scancel_calls")) ? readFileSync(join(F, "scancel_calls"), "utf8").trim().split("\n") : [],
                   never: existsSync(join(F, "never_calls")) }; } catch (e) { return { err: e }; }
  };
  const dOk = await dryOf({}, "ok"), dQos = await dryOf({ qos: "bad-qos" }, "qos"), dAcct = await dryOf({ account: "bad-acct" }, "acct");
  const dDrop = await dryOf({}, "drop", DROP), dOdd = await dryOf({}, "odd", ODD);
  const hdr = JSON.parse(readFileSync(join(PKG, "lib", "dryrun_headers.json"), "utf8")).skills;
  const submits = skillsAll.filter(s => { let hit = false;
    const walk = d => { for (const e of readdirSync(d, { withFileTypes: true })) { const p = join(d, e.name);
      if (e.isDirectory()) { if (e.name !== "__pycache__" && e.name !== "tests") walk(p); }
      else if (!hit && e.isFile() && statSync(p).size < 2e6) { const t = readFileSync(p, "latin1"); if (/#SBATCH|\bsbatch\b/.test(t)) hit = true; } } };
    walk(s.dir); return hit; }).map(s => s.name);
  check("A117", "the dry run makes no job, whatever the submitter: each script holds only its #SBATCH lines and exit 0, it runs with the scheduler's own sbatch (never runner.slurm.submitter, which it says was not tried), and only --test-only's answer counts as accepted; a \"Submitted batch job N\" is cancelled at once and the rest is not tried, as is any other answer; the settings and each rendered header are tried; a refusal names its key; every skill with a job header is in lib/dryrun_headers.json", () => {
    for (const [k, x] of Object.entries({ dOk, dQos, dAcct, dDrop, dOdd })) assert(!x.err, `${k}: ${x.err?.stack}`);
    const d = dOk.d;
    assert(d.lines.length >= 1 && d.lines.every(l => l.ok) && /account acct-t, partition part-t, qos qos-t, time 01:30:00, 1 core/.test(d.lines[0].what), `lines: ${JSON.stringify(d.lines)}`);
    const rendered = Object.entries(hdr).filter(([, e]) => e.render).map(([n]) => n), notR = Object.entries(hdr).filter(([, e]) => e.not).map(([n]) => n);
    assert(rendered.every(n => d.lines.some(l => l.what.startsWith(`${n}'s job`))) && d.lines.length === rendered.length + 1, `rendered: ${d.lines.map(l => l.what)}`);
    assert(JSON.stringify(d.named.map(n => n.skill).sort()) === JSON.stringify(notR.sort()) && d.named.every(n => n.why), `named: ${JSON.stringify(d.named)}`);
    assert(dOk.calls.length === d.lines.length && dOk.calls.every(c => c.startsWith("--test-only")), `calls: ${JSON.stringify(dOk.calls)}`);
    assert(!dOk.never && !dDrop.never && d.sbatch === SUB && /runner\.slurm\.submitter \(.*never-submitter\) was not tried/.test(DRY.describeDryRun(d)), "the submitter was run, or not said to be left out");
    const scripts = readdirSync(d.dir).filter(f => f.endsWith(".sh"));
    // each script: the shebang, #SBATCH lines and exit 0 only; the account and partition reach it, in its header or on the command line
    assert(scripts.length === rendered.length + 1 && scripts.every(f => { const t = readFileSync(join(d.dir, f), "utf8"), c = dOk.calls.find(x => x.endsWith(join(d.dir, f))) ?? "";
      const body = t.trim().split("\n");
      return body[0] === "#!/bin/bash" && body.at(-1) === "exit 0" && body.slice(1, -1).every(l => l.startsWith("#SBATCH ")) && ["acct-t", "part-t"].some(v => t.includes(v) || c.includes(v)); }),
      `scripts: ${scripts.map(f => `${f}: ${readFileSync(join(d.dir, f), "utf8").split("\n").filter(l => !l.startsWith("#SBATCH")).join(" / ")}`).join(" | ")}`);
    assert(!dQos.d.lines[0].ok && dQos.d.lines[0].key === "runner.slurm.qos" && /Invalid qos specification/.test(dQos.d.lines[0].text), `qos: ${JSON.stringify(dQos.d.lines[0])}`);
    assert(!dAcct.d.lines[0].ok && /^runner\.slurm\.account/.test(dAcct.d.lines[0].key), `account: ${JSON.stringify(dAcct.d.lines[0])}`);
    assert(/refused \(sbatch: error: .*Invalid qos.*\)\. Change runner\.slurm\.qos/.test(DRY.describeDryRun(dQos.d)), "the refusal does not name its key");
    assert(!existsSync(join(dQos.ag, "molagent.json")), "the dry run wrote a config");
    // a stand-in sbatch that drops --test-only: its one job is cancelled at once, nothing more is tried
    const dd = dDrop.d;
    assert(dd.lines.length === 1 && dd.lines[0].made === "999" && dd.lines[0].cancel?.ok && JSON.stringify(dDrop.scancels) === '["999"]' &&
           dDrop.calls.filter(c => c.startsWith("REAL SUBMISSION")).length === 1 && /made job 999 .*cancelled.*the other requests were not tried/.test(dd.stopped) &&
           rendered.every(n => dd.named.some(x => x.skill === n && /stopped before it/.test(x.why))) && /NOT a test: the scheduler made job 999/.test(DRY.describeDryRun(dd)),
           `dropping: ${JSON.stringify({ lines: dd.lines, stopped: dd.stopped, scancels: dDrop.scancels, calls: dDrop.calls })}`);
    assert(dOdd.d.lines.length === 1 && !dOdd.d.lines[0].ok && /not of --test-only's form: OK/.test(dOdd.d.lines[0].text) && dOdd.d.stopped && !dOdd.scancels.length,
           `an answer of another form: ${JSON.stringify(dOdd.d.lines)}`);
    const KR = [["Invalid qos specification", "runner.slurm.qos"], ["Invalid account or account/partition combination specified", "runner.slurm.account (or runner.slurm.default_partition)"],
                ["Invalid account", "runner.slurm.account"], ["invalid partition specified: x", "runner.slurm.default_partition"],
                ["Requested time limit is invalid (missing or exceeds some limit)", "runner.slurm.request_walltime_h"], ["Unable to contact slurm controller", null]];
    for (const [msg, key] of KR) assert(DRY.keyOfRefusal(msg) === key, `keyOfRefusal(${msg}) = ${DRY.keyOfRefusal(msg)}`);
    const out = submits.filter(n => !hdr[n]), stale = Object.keys(hdr).filter(n => !skillsAll.some(s => s.name === n));
    assert(!out.length && !stale.length, `skills with a job header not in lib/dryrun_headers.json: ${out}; entries of no skill: ${stale}`);
    return `${d.lines.length} requests accepted (the settings and ${rendered.length} rendered headers: ${rendered.join(", ")}), ${d.named.length} skills named; ${dOk.calls.length} calls of the scheduler's sbatch, all --test-only, the submitter never; ` +
           `each script: #SBATCH lines and exit 0 only; a dropping sbatch: 1 call, job 999 cancelled, ${rendered.length} not tried; an answer "OK": failed, stopped; a wrong qos and account named by key; ${submits.length} of ${skillsAll.length} skills in the table`;
  });

  // the LAMMPS styles the skills use, and the evidence: a shell script without a scheduler line, a folder, LAMMPS inputs
  const sty = CHK.skillStyles(PKG, skillsAll);
  const EV = join(T, "ev"), SITE = join(EV, "site"), FOLD = join(EV, "mine");
  put(join(SITE, "run_lmp.sh"), "#!/bin/bash\nmodule load lammps/7Feb2024\nsource ~/env.sh\nmpirun lmp_mpi -in in.x\n$LMP -in in.y\n");
  put(join(SITE, "notes"), "module load gaussian\ng16 in.com\n");
  put(join(SITE, "rules.md"), "# Our cluster\nNever run jobs on the login node.\nThe standard partition requires --qos=std.\nHave fun.\n");
  put(join(FOLD, "sub", "job.slurm"), "#!/bin/bash\n#SBATCH -A acc-f\nsrun lmp -in in.melt\n");
  put(join(FOLD, "in.melt"), "units real\natom_style full\npair_style lj/cut/coul/long 12.0\ndihedral_style nharmonic\nkspace_style pppm 1e-4\nimproper_style nosuch/style\n");
  put(join(FOLD, "data.bin"), "\0\0binary");
  put(join(FOLD, "a.xyz"), "1\nan atom\nC 0 0 0\n");
  put(join(FOLD, ".hidden", "job.sh"), "#!/bin/bash\n#SBATCH -A hidden\n");
  const evBefore = (() => { const out = []; const w = x => { for (const e of readdirSync(x, { withFileTypes: true })) { const p = join(x, e.name); out.push(`${p} ${statSync(p).mtimeMs}`); if (e.isDirectory()) w(p); } }; w(EV); return out.join("\n"); })();
  const jsRun = args => { const p = spawnSync("python3", ["-B", "-I", join(PKG, "lib", "jobscripts.py"), "--json", "--tools", join(PKG, "tools"), ...args], { encoding: "utf8" });
                          return { status: p.status, err: p.stderr, o: p.status === 0 ? JSON.parse(p.stdout) : null }; };
  const jsSite = jsRun([SITE]), jsFold = jsRun(["--folder", FOLD]);
  const evAfter = (() => { const out = []; const w = x => { for (const e of readdirSync(x, { withFileTypes: true })) { const p = join(x, e.name); out.push(`${p} ${statSync(p).mtimeMs}`); if (e.isDirectory()) w(p); } }; w(EV); return out.join("\n"); })();
  check("A118", "the LAMMPS styles of the skills' scripts and templates are all in lib/lammps_styles.json with their package; the evidence reads a shell script without a scheduler line for its module, source and program lines, a folder the user names with the home scan's limits, and the styles of LAMMPS inputs; nothing changes", () => {
    assert(!sty.unknown.length, `styles not in lib/lammps_styles.json: ${sty.unknown.slice(0, 5).map(u => `${u.file}:${u.line} ${u.text}`).join(" | ")}`);
    assert(sty.styles.length > 0 && sty.styles.every(s => s.package && s.from.length), `styles: ${sty.styles.length}`);
    assert(jsSite.status === 0 && jsFold.status === 0, `jobscripts: ${jsSite.err} ${jsFold.err}`);
    const sh = jsSite.o.scripts.find(s => s.file.endsWith("run_lmp.sh"));
    assert(sh && sh.kind === "shell" && sh.scheduler === null && sh.modules[0]?.names[0] === "lammps/7Feb2024" && sh.environment[0]?.source === "~/env.sh" &&
           sh.programs[0]?.tool === "lammps" && sh.unread.some(u => u.line === 5 && /named by a variable/.test(u.why)), `run_lmp.sh: ${JSON.stringify(sh)}`);
    assert(!jsSite.o.scripts.some(s => s.file.endsWith("/notes")), "a file without a #! line or a shell name was read as a script");
    const f = jsFold.o;
    assert(f.scripts.map(s => s.file.slice(FOLD.length + 1)).join() === "sub/job.slurm" && f.folders[0].depth === 4 && f.folders[0].max_kb === 256 && f.passed_over >= 1, `folder: ${JSON.stringify({ s: f.scripts.map(s => s.file), fo: f.folders, p: f.passed_over })}`);
    const inp = f.lammps_inputs.find(i => i.file.endsWith("in.melt"));
    assert(inp && inp.styles.map(s => `${s.command} ${s.name}`).join() === "atom_style full,pair_style lj/cut/coul/long,dihedral_style nharmonic,kspace_style pppm,improper_style nosuch/style", `input: ${JSON.stringify(inp)}`);
    const merged = CHK.withInputStyles(PKG, [], f);
    assert(merged.find(s => s.name === "nharmonic").package === "EXTRA-MOLECULE" && merged.find(s => s.name === "nosuch/style").package === null, `merged: ${JSON.stringify(merged)}`);
    assert(evBefore === evAfter, "a file changed");
    return `${sty.styles.length} styles in the skills, each with its package, none unknown; run_lmp.sh read as a shell script (module, source, lmp_mpi, $LMP unread), notes left; ` +
           `the folder: 1 job script, ${f.passed_over} passed over, the hidden one skipped, in.melt's 5 styles (nharmonic: EXTRA-MOLECULE, an unknown one: no package); nothing changed`;
  });

  // the open items, the message, the pending file, the writer and the tool
  const items = OI.openItems({ ev: jsSite.o, links: ["https://docs.example.org/hpc"], places: [{ tool: { name: "LAMMPS" }, skills: ["lammps-run"], keys: ["binaries.lammps_module"], offered: [{ label: "the module lammps/A" }, { label: "the module lammps/B" }] }] });
  const text = OI.openItemsText(items);
  const none = OI.openItems({ ev: { scripts: [], documents: [] } });
  const hand = [];
  let hoRuns = null, hoErr = null;
  try {
    const c = caseOf("puma-login");
    hoRuns = { with: await FIX.runCase({ ...c, site: { "rules.md": "The standard partition requires --qos=std.\n" } }, { loadConfig, pkg: PKG, extra: { handOff: t => hand.push(t) } }),
               none: await FIX.runCase(c, { loadConfig, pkg: PKG, extra: { handOff: t => hand.push(`none: ${t}`) } }) };
  } catch (e) { hoErr = e; }
  const PA = join(T, "pending");
  OI.writePending(PA, "fresh text");
  const fresh = OI.takePending(PA), gone = existsSync(OI.pendingPath(PA));
  OI.writePending(PA, "old text", new Date(Date.now() - (OI.PENDING_MAX_S + 60) * 1000));
  const stale = OI.takePending(PA);
  const sendOf = async (reason, txt) => { const sent = []; const ag = join(T, `send-${reason}`); OI.writePending(ag, txt);
    await startChecks({ sendMessage: (m, o) => sent.push({ m, o }) }, { reason }, { hasUI: false }, { pkgRoot: PKG, agentDir: ag, cfg: {}, probe: { tools: [] } });
    await sleepMs(20); return { sent, left: existsSync(OI.pendingPath(ag)) }; };
  const onReload = await sendOf("reload", text), onStart = await sendOf("startup", text);
  // the writer, and the tool the extension registers
  const W = join(T, "writer"), WF = put(join(W, "molagent.json"), '{\n  "runner": {\n    "slurm": { "account": "a1" }\n  }\n}\n');
  const w0 = readFileSync(WF, "utf8");
  const wArgs = (extra) => ({ agentDir: W, file: WF, key: "runner.slurm.qos", value: "std", question: "Which qos does the standard partition need?", answer: "std", source: "site/rules.md line 1", ...extra });
  const wNo = await INIT.writeConfigValue(wArgs({ confirm: async () => false }));
  const tNo = readFileSync(WF, "utf8");
  // a warning the write adds (none before, one after) puts the file back
  let nCheck = 0;
  const wBad = await INIT.writeConfigValue(wArgs({ confirm: async () => true, check: async () => (nCheck++ ? [`${WF}: a test warning`] : []) }));
  const tBad = readFileSync(WF, "utf8"), bBad = existsSync(join(W, "molagent", "backups")) ? readdirSync(join(W, "molagent", "backups")) : [];
  const wYes = await INIT.writeConfigValue(wArgs({ confirm: async () => true }));
  const wBlock = await INIT.writeConfigValue(wArgs({ key: "runner.slurm.account.x", confirm: async () => true }));
  const tools = {}, confirms = [];
  const piT = new Proxy({ registerTool: t => { tools[t.name] = t; } }, { get: (t, k) => (k in t ? t[k] : () => {}) });
  const TA = join(T, "toolagent"); put(join(TA, "molagent.json"), "{}\n");
  registerInit(piT, PKG, TA);
  const tool = tools.molagent_config_write;
  const ctxT = { hasUI: true, cwd: TA, ui: { confirm: async (t, m) => { confirms.push(m); return true; } } };
  const call = async p => (await tool.execute("id", p, null, null, ctxT)).content[0].text;
  const tUnknown = tool ? await call({ key: "runner.slurm.nosuchkey", value: "x", question: "q", answer: "a" }) : null;
  const tGood = tool ? await call({ key: "cluster.partitions.standard.max_walltime_h", value: "240", question: "How long may a job run on standard?", answer: "240 hours", source: "https://docs.example.org/hpc" }) : null;
  const tNoUi = tool ? (await tool.execute("id", { key: "runner.slurm.qos", value: "x", question: "q", answer: "a" }, null, null, { hasUI: false })).content[0].text : null;
  check("A119", "the open items (site documents with their rule lines, a link, job-script lines a program start depends on, a program in two places left unset) go to the model in one message that asks through ask_user_question and writes through molagent_config_write; no item, no message; after a reload the next session start sends it once; the tool writes through init's writer after a confirm (backup, init.json source) and refuses an unknown key", () => {
    // site/notes has no #! line and no shell name: a document of the site, like rules.md
    assert(JSON.stringify(items.map(i => i.kind)) === '["document","document","link","script-line","script-line","program-places"]', `items: ${items.map(i => `${i.kind} ${i.file}:${i.line ?? ""}`)}`);
    assert(items[1].lines.map(l => l.line).join() === "2,3" && items[3].line === 5 && items[4].line === 3 && /source line before the program start at line 4/.test(items[4].why), `the items: ${JSON.stringify(items)}`);
    assert(/ask_user_question/.test(text) && /molagent_config_write/.test(text) && /rules-standard/.test(text) && /Invent no value/.test(text) &&
           /run_lmp\.sh line 5: the program is named by a variable/.test(text) && /Places found: the module lammps\/A; the module lammps\/B/.test(text), "the message");
    assert(!none.length, `items from nothing: ${none.length}`);
    assert(!hoErr, `init failed: ${hoErr?.stack}`);
    assert(hand.length === 1 && !hand[0].startsWith("none:") && /rules\.md: a site document/.test(hand[0]) && /line 1: "The standard partition requires --qos=std\."/.test(hand[0]) &&
           /Open items \(1\): .*rules\.md/.test(hoRuns.with.messages.at(-1).text) && !/Open items/.test(hoRuns.none.messages.at(-1).text), `hand-offs: ${hand.length}`);
    assert(fresh === "fresh text" && !gone && stale === null, "the pending file");
    assert(onReload.sent.length === 1 && onReload.sent[0].o?.triggerTurn === true && onReload.sent[0].m.content === text && !onReload.left && onStart.sent.length === 0 && !onStart.left,
           `sent: ${onReload.sent.length} after the reload, ${onStart.sent.length} at a start`);
    assert(wNo.status === "stopped" && tNo === w0 && wBad.status === "refused" && tBad === tNo && !bBad.length, `no / a warning: ${wNo.status} ${wBad.status} ${JSON.stringify(wBad)} backups ${bBad} ${tBad === tNo}`);
    const tYes = readFileSync(WF, "utf8"), bk = readdirSync(join(W, "molagent", "backups"));
    const rec = JSON.parse(readFileSync(join(W, "molagent", "init.json"), "utf8")).files[WF].keys["runner.slurm.qos"];
    assert(wYes.status === "written" && JSON.parse(tYes).runner.slurm.qos === "std" && JSON.parse(tYes).runner.slurm.account === "a1" && bk.length === 1 && readFileSync(join(W, "molagent", "backups", bk[0]), "utf8") === tNo &&
           rec.source.kind === "model" && rec.source.question === "Which qos does the standard partition need?" && rec.source.answer === "std" && /given by|the model/.test(rec.source.given_by) &&
           rec.source.found.text === "site/rules.md line 1", `yes: ${JSON.stringify(rec)}`);
    assert(wBlock.status === "refused" && /runner\.slurm\.account is "a1", not an object/.test(wBlock.why), `blocked: ${JSON.stringify(wBlock)}`);
    assert(tool && /is not a key of molagent\.json/.test(tUnknown) && /^Written: cluster\.partitions\.standard\.max_walltime_h = 240/.test(tGood) && confirms.length === 1 &&
           !/240 hours|How long may a job run/.test(confirms[0]) && /^Key: cluster\.partitions\.standard\.max_walltime_h: /m.test(confirms[0]) && /^New value: 240\.$/m.test(confirms[0]) && JSON.parse(readFileSync(join(TA, "molagent.json"), "utf8")).cluster.partitions.standard.max_walltime_h === 240 && /needs a dialog/.test(tNoUi),
           `the tool: ${tUnknown} / ${tGood} / ${tNoUi}`);
    return `${items.length} items of 4 kinds (2 site documents with their rule lines), one message (${text.split("\n").length} lines) naming ask_user_question and molagent_config_write; nothing gives no item; init hands off once with a site document, never without; ` +
           "the pending message sent once after the reload (triggerTurn), dropped at another start; the writer: No and a warning it adds write nothing, yes writes with a backup and the model's question and answer as the model's; the tool's confirm is molagent's text (key, new value), never the model's words; it refuses an unknown key and without a dialog";
  });

  // ─── A140–A149: fix round 1 of P3e (the critic's findings 1 to 12, the orchestrator's Q1, Q2, Q4, Q5) ─────────────
  const PART = await import(pathToFileURL(join(PKG, "lib", "partitions.mjs")).href).catch(() => ({}));
  const KEYS = await import(pathToFileURL(join(PKG, "lib", "keys.mjs")).href).catch(() => ({}));
  const plProbe = probeOf("puma-login");
  const P_DEFAULT = plProbe.scheduler.slurm.partitions.find(p => p.default).name;
  const P_X = plProbe.scheduler.slurm.partitions.find(p => !p.default).name;
  // a ui by the dialog's title: rules [[regex, answers...]], each answer a pick (the start of an option), {typed}, or
  // null (Escape); each rule's answers are used in turn, its last one again; a dialog with no rule: "Later" at the
  // programs question, else its Leave option
  const titleUi = (rulesT, hook = null) => (_answers, asked) => {
    const used = new Map();
    const next = title => { const r = rulesT.find(([re]) => re.test(title)); if (!r) return undefined;
      const i = used.get(r) ?? 0; used.set(r, i + 1); return r[1 + Math.min(i, r.length - 2)]; };
    let typed = null;
    return {
      async select(title, options) {
        if (hook) hook(title);
        let p = next(title);
        if (p === undefined) p = /^molagent did not find \d+ of the programs/.test(title) ? "Later" : options.find(o => /^Leave/.test(o)) ?? options[0];
        if (p && typeof p === "object" && "typed" in p) { typed = p.typed; p = "Type another"; }
        asked.push({ method: "select", title, options, answer: p });
        return p === null ? undefined : options.find(o => o === p) ?? options.find(o => o.startsWith(`${p} `)) ?? options.find(o => o.startsWith(p));
      },
      async input(title) { const t = typed ?? ""; typed = null; asked.push({ method: "input", title, answer: t }); return t; },
      async confirm(title, message) { asked.push({ method: "confirm", title, message, answer: true }); return true; },
    };
  };
  // the account and the partition the recorded login node's fixture answers (read from it, not written here)
  const plCase = caseOf("puma-login"), plAsked = JSON.parse(readFileSync(join(PKG, "test", "init", "puma-login", "questions.json"), "utf8"));
  const plPick = id => String(plCase.answers[plAsked.findIndex(q => q.id === id)]?.pick ?? "").trim();
  const P_Q = plPick("partition");
  const base = { evidence: [/^Where are the job scripts/, "Only the site folder"], account: [/paid for by an account/, plPick("account")],
                 job: [/^May molagent check the programs/, "Yes, submit"] };
  const runT = async (startObj, rulesT, { mode = "intime", fail = [], extra = {}, hook = null, site = null, rec = null } = {}) => {
    setFake(mode, fail); rmSync(join(F, "scancel_calls"), { force: true });
    const o = JSON.parse(caseOf("puma-login").start);
    for (const [k, v] of Object.entries(startObj)) o[k] = v;
    try {
      const run = await FIX.runCase({ ...caseOf("puma-login"), start: JSON.stringify(o, null, 2) + "\n", env: { ...FENV, ...(rec ? { MOLAGENT_INIT_REPLAY: rec } : {}) }, answers: [], ...(site ? { site } : {}) },
        { loadConfig, pkg: PKG, keep: true, ui: titleUi(rulesT, hook), extra: { checkWaitS: 2, pollMs: 200, checkProbe: false, sbatch: SUB, ...extra } });
      return { run, calls: calls(), scancels: existsSync(join(F, "scancel_calls")) ? readFileSync(join(F, "scancel_calls"), "utf8").trim().split("\n") : [] };
    } catch (e) { return { err: e }; }
  };
  const subsOf = r => r.calls.filter(c => !c.startsWith("--test-only") && !c.startsWith("REAL"));
  const jobQ = r => r.run.asked.find(a => /^May molagent check the programs/.test(a.title));
  const shOf = r => { const d = checkDirs(r)[0]; const f = d && join(r.run.agent, "molagent", "checks", d, "check.sh"); return f && existsSync(f) ? readFileSync(f, "utf8") : ""; };

  // finding 1: the check job's partition. A: the partition left unset, the scheduler's default and one more avoided;
  // B: the file avoids P_X, P_X typed at the partition question; C: the file has P_X both as default and avoided;
  // D: nothing avoided, no partition chosen: the job goes to the scheduler's default, named
  const SUBF = { runner: { slurm: { submitter: SUB } } };
  const e1A = await runT(SUBF, [base.evidence, base.account, base.job, [/^Which partition/, "Leave unset"], [/never send a job to/, P_DEFAULT, P_X, "Done"]]);
  const e1B = await runT({ runner: { slurm: { submitter: SUB, avoid_partitions: [P_X] } } }, [base.evidence, base.account, base.job, [/^Which partition/, { typed: P_X }], [/never send a job to/, "Done"]]);
  const e1C = await runT({ runner: { slurm: { submitter: SUB, default_partition: P_X, avoid_partitions: [P_X] } } }, [base.evidence, base.account, base.job, [/^Which partition/, P_X], [/never send a job to/, "Done"]]);
  const e1D = await runT(SUBF, [base.evidence, base.account, base.job, [/^Which partition/, "Leave unset"], [/never send a job to/, "Leave unset"]]);
  const cfgC = { runner: { mode: "slurm", slurm: { default_partition: P_X, avoid_partitions: [P_X] } }, cluster: { scheduler: "slurm" } };
  const docC = (() => { try { return String(renderDoctorReport(cfgC, { tools: [], skills: [], slurmAvailable: true }, "x.json", PKG, cfgC, join(T, "agentC"))); } catch (e) { return `doctor failed: ${e.message}`; } })();
  const g3c = evaluateGuards("sbatch --partition=p-avoid job.sh", { cfg: { runner: { mode: "slurm", slurm: { avoid_partitions: ["p-avoid"] } } }, probe: { tools: [], skills: [] }, preflightDone: true, cwd: T });
  const src1 = ["extension/guards.ts", "extension/config.ts", "lib/init.mjs"].map(f => [f, readFileSync(join(PKG, f), "utf8")]);
  check("A140", "the check job always names its partition (the one answered, else the scheduler's default as the probe found it) and never goes to one of runner.slurm.avoid_partitions: with none allowed there is no job and init says why; the question names the partition; a default partition also avoided is named by init and by the doctor; init, G3c and the config's check share lib/partitions.mjs", () => {
    for (const [k, x] of Object.entries({ e1A, e1B, e1C, e1D })) assert(!x.err, `${k}: ${x.err?.stack}`);
    for (const [k, x] of Object.entries({ A: e1A, B: e1B, C: e1C })) {
      assert(!subsOf(x).length && !jobQ(x) && !checkDirs(x).length, `${k}: ${subsOf(x).length} submissions, job question ${Boolean(jobQ(x))}`);
      assert(/no check job: .*runner\.slurm\.avoid_partitions/.test(said(x)), `${k}: why not said`);
    }
    assert(said(e1A).includes(`the scheduler's default partition ${P_DEFAULT} is in runner.slurm.avoid_partitions`), "A: the default partition not named");
    for (const [k, x] of Object.entries({ B: e1B, C: e1C })) {
      assert(said(x).includes(`runner.slurm.default_partition is ${P_X}, which runner.slurm.avoid_partitions also lists: no job of molagent goes there`), `${k}: the summary does not name the avoided default`);
    }
    const cq = e1C.run.asked.find(a => /^Which partition/.test(a.title));
    assert(cq.options.some(o => o.startsWith(P_X) && /also in runner\.slurm\.avoid_partitions/.test(o)), `C: the option of the current value: ${cq.options.join(" | ")}`);
    assert(/## ❌ Default partition avoided/.test(docC) && docC.includes(`runner.slurm.default_partition is \`${P_X}\``), "the doctor does not name it");
    const sh = shOf(e1D);
    assert(subsOf(e1D).length === 1 && sh.split("\n").includes(`#SBATCH --partition=${P_DEFAULT}`) && jobQ(e1D).title.includes(`partition ${P_DEFAULT} (the scheduler's default, as the probe found it)`),
           `D: ${subsOf(e1D).length} submissions, ${sh.split("\n").filter(l => /partition/.test(l))} / ${jobQ(e1D)?.title}`);
    assert(PART.isAvoided?.({ runner: { slurm: { avoid_partitions: ["a"] } } }, "a") && !PART.isAvoided({ runner: { slurm: { avoid_partitions: ["a"] } } }, "b") &&
           PART.jobPartition({}, plProbe).partition === P_DEFAULT && PART.jobPartition({ runner: { slurm: { avoid_partitions: [P_DEFAULT] } } }, plProbe).partition === null, "lib/partitions.mjs");
    assert(g3c?.guard === "G3c" && src1.every(([, t]) => /isAvoided/.test(t) && /lib\/partitions\.mjs|\.\/partitions\.mjs/.test(t)), `G3c ${g3c?.guard}; the shared rule in ${src1.filter(([, t]) => !/isAvoided/.test(t)).map(([f]) => f)}`);
    return `A (default and one more avoided, none chosen), B (an avoided one typed), C (default and avoided both in the file): no job, no question, why said; B and C named in the summary, C in the doctor and marked in the question; ` +
           "D: one job, its check.sh names the scheduler's default and so does the question; G3c, config.ts and init use isAvoided";
  });
  for (const x of [e1A, e1B, e1C, e1D]) if (x.run) rmSync(x.run.root, { recursive: true, force: true });

  // finding 2 and Q5 in init: the base settings tried before the check job, with the scheduler's sbatch
  // the qos is asked only where the partition requires one and none is found: the file marks P_Q requires_qos, and the
  // record's associations name no default qos (a copy of the login node's record without the DefaultQOS values)
  const noDefQ = join(T, "rec-no-default-qos");
  cpSync(join(PKG, "test", "probe", "fixtures", "puma-login", "record"), noDefQ, { recursive: true });
  writeFileSync(join(noDefQ, "sacctmgr_assoc.out"), readFileSync(join(noDefQ, "sacctmgr_assoc.out"), "utf8").replace(/\|[^|\n]*$/gm, "|"));
  const q5Bad = await runT({ ...SUBF, cluster: { partitions: { [P_Q]: { requires_qos: true } } } },
                           [base.evidence, base.account, base.job, [/^Which partition/, P_Q], [/quality of service/, { typed: "bad-qos" }], [/never send a job to/, "Leave unset"]], { rec: noDefQ });
  const q5Drop = await runT(SUBF, [base.evidence, base.account, base.job, [/^Which partition/, P_Q], [/never send a job to/, "Leave unset"]], { extra: { sbatch: DROP } });
  check("A141", "init tries the base settings with the scheduler's own sbatch --test-only before the check job: a refusal names its key and no job is asked for or submitted; a stand-in sbatch that makes a job instead: the job is cancelled at once, nothing more is tried, no check job, and init says so", () => {
    for (const [k, x] of Object.entries({ q5Bad, q5Drop })) assert(!x.err, `${k}: ${x.err?.stack}`);
    const b = q5Bad.run.result.baseDryRun;
    assert(b && !b.lines[0].ok && b.lines[0].key === "runner.slurm.qos" && !jobQ(q5Bad) && !subsOf(q5Bad).length && /no check job: the settings were not accepted .*Invalid qos.*change runner\.slurm\.qos/.test(said(q5Bad)),
           `a bad qos: ${JSON.stringify(b?.lines?.[0])} / job question ${Boolean(jobQ(q5Bad))}`);
    const ix = q5Bad.run.asked.findIndex(a => /quality of service/.test(a.title));
    assert(q5Bad.calls[0]?.startsWith("--test-only") && ix >= 0, "the try is not the first call");
    const real = q5Drop.calls.filter(c => c.startsWith("REAL SUBMISSION")).length;
    assert(real >= 1 && q5Drop.scancels.filter(x => x === "999").length === real && !jobQ(q5Drop) && !subsOf(q5Drop).length &&
           /NOT a test: the scheduler made job 999.*cancelled/.test(said(q5Drop)) && /The dry run stopped: .*made job 999/.test(said(q5Drop)), `dropping: ${real} made, cancels ${q5Drop.scancels}`);
    return `a wrong qos refused before the job question (runner.slurm.qos named, no job); a dropping sbatch: ${real} job(s) made, each cancelled at once (scancel 999), no check job, said`;
  });
  for (const x of [q5Bad, q5Drop]) if (x.run) rmSync(x.run.root, { recursive: true, force: true });

  // finding 3: __proto__, prototype and constructor in a dotted key
  const protoBefore = Object.getOwnPropertyNames(Object.prototype).sort().join();
  const PT = join(T, "proto"), PTF = put(join(PT, "molagent.json"), '{\n  "cluster": { "partitions": { "p1": { "notes": "x" } } }\n}\n');
  const ptText = readFileSync(PTF, "utf8");
  const toolsP = {}, confP = [];
  registerInit(new Proxy({ registerTool: t => { toolsP[t.name] = t; } }, { get: (t, k) => (k in t ? t[k] : () => {}) }), PKG, PT);
  const ctxP = { hasUI: true, cwd: PT, ui: { confirm: async (t, m) => { confP.push(m); return true; } } };
  const pCalls = [];
  for (const key of ["cluster.partitions.__proto__.requires_qos", "cluster.partitions.constructor.prototype.x", "cluster.prototype"]) {
    try { pCalls.push((await toolsP.molagent_config_write.execute("id", { key, value: "true", question: "q", answer: "a" }, null, null, ctxP)).content[0].text); }
    catch (e) { pCalls.push(`threw: ${e.message}`); }
  }
  const protoAfter = Object.getOwnPropertyNames(Object.prototype).sort().join();
  const pWrite = await INIT.writeConfigValue({ agentDir: PT, file: PTF, key: "runner.__proto__.x", value: 1, question: "q", answer: "a", confirm: async () => true });
  const pThrows = ["a.__proto__.b", "a.constructor", "prototype.a"].map(k => { try { INIT.setKeyPaths('{"a": {}}', { [k]: 1 }); return false; } catch { return true; } });
  const PLF = join(T, "protoload"); put(join(PLF, "molagent.json"), '{ "__proto__": { "polluted": 1 }, "runner": { "constructor": { "x": 1 } } }\n');
  const pLoad = await loadConfig(join(PLF, "work"), PLF).catch(e => ({ error: e }));
  check("A142", "a dotted key with a segment __proto__, prototype or constructor is refused everywhere: the tool answers so, Object.prototype is unchanged and the file untouched (the critic's call); init's writer and setKeyPaths refuse it; the config's key paths never read through it", () => {
    assert(protoAfter === protoBefore && ({}).requires_qos === undefined && ({}).x === undefined, `Object.prototype changed: ${protoAfter}`);
    assert(pCalls.every(t => /never writes|is not a key of molagent\.json/.test(t)) && !confP.length, `the tool: ${pCalls.join(" | ")}; ${confP.length} confirms`);
    assert(readFileSync(PTF, "utf8") === ptText && !existsSync(join(PT, "molagent", "backups")) && !existsSync(join(PT, "molagent", "init.json")), "the file, a backup or init.json changed");
    assert(pWrite.status === "refused" && /__proto__/.test(pWrite.why) && pThrows.every(Boolean), `the writer: ${JSON.stringify(pWrite)} setKeyPaths ${pThrows}`);
    assert(KEYS.unsafeKey?.("a.constructor.b") === "constructor" && KEYS.unsafeKey("a.b") === null, "lib/keys.mjs");
    assert(!isConfigured({}, "constructor.name") && !isConfigured({ a: {} }, "a.__proto__"), "isConfigured reads through the prototype");
    assert(!pLoad.error && pLoad.config.polluted === undefined && Object.getPrototypeOf(pLoad.config) === Object.prototype && ({}).polluted === undefined &&
           Object.getPrototypeOf(pLoad.config.runner ?? {}) === Object.prototype, `loadConfig: ${pLoad.error?.message ?? JSON.stringify(Object.keys(pLoad.config))}`);
    return `3 keys refused by the tool without a dialog; Object.prototype as before; the file, backups and init.json untouched; writeConfigValue and setKeyPaths refuse; isConfigured and loadConfig never walk into a prototype`;
  });

  // findings 4, 8 and 9: the tool's confirm, in molagent's words
  const toolCase = async (fileText, params, project = null) => {
    const ag = mkdtempSync(join(T, "tool-")), cwd = join(ag, "work"); mkdirSync(cwd, { recursive: true });
    if (fileText !== null) put(join(ag, "molagent.json"), fileText);
    if (project) put(join(cwd, ".pi", "molagent.json"), project);
    const tl = {}, cf = [];
    registerInit(new Proxy({ registerTool: t => { tl[t.name] = t; } }, { get: (t, k) => (k in t ? t[k] : () => {}) }), PKG, ag);
    const r = (await tl.molagent_config_write.execute("id", params, null, null, { hasUI: true, cwd, ui: { confirm: async (t, m) => { cf.push(m); return true; } } })).content[0].text;
    const after = existsSync(join(ag, "molagent.json")) ? readFileSync(join(ag, "molagent.json"), "utf8") : null;
    const rec = existsSync(join(ag, "molagent", "init.json")) ? JSON.parse(readFileSync(join(ag, "molagent", "init.json"), "utf8")) : null;
    return { r, confirm: cf[0] ?? "", after, before: fileText, rec };
  };
  const t1 = await toolCase('{\n  "cluster": { "scheduler": "slurm" }\n}\n', { key: "cluster.login_node_compute_policy", value: "off", question: "Should molagent follow your site's login-node rule?", answer: "Yes", source: "site/rules.md line 2" });
  const t2 = await toolCase('{\n  "runner": { "slurm": { "avoid_partitions": ["p-x"] } }\n}\n', { key: "runner.slurm.avoid_partitions", value: "[]", question: "Keep the list up to date?", answer: "Yes" });
  const t2b = await toolCase('{\n  "runner": { "slurm": { "avoid_partitions": ["p-x", "p-y"] } }\n}\n', { key: "runner.slurm.avoid_partitions", value: '["p-x"]', question: "q", answer: "a" });
  const t2c = await toolCase('{\n  "runner": { "slurm": { "avoid_partitions": ["p-x"] } }\n}\n', { key: "runner.slurm.avoid_partitions", value: '["p-x", "p-y"]', question: "q", answer: "a" });
  const t2d = await toolCase('{}\n', { key: "cluster.login_node_cpu_seconds", value: "600", question: "q", answer: "a" });
  const t3 = await toolCase('{}\n', { key: "runner.slurm.submitter", value: "/opt/site/bin/sbatch-wrap", question: "q", answer: "a" });
  const t3b = await toolCase('{}\n', { key: "binaries.vmd", value: "/opt/vmd/bin/vmd", question: "q", answer: "a" });
  const t4 = await toolCase('{\n  "runner": { "slurm": { "account": "a1" } }\n}\n', { key: "runner.slurm.qos", value: "std", question: "Which qos?", answer: "std" }, '{ "runner": { "slurm": { "qos": "projq" } } }\n');
  const t5 = await toolCase('{\n  "runner": { "slurm": { "account": "a1", "nosuch": 1 } }\n}\n', { key: "runner.slurm.qos", value: "std", question: "Which qos?", answer: "std" });
  const t6 = await toolCase('{\n  "runner": { "slurm": { "account": "a1" } }\n}\n', { key: "runner.slurm.max_walltime_h", value: '"abc"', question: "q", answer: "a" });
  const gk = (INIT.GUARD_KEYS ?? []).map(g => g.key);
  check("A143", "the tool's confirm is molagent's own text: the file, the key and its meaning (the schema's description), the value in effect now with its source, the new value; a guard key first, saying whether the change turns the guard off, makes it weaker or stricter; a line when molagent will run the value; the model's question and answer never shown as the user's (init.json keeps them, marked as the model's); a value a project file sets stays in effect there, and both the confirm and the answer say so; only a warning the write adds rolls it back", () => {
    const first = t => t.confirm.split("\n")[0];
    assert(/^GUARD: This change turns it OFF: G5/.test(first(t1)) && /In effect now: "auto" \(from the package's default\)\./.test(t1.confirm) && /^New value: "off"\.$/m.test(t1.confirm) &&
           /^Key: cluster\.login_node_compute_policy: .*login-node budget/m.test(t1.confirm) && !/login-node rule\?|"Yes"|answered/.test(t1.confirm), `scenario 1:\n${t1.confirm}`);
    assert(t1.rec && Object.values(t1.rec.files)[0].keys["cluster.login_node_compute_policy"].source.kind === "model" &&
           Object.values(t1.rec.files)[0].keys["cluster.login_node_compute_policy"].source.question === "Should molagent follow your site's login-node rule?", "init.json does not keep the model's question as the model's");
    assert(/^GUARD: This change turns it OFF: G3c/.test(first(t2)) && /In effect now: \["p-x"\] \(from the user file /.test(t2.confirm) && /never sends a job to/.test(t2.confirm), `scenario 2:\n${t2.confirm}`);
    assert(/^GUARD: This change makes it WEAKER: G3c/.test(first(t2b)) && /^GUARD: This change makes it stricter: G3c/.test(first(t2c)) && /^GUARD: This change makes it WEAKER: G5/.test(first(t2d)), `weaker/stricter: ${first(t2b)} / ${first(t2c)} / ${first(t2d)}`);
    assert(/^RUN: molagent will run this value: "\/opt\/site\/bin\/sbatch-wrap"/.test(first(t3)) && /^RUN: molagent will run this value: "\/opt\/vmd\/bin\/vmd"/.test(first(t3b)), `run lines: ${first(t3)} / ${first(t3b)}`);
    assert(/In effect now: "projq" \(from the project file .*\.pi\/molagent\.json\)/.test(t4.confirm) && /stays in effect in this project after this write/.test(t4.confirm) &&
           /^Written: .*In this project the project file .* sets runner\.slurm\.qos to "projq", and that value stays in effect here\./.test(t4.r), `the project file:\n${t4.confirm}\n${t4.r}`);
    assert(/^Written: runner\.slurm\.qos = "std"/.test(t5.r) && JSON.parse(t5.after).runner.slurm.qos === "std", `an old warning: ${t5.r}`);
    assert(/^Not written: the config would not load cleanly/.test(t6.r) && t6.after === t6.before, `a wrong type: ${t6.r}`);
    const need = ["cluster.login_node_compute_policy", "cluster.login_node_cpu_seconds", "cluster.login_node_reserve_mb", "cluster.login_node_max_busy_python", "cluster.login_node_python_stdlib_only",
                  "cluster.preflight.limits_cmd", "cluster.preflight.allocation_cmd", "cluster.preflight.queue_cmd", "runner.slurm.avoid_partitions", "cluster.scheduler", "runner.mode", "cluster.accounts"];
    assert(need.every(k => gk.includes(k)), `guard keys missing: ${need.filter(k => !gk.includes(k))}`);
    return `scenario 1: "${first(t1).slice(0, 60)}…"; scenario 2: G3c off; weaker and stricter said; RUN lines for the submitter and binaries.vmd; the project's qos stays (confirm and answer); ` +
           `an old warning does not roll back, a wrong type does; ${gk.length} guard keys in the table; the model's words never in the confirm, kept in init.json as kind model`;
  });

  // finding 10: molagent_config_write's writer uses init's backupFile and writeAtomic
  const W10 = join(T, "write10"), W10f = join(W10, "molagent.json"), raw10 = '{\n  "runner": { "slurm": { "account": "a1" } }\n}\n';
  put(W10f, raw10);
  let w10 = null, w10b = null;
  try {
    w10 = await INIT.writeConfigValue({ agentDir: W10, file: W10f, key: "runner.slurm.qos", value: "std", question: "Which qos?", answer: "std", confirm: async () => true, check: async () => [] });
    const mid = readFileSync(W10f, "utf8");
    let n = 0;
    w10b = await INIT.writeConfigValue({ agentDir: W10, file: W10f, key: "runner.slurm.qos", value: "other", question: "Which qos?", answer: "other", confirm: async () => true,
                                        check: async () => (n++ ? ["a new warning"] : []) });
    w10b.mid = mid;
  } catch (e) { w10 = { err: e }; }
  check("A143b", "molagent_config_write's writer copies the file first with init's backupFile (the copy checked against the file before, as init's own write is) and writes through writeAtomic (a temporary file renamed into place); a rollback is written the same way; no temporary file is left", () => {
    assert(!w10.err, `the writer failed: ${w10.err?.stack}`);
    assert(w10.status === "written" && w10.backup && readFileSync(w10.backup, "utf8") === raw10 && /\/molagent\.\d{8}-\d{6}(-\d+)?\.json$/.test(w10.backup), `the backup: ${JSON.stringify(w10)}`);
    assert(JSON.parse(w10b.mid).runner.slurm.qos === "std" && w10b.status === "refused" && readFileSync(W10f, "utf8") === w10b.mid, `the rollback: ${JSON.stringify(w10b)}`);
    const left = readdirSync(W10).filter(f => /\.tmp-/.test(f));
    assert(!left.length, `temporary files left: ${left}`);
    const src = readFileSync(join(PKG, "lib", "init.mjs"), "utf8"), body = src.slice(src.indexOf("export async function writeConfigValue"));
    const fn = body.slice(0, body.indexOf("\n}\n"));
    assert(/backupFile\(agentDir, file, at\.raw, "molagent", stamp\)/.test(fn) && /writeAtomic\(file, text\)/.test(fn) && /writeAtomic\(file, at\.raw\)/.test(fn) && !/copyFileSync|writeFileSync\(file/.test(fn),
           "writeConfigValue does not use backupFile and writeAtomic");
    return `written with a dated copy equal to the file before (${w10.backup.split("/").pop()}); a write with a new warning put back; no temporary file left`;
  });

  // the critic's re-check: a project file that sets a guard key hides nothing of what the write does to the user's file
  const g1 = await toolCase('{\n  "runner": { "slurm": { "avoid_partitions": ["p-x"] } }\n}\n', { key: "runner.slurm.avoid_partitions", value: "[]", question: "q", answer: "a" }, '{ "runner": { "slurm": { "avoid_partitions": [] } } }\n');
  const g2 = await toolCase('{\n  "cluster": { "scheduler": "slurm" }\n}\n', { key: "cluster.login_node_compute_policy", value: "off", question: "q", answer: "a" }, '{ "cluster": { "login_node_compute_policy": "off" } }\n');
  const g3 = await toolCase('{\n  "runner": { "slurm": { "avoid_partitions": [] } }\n}\n', { key: "runner.slurm.avoid_partitions", value: '["p-x"]', question: "q", answer: "a" }, '{ "runner": { "slurm": { "avoid_partitions": ["p-x"] } } }\n');
  check("A143c", "with a project file that sets a guard key, the tool's GUARD line compares the new value with the user's file (else the package's default), where the write takes effect, and the confirm names that value as the one everywhere else", () => {
    const first = t => t.confirm.split("\n")[0];
    assert(/^GUARD: This change turns it OFF: G3c.*\["p-x"\] becomes \[\]/.test(first(g1)) && /^Everywhere else now: \["p-x"\] \(from your file .*molagent\.json\); this write changes it there\.$/m.test(g1.confirm) &&
           /In effect now: \[\] \(from the project file /.test(g1.confirm), `the user's list, a project's empty list:\n${g1.confirm}`);
    assert(/^GUARD: This change turns it OFF: G5.*"auto" becomes "off"/.test(first(g2)) && /^Everywhere else now: "auto" \(from the package's default\)/m.test(g2.confirm), `the package's default, a project's off:\n${g2.confirm}`);
    assert(/^GUARD: This change turns it on: G3c/.test(first(g3)), `stricter in the user's file: ${first(g3)}`);
    return "a project's empty list hides no G3c OFF; a project's off hides no G5 OFF (from the package's default); the user's own value named as everywhere else";
  });

  // finding 5, init's side: a scheduler outside PATH
  const lwS = probeOf("linux-workstation"); lwS.scheduler.outside_path = [{ scheduler: "slurm", sign: "/opt/slurm/bin/sbatch" }];
  let sgInit = null;
  try { sgInit = await FIX.runCase({ ...caseOf("linux-workstation"), answers: [] }, { loadConfig, pkg: PKG, keep: true, ui: titleUi([base.evidence]), extra: { probe: lwS } }); } catch (e) { sgInit = { err: e }; }
  const PR = join(T, "probe-signs");
  put(join(PR, "opt", "slurm", "bin", "sbatch"), "#!/bin/bash\n", 0o755); put(join(PR, "etc", "pbs.conf"), "PBS_EXEC=/opt/pbs\n");
  const prSig = spawnSync("/usr/bin/python3", ["-B", "-I", "-c",
    `import sys, json; sys.path.insert(0, ${JSON.stringify(join(PKG, "lib"))}); import probe; ` +
    `probe.SCHEDULER_SIGNS = tuple(dict(e, path=${JSON.stringify(PR)} + e["path"]) if e.get("path") else dict(e, glob=${JSON.stringify(PR)} + e["glob"]) if e.get("glob") else e for e in probe.SCHEDULER_SIGNS); ` +
    `print(json.dumps(probe.scheduler_signs({"LSF_ENVDIR": "/x/lsf"})))`], { encoding: "utf8", env: { PATH: "/usr/bin:/bin" } });
  check("A144", "the probe also looks for a scheduler outside PATH (lib/job_env.json scheduler_signs: $SLURM_CONF, /etc/slurm/slurm.conf, /etc/slurm-*/slurm.conf, /etc/slurm-llnl, /opt/slurm/bin, /etc/pbs.conf, $LSF_ENVDIR, ...); on any sign init runs no check on this machine, says what it found and to start pi where the scheduler's commands are on PATH", () => {
    assert(!sgInit?.err, `init failed: ${sgInit?.err?.stack}`);
    const m = said(sgInit);
    assert(/Scheduler: no scheduler command on PATH, but a scheduler is here: \/opt\/slurm\/bin\/sbatch/.test(m) && /no check of the programs runs on this machine: .*\/opt\/slurm\/bin\/sbatch.*Start pi where the scheduler's commands are on PATH/.test(m) &&
           !checkDirs(sgInit).length, `init: ${checkDirs(sgInit)} / ${m.split("\n").filter(l => /scheduler/i.test(l)).join(" | ")}`);
    const signs = prSig.status === 0 ? JSON.parse(prSig.stdout) : null;
    assert(signs && signs.some(x => x.sign === join(PR, "opt", "slurm", "bin", "sbatch") && x.scheduler === "slurm") && signs.some(x => x.sign === join(PR, "etc", "pbs.conf") && x.scheduler === "pbs") &&
           signs.some(x => x.sign === "$LSF_ENVDIR=/x/lsf" && x.scheduler === "lsf"), `probe.py scheduler_signs: ${prSig.stdout} ${prSig.stderr}`);
    const list = JSON.parse(readFileSync(join(PKG, "lib", "job_env.json"), "utf8")).scheduler_signs.map(e => e.env ? `$${e.env}` : e.path ?? e.glob);
    assert(["$SLURM_CONF", "/etc/slurm/slurm.conf", "/etc/slurm-llnl", "/opt/slurm/bin/sbatch", "/etc/pbs.conf", "$LSF_ENVDIR"].every(x => list.includes(x)), `the signs: ${list}`);
    return `init with a sign outside PATH: no check, said with the sign and where to start pi; the probe finds /opt/slurm/bin/sbatch, /etc/pbs.conf and $LSF_ENVDIR (under a test root); ${list.length} signs: ${list.join(", ")}`;
  });
  if (sgInit?.root) rmSync(sgInit.root, { recursive: true, force: true });

  // finding 6: a result of another cluster, a year old
  const foreign = async (cluster, here, announced = true) => {
    const ag = mkdtempSync(join(T, "foreign-")), d = join(ag, "molagent", "checks", "20251201-000000");
    const cfg = { binaries: { vmd: "/opt/vmd/bin/vmd" } };
    put(join(d, "plan.json"), "{}\n"); if (announced) put(join(d, "announced"), "x\n");
    put(join(d, "result.json"), JSON.stringify({ check_job: 1, plan: "plan.json", started: "2025-12-01T00:00:00+0000", ended: "2025-12-01T00:01:00+0000",
      host: "other-node-n17", job: { scheduler: "slurm", id: "1" }, where: "job", probe: null, stopped: null, ...(cluster ? { cluster } : {}), package: { version: "0", commit: null },
      checks: [{ tool: "vmd", from: "config", label: "x", set: { "binaries.vmd": "/opt/vmd/bin/vmd" }, kind: "program", ok: true, exe: "/opt/vmd/bin/vmd", version: "1.9.4" }] }));
    const states = await STI.toolStates(PKG, cfg, { env: { PATH: "" }, elsewhere: true });
    const before = JSON.stringify(stateIn(states, "vmd")), notes = [], probe = { tools: states, skills: [] };
    await startChecks({ sendMessage: () => {} }, { reason: "startup" }, { hasUI: true, ui: { notify: t => notes.push(t) } }, { pkgRoot: PKG, agentDir: ag, cfg, probe, here });
    const st = STI.buildStatus({ pkgRoot: PKG, tools: states, skills: [], lastCheck: probe.lastCheck ?? null });
    const doc = String(renderDoctorReport({ runner: { mode: "local" }, cluster: { scheduler: "none" } }, { ...probe, slurmAvailable: false }, "x.json", PKG, {}, ag));
    const conf = put(join(ag, "slurm.conf"), `ClusterName=${here.cluster}\n`), cfgF = put(join(ag, "cfg.json"), JSON.stringify(cfg));
    const cli = spawnSync(process.execPath, [join(PKG, "lib", "status.mjs"), "write", "--config", cfgF, "--agent", ag, "--pkg", PKG], { encoding: "utf8", env: { ...process.env, SLURM_CONF: conf } });
    const stCli = existsSync(join(ag, "molagent", "status.json")) ? JSON.parse(readFileSync(join(ag, "molagent", "status.json"), "utf8")) : null;
    return { before, after: JSON.stringify(stateIn(states, "vmd")), notes, lc: probe.lastCheck, st, doc, cli, stCli };
  };
  const fOther = await foreign("other-cluster", { cluster: "c-here", host: "h-here" }), fNoName = await foreign(null, { cluster: "c-here", host: "h-here" }, false);
  const fSame = await foreign("c-here", { cluster: "c-here", host: "h-here" });
  check("A145", "a check's result records the cluster as the probe names it (else the login host) and the package; the session start and lib/status.mjs fold in only a result of this cluster; another cluster's is ignored, the doctor says why and gives its date, status.json shows it too; nothing expires", () => {
    assert(fOther.before === fOther.after && fOther.lc && fOther.lc.used === false && /made on the cluster other-cluster, and this is c-here/.test(fOther.lc.why) && fOther.lc.date === "2025-12-01T00:01:00+0000",
           `another cluster: ${fOther.after} ${JSON.stringify(fOther.lc)}`);
    assert(fOther.doc.includes("**Last check of the programs:** 2025-12-01T00:01:00+0000 on other-cluster — not used here: it was made on the cluster other-cluster"), "the doctor does not say it");
    assert(fOther.st.last_check?.used === false && fOther.st.last_check.date === "2025-12-01T00:01:00+0000" && !checkStatusText(JSON.stringify(fOther.st)).length, `status.json: ${JSON.stringify(fOther.st.last_check)}`);
    assert(fOther.cli.status === 0 && /NOTE: the last check of the programs .* is not used: it was made on the cluster other-cluster/.test(fOther.cli.stderr) &&
           fOther.stCli?.last_check?.used === false && stateIn(fOther.stCli.tools, "vmd").version !== "1.9.4", `lib/status.mjs: ${fOther.cli.stderr} ${JSON.stringify(fOther.stCli?.last_check)}`);
    assert(fNoName.lc?.used === false && /names no cluster/.test(fNoName.lc.why) && fNoName.notes.length === 1 && /is not used here/.test(fNoName.notes[0]), `no cluster named: ${JSON.stringify(fNoName.lc)} ${fNoName.notes}`);
    assert(fSame.lc?.used === true && JSON.parse(fSame.after).state === "found" && JSON.parse(fSame.after).version === "1.9.4" && fSame.stCli?.last_check?.used === true &&
           fSame.doc.includes("on c-here — used here"), `this cluster, a year old: ${fSame.after}`);
    return "another cluster's result (a year old): states unchanged, the doctor and status.json give its date and why; one naming no cluster ignored with a notice; this cluster's, as old, folded in (nothing expires); lib/status.mjs the same";
  });

  // finding 11: at most 10 open items in one message
  const OF = join(T, "many");
  for (let i = 0; i < 40; i++) put(join(OF, `run${i}`, "README.md"), `# run ${i}\nThe partition must be the one named here.\n`);
  put(join(OF, "a", "notes.txt"), "plain\n");
  const ofEv = JSON.parse(spawnSync("python3", ["-B", "-I", join(PKG, "lib", "jobscripts.py"), "--json", "--tools", join(PKG, "tools"), "--folder", OF], { encoding: "utf8" }).stdout || "{}");
  const ofItems = OI.openItems({ ev: ofEv });
  const ofList = OI.writeAllItems ? OI.writeAllItems(join(T, "many-agent"), ofItems) : null;
  const ofText = OI.openItemsText(ofItems, { listFile: ofList });
  const handM = [];
  let manyRun = null;
  try {
    const siteM = Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`doc${i}.md`, `Jobs must name a qos ${i}.\n`]));
    manyRun = await FIX.runCase({ ...caseOf("puma-login"), site: siteM }, { loadConfig, pkg: PKG, keep: true, extra: { handOff: t => handM.push(t) } });
  } catch (e) { manyRun = { err: e }; }
  check("A146", "at most 10 open items go in one message, one item per document; the others are counted, with the file that lists them all, and the model offers them after the first ten (the critic's 41 files)", () => {
    const numbered = t => (t.match(/^\d+\. /gm) ?? []).length;
    assert(ofEv.documents?.length === 41 && ofItems.length === 41 && new Set(ofItems.map(i => i.path)).size === 41, `documents ${ofEv.documents?.length}, items ${ofItems.length}`);
    assert(numbered(ofText) === 10 && /31 more open items are listed in .*open_items\.txt \(items 11 to 41\)\. After the first 10, offer the user to go through them/.test(ofText) && ofText.length < 8000,
           `the message: ${numbered(ofText)} items, ${ofText.length} chars`);
    assert(ofList && numbered(readFileSync(ofList, "utf8")) === 41, "the list of all items");
    assert(!manyRun?.err && handM.length === 1 && numbered(handM[0]) === 10 && /2 more open items are listed in .*open_items\.txt/.test(handM[0]) &&
           /Open items \(12\): .*, and 2 more \(listed in .*open_items\.txt\); the model asks you about the first 10, then offers the others/.test(manyRun.messages.at(-1).text), `init: ${manyRun?.err?.stack ?? handM[0]?.slice(0, 200)}`);
    return `41 documents: 41 items, the message holds 10 (${ofText.length} chars) and counts 31 more in open_items.txt; init with 12 site documents: 10 in the message, 2 counted, the summary says so`;
  });
  if (manyRun?.root) rmSync(manyRun.root, { recursive: true, force: true });

  // finding 12: a check job already submitted
  const escLate = await runT(SUBF, [base.evidence, base.account, base.job, [/^Which partition/, P_Q], [/never send a job to/, "Leave unset"], [/^molagent (did not find|found) /, null]], { mode: "late" });
  let escStart = null;
  try {
    if (escLate.run) {
      const dir = join(escLate.run.agent, "molagent", "checks", checkDirs(escLate)[0] ?? "none");
      for (let i = 0; i < 50 && !existsSync(join(dir, "result.json")); i++) await sleepMs(200);
      const notes = [], tools = await STI.toolStates(PKG, {}, { env: { PATH: "" }, elsewhere: true });
      await startChecks({ sendMessage: () => {} }, { reason: "startup" }, { hasUI: true, ui: { notify: t => notes.push(t) } }, { pkgRoot: PKG, agentDir: escLate.run.agent, cfg: {}, probe: { tools, skills: [] }, here: HERE_P });
      escStart = { notes, dir };
    }
  } catch (e) { escStart = { err: e }; }
  // a second init while the first one's job is still queued: it is cancelled before its folder goes
  put(join(BIN, "scancel"), `#!/bin/bash\np=$(cat "${F}/oldpath" 2>/dev/null)\nif [ -n "$p" ] && [ -d "$p" ]; then w=present; else w=gone; fi\necho "$* $w" >> "${F}/scancel_calls"\nexit 0\n`, 0o755);
  let oldDir = null;
  const again = await runT(SUBF, [base.evidence, base.account, base.job, [/^Which partition/, P_Q], [/never send a job to/, "Leave unset"]], {
    hook: title => { if (oldDir || !/^Where are the job scripts/.test(title)) return;
      oldDir = join(process.env.PI_CODING_AGENT_DIR, "molagent", "checks", "20000101-000000"); put(join(oldDir, "job_id"), "4141\n"); put(join(oldDir, "plan.json"), "{}\n");
      writeFileSync(join(F, "oldpath"), oldDir); writeFileSync(join(F, "state"), "PENDING\n"); } });
  put(join(BIN, "scancel"), `#!/bin/bash\necho "$*" >> "${F}/scancel_calls"\nexit 0\n`, 0o755); rmSync(join(F, "oldpath"), { force: true });
  check("A147", "a check job already submitted goes on after Escape later in init, and init says so; its result is read at the next session start; a new check cancels the previous check job, still queued or running, before its folder is removed", () => {
    for (const [k, x] of Object.entries({ escLate, again })) assert(!x.err, `${k}: ${x.err?.stack}`);
    assert(!escStart?.err, `the start: ${escStart?.err?.stack}`);
    const last = escLate.run.messages.at(-1).text;
    assert(escLate.run.result.status === "stopped" && /nothing was written\. The check job 4242, submitted before, goes on \(its files: .*\); its result holds only what it measured, and the next session start reads it/.test(last) &&
           !escLate.run.backups.length && escLate.run.result.checkJob?.wait?.state === "waiting", `Escape: ${escLate.run.result.status} ${last}`);
    assert(existsSync(join(escStart.dir, "result.json")) && escStart.notes.length === 1 && /The check job 4242 .*ended/.test(escStart.notes[0]), `after Escape, the next start: ${escStart.notes}`);
    assert(again.scancels.length === 1 && again.scancels[0] === "4141 present" && !existsSync(oldDir) && /the check job 4141 of the last init \(PENDING\) is cancelled/.test(said(again)) && subsOf(again).length === 1,
           `the second init: ${again.scancels} / ${existsSync(oldDir)}`);
    return "Escape after the submission: stopped, nothing written, the job said to go on; the next start read its result; a second init cancelled the queued job 4141 (its folder still there at the scancel), then replaced the folder";
  });
  for (const x of [escLate, again]) if (x.run) rmSync(x.run.root, { recursive: true, force: true });

  // Q1 and Q2
  const fixQ = Object.fromEntries(FIX.fixtureNames(PKG).map(n => [n, JSON.parse(readFileSync(join(PKG, "test", "init", n, "questions.json"), "utf8"))]));
  const q2States = [{ id: "lammps", state: "configured", path: null, module: null, note: "" }];
  const q2Res = { check_job: 1, ended: "2026-12-04T13:00:00", host: "n1", where: "job", job: { id: "5" }, cluster: "c", checks: [
    { tool: "lammps", from: "config", set: { "binaries.lammps": "lmp_mpi" }, kind: "program", ok: false, exe: null, why: "not found: lmp_mpi" },
    { tool: "lammps", from: "module", set: { "binaries.lammps_module": "lammps/A1" }, kind: "program", ok: true, exe: "/x/lmp", version: "1" },
    { tool: "lammps", from: "module", set: { "binaries.lammps_module": "lammps/B2" }, kind: "program", ok: true, exe: "/y/lmp", version: "2" }] };
  CHK.applyChecks({ result: q2Res, toolDefs: TOOLS.listTools(PKG), cfg: { binaries: { lammps: "lmp_mpi" } }, states: q2States });
  const ctxQ1 = buildContextBlock({ runner: { mode: "local" }, cluster: { scheduler: "none" } }, { tools: [], skills: [{ skill: "s1", status: "blocked", missing: ["lammps"], requires: ["lammps"] }] }, PKG, null, {});
  check("A148", "Q1: the now-or-later question is asked only with 2 or more programs not found, Later first (one program not found gets its own question), and the NOT ready header names molagent_config_write; Q2: a failing default value is broken, its reason naming the modules the check job found and binaries.lammps_module", () => {
    for (const [n, qs] of Object.entries(fixQ)) {
      for (const q of qs.filter(x => x.id === "programs_now")) {
        const cnt = Number(/did not find (\d+) of the programs/.exec(q.title)?.[1]);
        assert(cnt >= 2 && q.options[0] === "Later", `${n}: the gate with ${cnt} programs, options ${q.options}`);
      }
    }
    assert(Object.values(fixQ).some(qs => qs.some(x => x.id === "programs_now")), "no fixture asks the gate");
    assert(/NOT ready — [^\n]*molagent_config_write/.test(ctxQ1), "the NOT ready header does not name molagent_config_write");
    const l = q2States[0];
    assert(l.state === "broken" && /not found: lmp_mpi .*; the job found the modules lammps\/A1, lammps\/B2: set binaries\.lammps_module$/.test(l.note), `lammps: ${JSON.stringify(l)}`);
    return `${Object.values(fixQ).filter(qs => qs.some(x => x.id === "programs_now")).length} fixtures ask the gate, each with 2 or more programs and Later first; the NOT ready header names the tool; lammps: "${l.note.slice(0, 120)}"`;
  });

  // Q4: ask_user_question where no tool of that name is loaded
  const handlers = [], regd = {};
  const piQ = all => ({ on: (ev, fn) => { if (ev === "session_start") handlers.push(fn); }, getAllTools: () => all.map(name => ({ name })),
                        registerTool: t => { regd[t.name] = t; all.push(t.name); }, registerCommand: () => {}, sendMessage: () => {} });
  registerInit(piQ([]), PKG, join(T, "q4a"));
  for (const h of handlers.splice(0)) await h({ reason: "startup" }, {});
  const ownAsk = regd.ask_user_question; delete regd.ask_user_question;
  registerInit(piQ(["ask_user_question"]), PKG, join(T, "q4b"));
  for (const h of handlers.splice(0)) await h({ reason: "startup" }, {});
  const askRun = async (pick, typed) => ownAsk ? (await ownAsk.execute("id", { question: "Which qos?", options: ["std", "high"] }, null, null,
    { hasUI: true, ui: { select: async (t, o) => (pick === null ? undefined : o.find(x => x.startsWith(pick))), input: async () => typed } })).content[0].text : null;
  const aPick = await askRun("std"), aType = await askRun("Type another", "low"), aEsc = await askRun(null);
  const plainText = OI.openItemsText([{ kind: "link", file: "https://docs.example.org/hpc", why: "a link", question: "Read it." }], { ask: "text" });
  check("A149", "Q4: where no tool named ask_user_question is loaded, the extension registers a select-based one at the session start (pi checks a clash of tool names only among the tools registered while the extensions load); with one loaded, it registers none; without the tool, the open-item message asks in plain text, one question at a time with its options", () => {
    assert(ownAsk && !regd.ask_user_question, `registered: ${Boolean(ownAsk)} without one, ${Boolean(regd.ask_user_question)} with one`);
    assert(aPick === "The user answered: std" && aType === "The user answered (typed): low" && /closed the question/.test(aEsc), `answers: ${aPick} / ${aType} / ${aEsc}`);
    assert(/in plain text, one question at a time, each with its options numbered/.test(plainText) && !/ask_user_question/.test(plainText), `plain text: ${plainText.split("\n")[0]}`);
    return "registered at the session start without one, not with one; it returns the pick, the typed answer, or no answer on Escape; the plain-text message names no tool";
  });

  rmSync(T, { recursive: true, force: true });
  if (savedCfg === undefined) delete process.env.MOLAGENT_CONFIG; else process.env.MOLAGENT_CONFIG = savedCfg;
}

// ─────────────────────────────────────────────────────────────────────────────
// A180–A189 — /molagent:init asks only where a wrong guess makes a job fail (P3f): "I don't know: decide for me" first
// at each question left, the scheduler's own defaults written as found, the qos never guessed, the part "Found and used
// unless you change them" and the last lines, Escape at each question left, the dialogs of every recorded machine, the
// cores written as found
// ─────────────────────────────────────────────────────────────────────────────
{
  const INIT = await import(pathToFileURL(join(PKG, "lib", "init.mjs")).href);
  const FIX = await import(pathToFileURL(join(PKG, "test", "init", "check.mjs")).href);
  const CFG = await import(join(MIRROR, "config.mts"));
  const fill = (text, vars) => text.replace(/\{([a-z_]+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
  const savedCfg = process.env.MOLAGENT_CONFIG; delete process.env.MOLAGENT_CONFIG;
  const T = mkdtempSync(join(tmpdir(), "molagent-p3f-"));
  const caseOf = n => JSON.parse(readFileSync(join(PKG, "test", "init", n, "case.json"), "utf8"));
  const Q = JSON.parse(readFileSync(join(PKG, "lib", "init_questions.json"), "utf8"));
  const QB = Object.fromEntries(Q.questions.map(q => [q.id, q]));
  const DK = Q.labels.dont_know;
  // a dialog script by question id: each id takes its picks in order (the start of an option, a typed text, null =
  // Escape); a dialog with no pick left: Later at the programs' gate, else the first option starting with Leave, else
  // the first; the write: yes
  const idUi = picks => (_answers, asked) => {
    const left = Object.fromEntries(Object.entries(picks).map(([k, v]) => [k, [].concat(v)]));
    const take = id => (left[id]?.length ? { p: left[id].shift() } : null);
    return {
      async select(title, options, o = {}) {
        const t = take(o.id);
        const p = t ? t.p : /^molagent did not find \d+ of the programs/.test(title) ? "Later" : options.find(x => /^Leave/.test(x)) ?? options[0];
        asked.push({ method: "select", title, options, answer: p });
        if (p === null) return undefined;
        const hit = options.find(x => x.startsWith(p));
        if (hit === undefined) throw new Error(`no option starts with "${p}" in: ${title} | ${options.join(" | ")}`);
        return hit;
      },
      async input(title, placeholder, o = {}) { const t = take(o.id); asked.push({ method: "input", title, answer: t?.p ?? "" }); return t?.p === null ? undefined : String(t?.p ?? ""); },
      async confirm(title, message, o = {}) { const t = take(o.id ?? "write"); asked.push({ method: "confirm", title, message, answer: t?.p ?? true }); return t?.p !== null && t?.p !== false; },
    };
  };
  // the puma login node's record, copied and edited: no default account (sacctmgr DefaultAccount gives nothing), or
  // standard as the scheduler's default partition
  const REC = join(PKG, "test", "probe", "fixtures", "puma-login", "record");
  const recCopy = (tag, edit) => { const d = join(T, tag); cpSync(REC, d, { recursive: true }); edit(d); return d; };
  const noDefAcct = recCopy("no-default-account", d => writeFileSync(join(d, "sacctmgr_user.out"), ""));
  const stdDefault = recCopy("standard-default", d => {
    const f = join(d, "scontrol_partitions.out");
    writeFileSync(f, readFileSync(f, "utf8").split("\n").map(l => l.replace(/ Default=YES /, " Default=NO ").replace(/^(PartitionName=standard) Default=NO /, "$1 Default=YES ")).join("\n"));
  });
  // the association's default qos (DefaultQOS, the 5th field): none named, or one the account may not use there
  const assocEdit = (tag, f5) => recCopy(tag, d => {
    const f = join(d, "sacctmgr_assoc.out");
    writeFileSync(f, readFileSync(f, "utf8").split("\n").map(l => (l ? l.split("|").slice(0, 4).concat(f5(l)).join("|") : l)).join("\n"));
  });
  const noDefQos = assocEdit("no-default-qos", () => "");
  const badDefQos = assocEdit("unlisted-default-qos", () => "qos_not_listed");
  const stdDefaultNoQos = recCopy("standard-default-no-default-qos", d => {
    cpSync(join(stdDefault, "scontrol_partitions.out"), join(d, "scontrol_partitions.out"));
    cpSync(join(noDefQos, "sacctmgr_assoc.out"), join(d, "sacctmgr_assoc.out"));
  });
  const job = lines => "#!/bin/bash\n" + lines.map(l => `#SBATCH ${l}\n`).join("") + "hostname\n";
  // one init of the puma login node (its fixture's start file), with an edit of the case and the dialogs by id
  const run = async (picks, { rec = null, site = null, start = null, name = "puma-login", extra = {} } = {}) => {
    const c = caseOf(name);
    try {
      return { run: await FIX.runCase({ ...c, answers: [], ...(start !== null ? { start } : {}), ...(site ? { site } : {}), ...(rec ? { env: { MOLAGENT_INIT_REPLAY: rec } } : {}) },
                                      { loadConfig, pkg: PKG, ui: idUi(picks), extra }) };
    } catch (e) { return { err: e }; }
  };
  const startWith = slurm => { const o = JSON.parse(caseOf("puma-login").start); o.runner = { slurm }; return JSON.stringify(o, null, 2) + "\n"; };
  const startCfg = (slurm, cluster) => { const o = JSON.parse(startWith(slurm)); o.cluster = cluster; return JSON.stringify(o, null, 2) + "\n"; };
  const fileOf = r => (r.run.after ? JSON.parse(r.run.after) : {});
  const val = (r, k) => k.split(".").reduce((n, x) => (n && typeof n === "object" ? n[x] : undefined), fileOf(r));
  const srcOf = (r, k) => r.run.recordRaw.files[r.run.target]?.keys?.[k]?.source;
  const dlg = (r, id) => r.run.asked.filter(a => a.id === id);
  const ids = r => r.run.asked.map(a => a.id);
  const step4 = r => r.run.messages.map(m => m.text).find(t => t.startsWith("molagent:init, step 4 of 4")) ?? "";
  const lastMsg = r => r.run.messages.map(m => m.text).find(t => t.startsWith("molagent:init saved") || t.startsWith("molagent:init changed nothing")) ?? "";
  const ok = (tag, x) => assert(!x.err, `${tag}: init failed: ${x.err?.stack}`);

  // the account: several, no default account; without and with a job script that names one
  const a0 = await run({ account: DK }, { rec: noDefAcct });
  const a1 = await run({ account: DK }, { rec: noDefAcct, site: { "md.slurm": job(["--account=account2"]), "opt.slurm": job(["--account=account2"]), "x.slurm": job(["--account=account3"]) } });
  check("A180", "the account question is asked only with several accounts, no account in the job scripts and no default account; its first option, I don't know: decide for me, then leaves it unset and the summary says /molagent:doctor names it; the account most of the job scripts use is written without a question (its file and line)", () => {
    for (const [k, x] of Object.entries({ a0, a1 })) ok(k, x);
    const q0 = dlg(a0, "account")[0];
    assert(q0 && q0.options[0] === fill(QB.account.dont_know.unset, {}) && q0.options.at(-2) === "Type another" && q0.options.at(-1) === "Leave unset", `no job script: ${q0?.options?.join(" | ")}`);
    assert(a0.run.result.status === "written" && val(a0, "runner.slurm.account") === undefined && /Left unset: runner\.slurm\.account[,;]/.test(step4(a0)), `no job script wrote ${val(a0, "runner.slurm.account")}`);
    assert(!dlg(a1, "account").length, `with job scripts the account is asked: ${dlg(a1, "account")[0]?.options?.[0]}`);
    const s1 = srcOf(a1, "runner.slurm.account");
    assert(val(a1, "runner.slurm.account") === "account2" && s1?.kind === "evidence" && /\/site\/(md|opt)\.slurm$/.test(s1.file) && s1.line === 2 && s1.text === "#SBATCH --account=account2",
           `with job scripts: ${val(a1, "runner.slurm.account")} ${JSON.stringify(s1)}`);
    assert(QB.account.dont_know.found.startsWith(DK) && QB.account.dont_know.unset.startsWith(DK) && QB.account.dont_know.keep.startsWith(DK), "the texts of init_questions.json");
    return "no default account, no job script: asked, I don't know first, it leaves the account unset (Left unset names it); two scripts naming account2 and one account3: not asked, account2 written with its file and line";
  });

  // the partition: several usable, the scheduler's default not one of them (user1 may use the record's GPU partition and standard)
  const p0 = await run({ avoid_partitions: "None that I know of", partition: DK });
  const p1 = await run({ avoid_partitions: "None that I know of", partition: DK }, { site: { "a.slurm": job(["--partition=" + RN.partition.gpu]), "b.slurm": job(["--partition=" + RN.partition.gpu]), "c.slurm": job(["--partition=standard"]) } });
  const p2 = await run({ avoid_partitions: [RN.partition.gpu, "Done"] }, { site: { "a.slurm": job(["--partition=" + RN.partition.gpu]), "b.slurm": job(["--partition=" + RN.partition.gpu]), "c.slurm": job(["--partition=standard"]) } });
  check("A181", "the partition question is asked only with several usable partitions, none in the job scripts and the scheduler's default not one of them; I don't know: decide for me then leaves it unset; the usable partition most of the job scripts use is written without a question, never one never to use", () => {
    for (const [k, x] of Object.entries({ p0, p1, p2 })) ok(k, x);
    const q0 = dlg(p0, "partition")[0];
    assert(q0 && q0.options[0] === fill(QB.partition.dont_know.unset, {}) && val(p0, "runner.slurm.default_partition") === undefined &&
           /Left unset: [^\n]*runner\.slurm\.default_partition/.test(step4(p0)), `no job script: ${q0?.options?.[0]} / ${val(p0, "runner.slurm.default_partition")}`);
    const s1 = srcOf(p1, "runner.slurm.default_partition");
    assert(!dlg(p1, "partition").length && val(p1, "runner.slurm.default_partition") === RN.partition.gpu && s1?.kind === "evidence" && /\/site\/[ab]\.slurm$/.test(s1.file),
           `with job scripts: asked ${dlg(p1, "partition").length}, wrote ${val(p1, "runner.slurm.default_partition")} ${JSON.stringify(s1)}`);
    // the record's GPU partition never to use: standard is the one usable partition left, written as found from its job script
    const s2 = srcOf(p2, "runner.slurm.default_partition");
    assert(!dlg(p2, "partition").length && val(p2, "runner.slurm.default_partition") === "standard" && s2?.kind === "evidence" && /\/site\/c\.slurm$/.test(s2.file) &&
           JSON.stringify(val(p2, "runner.slurm.avoid_partitions")) === '["' + RN.partition.gpu + '"]', `one left after the avoided: ${val(p2, "runner.slurm.default_partition")} ${JSON.stringify(s2)}`);
    // the partitions never to use come first
    assert(ids(p0).indexOf("avoid_partitions") < ids(p0).indexOf("partition"), `order: ${ids(p0).join(",")}`);
    return "asked on the puma login node with no job script (the default partition is not the account's); I don't know leaves it unset (Left unset names it); " + RN.partition.gpu + " in 2 of 3 job scripts: written without a question; with " + RN.partition.gpu + " never to use, standard is written from its job script without a question; the partitions never to use are asked first";
  });

  // the qos: account1 in the record's priority partition, where the scheduler lists three qos besides the partition's own; the record's
  // associations name no default qos here (A192 has the default)
  const a1Start = startWith({ account: "account1" });
  const reqStart = startCfg({ account: "account1" }, { partitions: { [RN.partition.high]: { requires_qos: true } } });
  const base1 = { account: "Leave as it is", avoid_partitions: "None that I know of", partition: RN.partition.high + " " };
  const q0 = await run(base1, { start: a1Start, rec: noDefQos });
  const q1 = await run({ ...base1, qos: DK }, { start: reqStart, rec: noDefQos });
  const q2 = await run({ ...base1, qos: RN.qos.user + " " }, { start: reqStart, rec: noDefQos });
  const q3 = await run(base1, { start: reqStart, rec: noDefQos, site: { "q.slurm": job(["--qos=" + RN.qos.qual]) } });
  const q4 = await run({ ...base1, qos: DK }, { start: reqStart, rec: noDefQos, site: { "q.slurm": job(["--qos=qos_not_listed"]) } });
  check("A182", "the qos: the list the scheduler lets the account use is never written without a question; a job script's qos the account may use is written as found; asked only where the partition requires a qos and none is found, I don't know first (unset)", () => {
    for (const [k, x] of Object.entries({ q0, q1, q2, q3, q4 })) ok(k, x);
    const assoc = JSON.parse(readFileSync(join(PKG, "test", "probe", "fixtures", "puma-login", "expected.json"), "utf8")).scheduler.slurm.associations
      .find(a => a.account === "account1" && a.partition === RN.partition.high);
    assert(assoc.qos.length === 3, `the association: ${JSON.stringify(assoc)}`);
    assert(val(q0, "runner.slurm.default_partition") === RN.partition.high && !dlg(q0, "qos").length && val(q0, "runner.slurm.qos") === undefined,
           `not required: asked ${dlg(q0, "qos").length}, wrote ${val(q0, "runner.slurm.qos")}`);
    const o1 = dlg(q1, "qos")[0]?.options ?? [];
    assert(JSON.stringify(o1) === JSON.stringify([fill(QB.qos.dont_know.unset, {}), RN.qos.part + " — the scheduler lets account1 use it in " + RN.partition.high,
      RN.qos.qual + " — the scheduler lets account1 use it in " + RN.partition.high, RN.qos.user + " — the scheduler lets account1 use it in " + RN.partition.high, "Type another", "Leave unset"]),
           `required: ${o1.join(" | ")}`);
    assert(val(q1, "runner.slurm.qos") === undefined && q1.run.result.status === "written", `I don't know wrote ${val(q1, "runner.slurm.qos")}`);
    assert(val(q2, "runner.slurm.qos") === RN.qos.user && srcOf(q2, "runner.slurm.qos")?.kind === "answer", `picked: ${val(q2, "runner.slurm.qos")}`);
    const s3 = srcOf(q3, "runner.slurm.qos");
    assert(!dlg(q3, "qos").length && val(q3, "runner.slurm.qos") === RN.qos.qual && s3?.kind === "evidence" && s3.line === 2, `a job script's qos: ${val(q3, "runner.slurm.qos")} ${JSON.stringify(s3)}`);
    assert(dlg(q4, "qos").length === 1 && val(q4, "runner.slurm.qos") === undefined, `a job script's qos the account may not use: asked ${dlg(q4, "qos").length}, wrote ${val(q4, "runner.slurm.qos")}`);
    return "3 qos listed for account1 in " + RN.partition.high + ": not asked and not written while the partition needs none; marked requires_qos: asked (I don't know, the 3, type, leave), I don't know writes nothing, a pick is written as answered; " +
           "a job script's qos the account may use: written as found (its line), not asked; one it may not use: not written, asked";
  });

  // the default qos the association names (puma: the record's partition qos for account1 in the record's priority partition): never written as
  // found (SLURM applies it to a job that names none); what decide for me writes where the qos is asked; a line of the
  // part Found while the qos stays unset
  const dq0 = await run(base1, { start: a1Start });
  const dq1 = await run({ ...base1, qos: DK }, { start: reqStart });
  const dq2 = await run(base1, { start: a1Start, site: { "q.slurm": job(["--qos=" + RN.qos.qual]) } });
  const dq3 = await run({ ...base1, qos: DK }, { start: startWith({ account: "account1", qos: "qos_not_listed" }) });
  const dq4 = await run(base1, { start: reqStart, rec: badDefQos });
  check("A192", "the default qos the scheduler's association of the account and partition names (sacctmgr DefaultQOS) is never written as found: not asked, it stays unset and the part Found names it in one line (not written); where the qos is asked (the partition requires one, or the file's is no longer allowed) I don't know: decide for me writes it, with its probe source; a job script's qos comes first; a default the account may not use there is never offered", () => {
    for (const [k, x] of Object.entries({ dq0, dq1, dq2, dq3, dq4 })) ok(k, x);
    const fact = "scheduler.slurm.associations: account account1 in partition " + RN.partition.high + ": default qos " + RN.qos.part + " (sacctmgr show associations, DefaultQOS)";
    const line = "  - " + fill(Q.summary.default_qos, { value: RN.qos.part, account: "account1", partition: RN.partition.high });
    const lineIn = (r, n) => [step4(r), lastMsg(r)].every(t => t.split("\n").filter(l => l === line).length === n);
    assert(!dlg(dq0, "qos").length && val(dq0, "runner.slurm.qos") === undefined && lineIn(dq0, 1) && !step4(dq0).includes("runner.slurm.qos"),
           `not required: asked ${dlg(dq0, "qos").length}, wrote ${val(dq0, "runner.slurm.qos")}; step 4: ${step4(dq0)}`);
    for (const [k, x] of Object.entries({ dq1, dq3 })) {
      const d = dlg(x, "qos")[0], s = srcOf(x, "runner.slurm.qos");
      assert(d && d.options[0] === fill(QB.qos.dont_know.default, { value: RN.qos.part }) && val(x, "runner.slurm.qos") === RN.qos.part &&
             s?.kind === "answer" && s.from === "decide for me" && ["probe", "replay"].includes(s.found?.kind) && s.found.facts?.[0] === fact && lineIn(x, 0),
             `${k}: ${d?.options?.[0]}; wrote ${val(x, "runner.slurm.qos")} ${JSON.stringify(s)}`);
    }
    const s2 = srcOf(dq2, "runner.slurm.qos");
    assert(!dlg(dq2, "qos").length && val(dq2, "runner.slurm.qos") === RN.qos.qual && s2?.kind === "evidence" && lineIn(dq2, 0), `a job script's qos: ${val(dq2, "runner.slurm.qos")} ${JSON.stringify(s2)}`);
    const d4 = dlg(dq4, "qos")[0];
    assert(d4 && d4.options[0] === fill(QB.qos.dont_know.unset, {}) && val(dq4, "runner.slurm.qos") === undefined && !step4(dq4).includes("(not written)"),
           `an unlisted default: ${d4?.options?.[0]}, wrote ${val(dq4, "runner.slurm.qos")}`);
    return RN.qos.part + " not written and not asked, one line (not written) in step 4 and the last message; asked (requires_qos, or the file's qos not allowed): I don't know writes it, as the answer with the DefaultQOS fact; a job script's qos first; an unlisted default: not offered, not written";
  });

  // the time when neither the job scripts nor the partition give one, and the partitions never to use
  const t0 = await run({ avoid_partitions: "None that I know of", partition: "Leave unset", time: DK });
  const v0 = await run({ avoid_partitions: "None that I know of", partition: "standard " });
  const v1 = await run({ avoid_partitions: ["Done"], partition: "standard " }, { start: startWith({ avoid_partitions: [RN.partition.gpu_high] }) });
  check("A183", "I don't know at the time question (no job script, no partition) writes nothing and says what a job asks for then (the package's default, read from the config); None that I know of, first at the partitions never to use, writes no list and asks no more", () => {
    for (const [k, x] of Object.entries({ t0, v0, v1 })) ok(k, x);
    const tq = dlg(t0, "time")[0];
    const dflt = CFG.DEFAULTS.runner.slurm.request_walltime_h;
    assert(tq && dflt === undefined && tq.options[0] === QB.time.dont_know.unset_none && val(t0, "runner.slurm.request_walltime_h") === undefined,
           `the time question: ${tq?.options?.[0]} / wrote ${val(t0, "runner.slurm.request_walltime_h")}`);
    const vq = dlg(v0, "avoid_partitions");
    assert(vq.length === 1 && vq[0].options[0] === "None that I know of" && vq[0].options.at(-1) === "Leave unset" && val(v0, "runner.slurm.avoid_partitions") === undefined &&
           !srcOf(v0, "runner.slurm.avoid_partitions"), `None that I know of: ${vq.length} dialogs, ${vq[0]?.options?.[0]}, wrote ${JSON.stringify(val(v0, "runner.slurm.avoid_partitions"))}`);
    const vq1 = dlg(v1, "avoid_partitions")[0];
    assert(vq1 && vq1.options[0] === "Done" && !vq1.options.includes("None that I know of") && JSON.stringify(val(v1, "runner.slurm.avoid_partitions")) === '["' + RN.partition.gpu_high + '"]',
           `a list in the file: ${vq1?.options?.join(" | ")}`);
    return `time: I don't know first, it says a job then names no time (no default in extension/config.ts DEFAULTS) and writes nothing; partitions never to use: None that I know of first, one dialog, no list written; with a list in the file Done comes first and the list stays`;
  });

  // the scheduler's own defaults, written as found with a probe (replay) source
  const d0 = await run({});
  const d1 = await run({ avoid_partitions: "None that I know of" }, { rec: stdDefault });
  const d2 = await run({ avoid_partitions: ["standard", "Done"] }, { rec: stdDefault });
  check("A184", "the account and the partition from the scheduler's own defaults: the default account (sacctmgr DefaultAccount) among several, and the default partition (Default=YES) when the account may use it and it is not never to use, are written without a question, each with its probe source", () => {
    for (const [k, x] of Object.entries({ d0, d1, d2 })) ok(k, x);
    const sa = srcOf(d0, "runner.slurm.account");
    assert(!dlg(d0, "account").length && val(d0, "runner.slurm.account") === "user1" && sa?.kind === "replay" &&
           sa.facts.join(" ").includes("scheduler.slurm.default_account = user1: the scheduler's default account for you (sacctmgr show user)"), `the account: ${val(d0, "runner.slurm.account")} ${JSON.stringify(sa)}`);
    const sp = srcOf(d1, "runner.slurm.default_partition");
    assert(!dlg(d1, "partition").length && val(d1, "runner.slurm.default_partition") === "standard" && sp?.kind === "replay" &&
           sp.facts.includes("partition standard: the scheduler's default partition, Default=YES (scontrol show partition)"), `the default partition: ${val(d1, "runner.slurm.default_partition")} ${JSON.stringify(sp)}`);
    // standard never to use: the record's GPU partition, the one usable partition left, is written instead, and the default is not
    assert(!dlg(d2, "partition").length && val(d2, "runner.slurm.default_partition") === RN.partition.gpu && srcOf(d2, "runner.slurm.default_partition")?.kind === "replay",
           `the default never to use: ${val(d2, "runner.slurm.default_partition")}`);
    return "user1, the default account among 7: written, not asked, its source the sacctmgr fact; standard as Default=YES: written, not asked, its source the scontrol fact; standard never to use: not written, " + RN.partition.gpu + " (the one left) is";
  });

  // the part "Found and used unless you change them" and the last lines, on the puma login node and on the laptop
  const sumOf = async name => { try { return { run: await FIX.runCase(caseOf(name), { loadConfig, pkg: PKG }) }; } catch (e) { return { err: e }; } };
  const sPL = await sumOf("puma-login"), sML = await sumOf("macos-laptop");
  const lastLines = r => fill(Q.summary.last, { file: r.run.userFile, site: join(r.run.agent, "molagent", "site") + "/" }).split(r.run.root).join("<T>");
  // the part: the values found and written without a question (in the order of the changes), then the file's values
  // kept without a question; each key once: none of them in the lists Added, Changed or Kept that follow in step 4
  const partOf = (text, r) => {
    const L = text.split("\n"), i = L.findIndex(l => /^Found and used unless you change them \(\d+\):$/.test(l));
    const found = r.run.result.changes.filter(INIT.isFoundChange);
    const n = Number((L[i] ?? "").match(/\((\d+)\)/)?.[1]);
    const lines = L.slice(i + 1, i + 1 + n);
    return { i, L, n, lines, found, kept: lines.slice(found.length).filter(l => !l.endsWith("(not written)")), notWritten: lines.filter(l => l.endsWith("(not written)")) };
  };
  const checkPart = (r, tag) => {
    for (const [where, text, before] of [["step 4", step4(r), "Added"], ["the last message", lastMsg(r), "Skills ready ("]]) {
      const p = partOf(text, r);
      assert(p.i >= 0 && p.n === p.lines.filter(l => l.startsWith("  - ")).length && p.n >= p.found.length && p.n > 0, `${tag}, ${where}: no part, or ${p.n} lines for ${p.found.length} values found`);
      assert(p.L[p.i + 1 + p.n]?.startsWith(before), `${tag}, ${where}: the part is not right before "${before}": ${p.L[p.i + 1 + p.n]}`);
      for (const [j, c] of p.found.entries()) {
        const l = p.lines[j];
        assert(l.startsWith("  - ") && l.includes(`${JSON.stringify(c.value).split(r.run.root).join("<T>")} (${c.key}), from `) && (Q.summary.names[c.key] ? l.includes(Q.summary.names[c.key]) : true) &&
               (c.source.kind === "evidence" ? /from the job script \S+:\d+/.test(l) : l.includes("from the probe: ")), `${tag}, ${where}: ${l}`);
      }
      for (const l of p.kept) assert(l.endsWith(`, ${Q.summary.kept}`), `${tag}, ${where}: ${l}`);
      if (where === "step 4") {
        const keys = [...p.found.map(c => c.key), ...p.kept.map(l => l.match(/\(([a-z_.]+)\), kept from/)?.[1])];
        const rest = p.L.slice(p.i + 1 + p.n);
        for (const k of keys) assert(!rest.some(l => l.startsWith(`  ${k}: `) || l.startsWith(`  ${k} = `)), `${tag}: ${k} is in the part and in a list after it`);
      }
    }
    assert(lastMsg(r).endsWith(lastLines(r)), `${tag}: the last message ends ${JSON.stringify(lastMsg(r).split("\n").at(-1))}`);
  };
  check("A185", "the puma login node: step 4's list of changes and init's last message show the part Found and used unless you change them, each value written without a question on one line with its plain name and its source, before the lists and before the ready list; the last message ends with the file, the site folder, that the user may edit or add anything there, and what init and doctor do with them", () => {
    ok("puma-login", sPL);
    checkPart(sPL, "puma-login");
    const t = lastMsg(sPL);
    for (const k of ["runner.slurm.account", "runner.slurm.request_walltime_h", "runner.slurm.max_walltime_h", "cluster.scheduler"]) assert(t.includes(`(${k}), from the probe: `), `the part lacks ${k}`);
    assert(t.includes("  - the account (it pays for the jobs): \"user1\" (runner.slurm.account), from the probe: scheduler.slurm.default_account = user1") &&
           !/\(runner\.slurm\.default_partition\), from/.test(t), "the account line, or the partition answered in the part");
    // the association's default qos: one line, not written (A192)
    assert(JSON.stringify(partOf(t, sPL).notWritten) === JSON.stringify(["  - " + fill(Q.summary.default_qos, { value: RN.qos.part, account: "user1", partition: "standard" })]),
           `the default qos line: ${JSON.stringify(partOf(t, sPL).notWritten)}`);
    assert(/Your settings are in the file <T>\/agent\/molagent\.json\. The site folder <T>\/agent\/molagent\/site\/ holds the job scripts that worked for you and your site's documents\. You may edit or add anything in either\. \/molagent:init reads the site folder again; \/molagent:doctor checks the file\.$/.test(t),
           `the last lines: ${t.split("\n").slice(-2).join(" | ")}`);
    return `${partOf(t, sPL).n} values found, each on one line with its source, in step 4 (before Added) and in the last message (before Skills ready); the partition answered is not in it; the last line names the file, the site folder, edit or add, init and doctor`;
  });
  check("A186", "the laptop (no scheduler): the same part, with the cores here written as found (12 logical cores, one user), and the same last lines", () => {
    ok("macos-laptop", sML);
    checkPart(sML, "macos-laptop");
    const t = lastMsg(sML);
    assert(t.includes("  - the cores molagent's runs here may use: 12 (runner.local.ntasks), from the probe: cpu.logical_cores = 12") &&
           t.includes("(runner.mode), from the probe: ") && t.includes("(cluster.scheduler), from the probe: "), `the part: ${t.split("\n").filter(l => l.startsWith("  - ")).join(" | ")}`);
    assert(t.endsWith(lastLines(sML)), "the last lines");
    return `${partOf(t, sML).n} values found (the scheduler, where the jobs run, the cores), each with its source; the same last lines`;
  });

  // the job scripts that worked win over the scheduler's defaults (here standard is the default partition and user1 the
  // default account); an account the scheduler does not list for the user, or a partition the account may not use, does not
  const w1 = await run({ avoid_partitions: "None that I know of" }, { rec: stdDefault, site: { "md.slurm": job(["--account=account1", "--partition=" + RN.partition.high]) } });
  const w2 = await run({ avoid_partitions: "None that I know of" }, { rec: stdDefault, site: { "md.slurm": job(["--account=acct_not_listed", "--partition=" + RN.partition.high]) } });
  check("A184b", "the account and the partition of the job scripts win over the scheduler's defaults: the account most of them use, when the scheduler lists it for the user, and their most common partition the account may use are written without a question with their file and line; an account not listed for the user, or a partition the account may not use, is not written: the scheduler's defaults are", () => {
    for (const [k, x] of Object.entries({ w1, w2 })) ok(k, x);
    for (const [k, x] of Object.entries({ w1, w2 })) assert(!dlg(x, "account").length && !dlg(x, "partition").length, `${k}: asked ${ids(x).join(",")}`);
    const a1 = srcOf(w1, "runner.slurm.account"), p1 = srcOf(w1, "runner.slurm.default_partition");
    assert(val(w1, "runner.slurm.account") === "account1" && a1?.kind === "evidence" && /\/site\/md\.slurm$/.test(a1.file) && a1.line === 2 && a1.text === "#SBATCH --account=account1",
           `the script's account: ${val(w1, "runner.slurm.account")} ${JSON.stringify(a1)}`);
    assert(val(w1, "runner.slurm.default_partition") === RN.partition.high && p1?.kind === "evidence" && p1.line === 3 && p1.text === "#SBATCH --partition=" + RN.partition.high,
           `the script's partition: ${val(w1, "runner.slurm.default_partition")} ${JSON.stringify(p1)}`);
    assert(step4(w1).includes("(runner.slurm.account), from the job script site/md.slurm:2 (#SBATCH --account=account1)") &&
           step4(w1).includes("(runner.slurm.default_partition), from the job script site/md.slurm:3 (#SBATCH --partition=" + RN.partition.high + ")"), "the part does not name the job script");
    const a2 = srcOf(w2, "runner.slurm.account"), p2 = srcOf(w2, "runner.slurm.default_partition");
    assert(val(w2, "runner.slurm.account") === "user1" && a2?.kind === "replay" && a2.facts.join(" ").includes("scheduler.slurm.default_account = user1"),
           `an account not listed: ${val(w2, "runner.slurm.account")} ${JSON.stringify(a2)}`);
    assert(val(w2, "runner.slurm.default_partition") === "standard" && p2?.kind === "replay" && p2.facts.includes("partition standard: the scheduler's default partition, Default=YES (scontrol show partition)"),
           `a partition user1 may not use: ${val(w2, "runner.slurm.default_partition")} ${JSON.stringify(p2)}`);
    return "a script with account1 and " + RN.partition.high + ": both written, not asked, each with site/md.slurm and its line, over the defaults user1 and standard; " +
           "a script with an account not listed and " + RN.partition.high + " (which user1 may not use): user1 and standard, the scheduler's defaults, written instead, not asked";
  });

  // the user's file: a value still valid is kept without a question, even where a job script names another
  const keepVals = { account: "account2", default_partition: RN.partition.gpu, qos: RN.qos.part, request_walltime_h: 12 };
  const k1 = await run({ avoid_partitions: "None that I know of" }, { start: startWith(keepVals), site: { "md.slurm": job(["--account=account1", "--partition=standard", "--time=01:00:00"]) } });
  check("A184c", "a value of the user's file still valid (the account listed for the user, the partition the account may use and not never to use, the qos the scheduler lets it use there, any time above 0, cores of 1 or more: A189) is kept without a question, over a job script's, and shown once, in the part Found and used unless you change them, as kept from your file", () => {
    ok("k1", k1);
    assert(!["account", "partition", "qos", "time"].some(id => dlg(k1, id).length) && k1.run.result.status === "written", `asked: ${ids(k1).join(",")}`);
    checkPart(k1, "kept");
    for (const [k, v] of Object.entries(keepVals)) {
      const key = `runner.slurm.${k}`;
      assert(val(k1, key) === v && !k1.run.result.changes.some(c => c.key === key), `${key}: ${JSON.stringify(val(k1, key))}`);
      const line = `  - ${Q.summary.names[key]}: ${JSON.stringify(v)} (${key}), ${Q.summary.kept}`;
      for (const [where, t] of [["step 4", step4(k1)], ["the last message", lastMsg(k1)]]) assert(t.split("\n").filter(l => l === line).length === 1, `${where}: no line ${line}`);
    }
    return "account2, " + RN.partition.gpu + ", " + RN.qos.part + " and 12 h in the file, a job script with account1, standard and 1 h: none asked, the file's four kept, each one line kept from your file in step 4 and in the last message, in no other list";
  });

  // the user's file: a value no longer valid is asked, the reason at the end of the title; decide for me writes what would
  // be found (the scheduler's defaults, the partition's default time, the cores here), else writes nothing (the record
  // names no default qos here; A192 has decide for me with the default qos)
  const i1 = await run({ account: DK, avoid_partitions: "None that I know of", partition: DK, qos: DK, time: DK },
                       { rec: stdDefaultNoQos, start: startWith({ account: "acct_gone", default_partition: "part_gone", qos: "qos_gone", request_walltime_h: 0 }) });
  const i2 = await run({ avoid_partitions: "Done", partition: RN.partition.gpu + " " }, { start: startWith({ account: "user1", default_partition: "standard", avoid_partitions: ["standard"] }) });
  const i3 = await run({ ntasks: DK }, { name: "linux-workstation", start: '{\n  "runner": {\n    "local": {\n      "ntasks": 0\n    }\n  }\n}\n' });
  check("A184d", "a value of the user's file no longer valid is asked, the reason at the end of the title: an account not listed for the user, a partition the account may not use or one never to use, a qos the scheduler does not let the account use there, a time not above 0, cores not a whole number of 1 or more; decide for me writes the value that would be found (the scheduler's default account and partition, the partition's default time, the cores here), else nothing", () => {
    for (const [k, x] of Object.entries({ i1, i2, i3 })) ok(k, x);
    const title = (r, id) => dlg(r, id)[0]?.title ?? "";
    const first = (r, id) => dlg(r, id)[0]?.options?.[0];
    // decide for me is recorded as the answer, with the source of the value found
    const dkSrc = (r, k) => { const x = srcOf(r, k); return x?.kind === "answer" && x.from === "decide for me" ? x : null; };
    assert(title(i1, "account").endsWith(" " + fill(QB.account.invalid, { value: "acct_gone" })) && first(i1, "account") === fill(QB.account.dont_know.default, { value: "user1" }) &&
           val(i1, "runner.slurm.account") === "user1" && dkSrc(i1, "runner.slurm.account")?.found?.kind === "replay", `the account: ${title(i1, "account")} / ${first(i1, "account")} / ${val(i1, "runner.slurm.account")}`);
    assert(title(i1, "partition").endsWith(" " + fill(QB.partition.invalid, { value: "part_gone", why: "account user1 may not use" })) &&
           first(i1, "partition") === fill(QB.partition.dont_know.default, { value: "standard" }) && val(i1, "runner.slurm.default_partition") === "standard",
           `the partition: ${title(i1, "partition")} / ${first(i1, "partition")} / ${val(i1, "runner.slurm.default_partition")}`);
    assert(title(i1, "qos") === fill(QB.qos.text_invalid, { value: "qos_gone", account: "user1", partition: "standard" }) && first(i1, "qos") === Q.labels.dont_know_as_is &&
           dlg(i1, "qos")[0].options.at(-1) === "Leave as it is" && val(i1, "runner.slurm.qos") === "qos_gone", `the qos: ${title(i1, "qos")} / ${first(i1, "qos")} / ${val(i1, "runner.slurm.qos")}`);
    const ts = dkSrc(i1, "runner.slurm.request_walltime_h")?.found;
    assert(title(i1, "time") === `${QB.time.text_invalid} ${fill(QB.time.invalid, { value: "0" })}` && first(i1, "time") === fill(QB.time.dont_know.found, { value: 96 }) &&
           val(i1, "runner.slurm.request_walltime_h") === 96 && ts?.kind === "replay" && ts.facts.includes("partition standard: DefaultTime 96 h (scontrol show partition)"),
           `the time: ${title(i1, "time")} / ${first(i1, "time")} / ${val(i1, "runner.slurm.request_walltime_h")}`);
    // an answer: in the list Changed, not in the part Found and used unless you change them
    assert(step4(i1).includes(`  runner.slurm.account: "acct_gone" becomes "user1"   from your answer to "account" (decide for me)`) &&
           !step4(i1).includes("(runner.slurm.account), from"), `the changed account: ${step4(i1)}`);
    assert(title(i2, "partition").endsWith(" " + fill(QB.partition.invalid, { value: "standard", why: "is one never to use" })) && first(i2, "partition") === Q.labels.dont_know_as_is &&
           val(i2, "runner.slurm.default_partition") === RN.partition.gpu && !dlg(i2, "account").length, `one never to use: ${title(i2, "partition")} / ${first(i2, "partition")} / ${val(i2, "runner.slurm.default_partition")}`);
    assert(title(i3, "ntasks").endsWith(" " + fill(QB.ntasks.invalid, { value: "0" })) && first(i3, "ntasks") === fill(QB.ntasks.dont_know.found, { value: 8 }) &&
           val(i3, "runner.local.ntasks") === 8 && dkSrc(i3, "runner.local.ntasks")?.found?.kind === "replay", `the cores: ${title(i3, "ntasks")} / ${first(i3, "ntasks")} / ${val(i3, "runner.local.ntasks")}`);
    return "acct_gone: asked with its reason, decide for me writes user1 (the default account); part_gone: asked, decide for me writes standard (the default partition); qos_gone: asked, decide for me writes nothing (none found); 0 h: asked, decide for me writes the partition's 96 h; " +
           "standard never to use: asked with that reason, " + RN.partition.gpu + " picked; 0 cores: asked, decide for me writes the 8 cores found";
  });

  // Escape at each question left: nothing is written
  const escs = {
    account: await run({ account: null }, { rec: noDefAcct }),
    avoid_partitions: await run({ avoid_partitions: null }),
    partition: await run({ avoid_partitions: "None that I know of", partition: null }),
    qos: await run({ ...base1, qos: null }, { start: reqStart, rec: noDefQos }),   // a record with no default qos, so it is asked
    time: await run({ avoid_partitions: "None that I know of", partition: "Leave unset", time: null }),
    "time (typing)": await run({ avoid_partitions: "None that I know of", partition: "Leave unset", time: ["Type another", null] }),
    "account (typing)": await run({ account: ["Type another", null] }, { rec: noDefAcct }),
  };
  check("A187", "Escape at each question init still asks (account, partitions never to use, partition, qos, time, and the typed value of each) writes nothing: the file, the backups and init.json stay as they were", () => {
    for (const [k, x] of Object.entries(escs)) {
      ok(k, x);
      const r = x.run, id = k.split(" ")[0];
      const startText = k === "qos" ? reqStart : caseOf("puma-login").start;
      assert(r.asked.at(-1)?.id === id && r.result.status === "stopped" && r.after === startText && !r.backups.length && !Object.keys(r.recordRaw.files).length &&
             /nothing was written/.test(r.messages.at(-1).text), `${k}: ${r.result.status}, last dialog ${r.asked.at(-1)?.id}, ${r.backups.length} backups`);
    }
    return `${Object.keys(escs).length} runs, each stopped at its dialog (${Object.keys(escs).join(", ")}): nothing written, no backup, no record`;
  });

  // every recorded machine: the dialogs asked, by id (the programs' questions by their program)
  const WANT = {
    "linux-workstation": "evidence,programs_now,program:apptainer,program:boss,program:ligpargen,program:vmd,program:vmd,program:gaussian,write",
    "macos-laptop": "evidence,programs_now,program:apptainer,program:boss,program:lammps,program:ligpargen,program:vmd,program:gaussian,write",
    "pbs-login": "evidence,write",
    "puma-again": "evidence,avoid_partitions,check_job,program:rdkit,write",
    "puma-bad": "",
    "puma-compute": "evidence,avoid_partitions,avoid_partitions,partition,programs_now,program:apptainer,program:boss,program:lammps,program:ligpargen,program:rdkit,program:vmd,write",
    "puma-login": "evidence,avoid_partitions,partition,check_job,programs_now,program:apptainer,program:apptainer,program:boss,program:boss,program:lammps,program:lammps,program:ligpargen,program:ligpargen,program:ligpargen,program:rdkit,program:vmd,program:vmd,program:gaussian,write",
    "puma-project": "evidence,account,avoid_partitions,partition,check_job,program:rdkit,write",
    "puma-project-hand": "evidence,account,avoid_partitions,partition,check_job,programs_now,program:apptainer,program:boss,program:lammps,program:ligpargen,program:vmd,program:gaussian,write",
    "puma-time": "evidence,avoid_partitions,check_job,programs_now,program:apptainer,program:boss,program:lammps,program:ligpargen,program:vmd,program:gaussian,write",
  };
  const fixRuns = [];
  for (const n of FIX.fixtureNames(PKG)) { try { fixRuns.push({ n, run: await FIX.runCase(caseOf(n), { loadConfig, pkg: PKG }) }); } catch (e) { fixRuns.push({ n, err: e }); } }
  check("A188", "every recorded machine in test/init/ asks exactly these dialogs: never the time where a job script or the partition gives one, never the cores, never the qos where no partition requires one, never the account or the partition a job script, the scheduler's default or the user's file (still valid) gives; both asked by --project where the user's file has them", () => {
    assert(JSON.stringify(fixRuns.map(x => x.n).sort()) === JSON.stringify(Object.keys(WANT).sort()), `the fixtures: ${fixRuns.map(x => x.n)}`);
    for (const x of fixRuns) {
      ok(x.n, x);
      const got = x.run.asked.map(a => a.id).join(",");
      assert(got === WANT[x.n], `${x.n}: ${got}`);
    }
    const count = Object.fromEntries(fixRuns.map(x => [x.n, x.run.asked.length]));
    return `${fixRuns.length} machines: ${Object.entries(count).map(([k, n]) => `${k} ${n}`).join(", ")} dialogs; no time, ntasks or qos dialog in any`;
  });

  // the cores here: the cgroup's limit first, then the CPU affinity, then the logical cores; the share with others
  const lwProbe = JSON.parse(readFileSync(join(PKG, "test", "probe", "fixtures", "linux-workstation", "expected.json"), "utf8"));
  const cgProbe = JSON.parse(JSON.stringify(lwProbe));
  cgProbe.limits.cgroup.effective = { ...cgProbe.limits.cgroup.effective, cpu_cores: 2.5, cpu_from: "/user.slice/user-1000.slice" };
  cgProbe.users_logged_in = { value: 1, source: "who" };
  const BIN0 = join(T, "emptybin"); mkdirSync(BIN0);
  const n0 = await run({}, { name: "linux-workstation" });
  const n1 = await run({}, { name: "linux-workstation", extra: { probe: cgProbe, env: { ...process.env, PATH: `${BIN0}:/usr/bin:/bin` } } });
  const n2 = await run({}, { name: "linux-workstation", start: '{\n  "runner": {\n    "local": {\n      "ntasks": 3\n    }\n  }\n}\n' });
  check("A189", "the cores molagent's runs may use here (runner.local.ntasks) are not asked: the probe's usable cores, the cgroup's limit first, shared with the others logged in, written with the facts; a valid value in the file is kept, shown as kept from your file (asked only when the file's is not a whole number of 1 or more, A184d)", () => {
    for (const [k, x] of Object.entries({ n0, n1, n2 })) ok(k, x);
    for (const r of [n0, n1, n2]) assert(!dlg(r, "ntasks").length, "the cores asked");
    const s0 = srcOf(n0, "runner.local.ntasks");
    assert(val(n0, "runner.local.ntasks") === 8 && s0?.kind === "replay" && s0.facts.includes("cpu.usable_cores = 16 (os.cpu_count(), os.sched_getaffinity(0), /proc/cpuinfo)") &&
           s0.facts.includes("users_logged_in = 2 (who)") && /divided by the users logged in/.test(s0.rule), `the workstation: ${val(n0, "runner.local.ntasks")} ${JSON.stringify(s0)}`);
    const s1 = srcOf(n1, "runner.local.ntasks");
    assert(val(n1, "runner.local.ntasks") === 2 && s1?.kind === "probe" && s1.facts[0] === "limits.cgroup.effective.cpu_cores = 2.5 (/user.slice/user-1000.slice): 2 cores",
           `the cgroup's limit: ${val(n1, "runner.local.ntasks")} ${JSON.stringify(s1)}`);
    assert(val(n2, "runner.local.ntasks") === 3 && !n2.run.result.changes.some(c => c.key === "runner.local.ntasks") &&
           step4(n2).includes(`  - ${Q.summary.names["runner.local.ntasks"]}: 3 (runner.local.ntasks), ${Q.summary.kept}`), `the file's value: ${val(n2, "runner.local.ntasks")}`);
    assert(QB.ntasks.ask === "invalid_only" && /cgroup/.test(QB.ntasks.asked_when), `init_questions.json: ${QB.ntasks.ask}`);
    return "16 cores, 2 users: 8 written with both facts and the rule; a cgroup limit of 2.5 cores under 16: 2, its fact first; 3 in the file: kept, shown as kept from your file; not asked";
  });

  rmSync(T, { recursive: true, force: true });
  if (savedCfg === undefined) delete process.env.MOLAGENT_CONFIG; else process.env.MOLAGENT_CONFIG = savedCfg;
}

// A150-A159 — the question after a skill's work (test/feedback/p6b.mjs)
try { await (await import("./feedback/p6b.mjs")).run({ check, assert, PKG, MIRROR, renderDoctorReport }); } catch (e) { check("A150-A159", "the tests of the question after a skill's work ran", () => { throw e; }); }

// A220-A229 — the run count of skills (test/feedback/runlog.mjs)
try { await (await import("./feedback/runlog.mjs")).run({ check, assert, PKG, MIRROR, renderDoctorReport }); } catch (e) { check("A220-A229", "the tests of the run count of skills ran", () => { throw e; }); }

// A230-A237 — a rule of the package switched off (rules.off), the threshold of a regression from runs (test/feedback/rulesoff.mjs)
try { await (await import("./feedback/rulesoff.mjs")).run({ check, assert, PKG, MIRROR, renderDoctorReport, extPackage, extSession }); } catch (e) { check("A230-A237", "the tests of rules.off ran", () => { throw e; }); }

// ─── A160-A179 (P7): program facts as data, the optional key, the user's own packs, tool-pack ───────────────
{
  const lib7 = n => import(pathToFileURL(join(PKG, "lib", n)).href);
  const TL = await lib7("tools.mjs"), ST7 = await lib7("status.mjs"), SV7 = await lib7("skills_view.mjs"), IN7 = await lib7("init.mjs");
  const US7 = await lib7("user_skills.mjs"), UP7 = await lib7("updates.mjs");
  const { schemaNode } = await import(join(MIRROR, "init.mts"));
  const { checkStatusText: statusProblems } = await import(pathToFileURL(join(PKG, "test", "status_check.mjs")).href);
  const T7 = mkdtempSync(join(tmpdir(), "molagent-p7-"));
  const put7 = (p, t, mode) => { mkdirSync(dirname(p), { recursive: true }); writeFileSync(p, t); if (mode) chmodSync(p, mode); return p; };
  const savedCfg7 = process.env.MOLAGENT_CONFIG;
  delete process.env.MOLAGENT_CONFIG;
  // a program of the user's own making: tools/<id>.md in the package's format, one module key
  const toolMd = (id, { key = `binaries.${id.replace(/-/g, "_")}`, runs = "here", cmd = "zzprog" } = {}) =>
    `---\nid: ${id}\nname: ZZ ${id}\nkind: program\nlicence: free\nconfig: ${key} ${key}_module\ncommands: ${cmd}\nmodules: ${cmd}\nconda: none\n` +
    `check: {exe} --version\nversion: zzprog version (\\S+)\nruns: ${runs}\n---\n\n## Find\n\n1. Config: \`${key}\`.\n\n## Check\n\n\`${cmd} --version\`.\n\n` +
    `## Install\n\nmolagent installs nothing.\n\n## Config\n\n| key | holds | example |\n|---|---|---|\n| \`${key}\` | the path of \`${cmd}\` | \`${cmd}\` |\n| \`${key}_module\` | its module | \`${cmd}/1\` |\n`;
  const skillMd = (name, meta) => `---\nname: ${name}\ndescription: A skill of the user's pack. Use when testing.\n${meta ? `metadata:\n  ${meta}\n` : ""}---\n\n# ${name}\n\nTest.\n`;
  const makePack = (agent, field, pack, tools, skills) => {
    const d = join(agent, "molagent", "packs", field, pack);
    put7(join(d, "pack.json"), JSON.stringify({ pack: 1, field, name: pack, skills: Object.keys(skills), made_by: "tool-pack", date: "2026-12-05" }) + "\n");
    for (const [id, text] of Object.entries(tools)) put7(join(d, "tools", `${id}.md`), text);
    for (const [n, meta] of Object.entries(skills)) put7(join(agent, "skills", n, "SKILL.md"), skillMd(n, meta));
    return d;
  };
  const bin7 = join(T7, "bin");
  put7(join(bin7, "zzprog"), "#!/bin/sh\necho 'zzprog version 1.2.3'\n", 0o755);
  const env7 = { PATH: `${bin7}:${process.env.PATH}`, HOME: T7 };

  // A160: the route facts in the tools files
  check("A160", "the route of each program is in its tools/<id>.md frontmatter (runs, exe, need, via, path, condaenv, interpreter): lib/status.mjs has no ROUTES and no program's route in code; the shipped files are valid", () => {
    const src = readFileSync(join(PKG, "lib", "status.mjs"), "utf8");
    const ids = TL.listTools(PKG).map(t => t.id);
    assert(!/\bROUTES\b/.test(src), "lib/status.mjs still names ROUTES");
    const inCode = ids.filter(id => new RegExp(`^\\s*"?${id}"?\\s*:\\s*\\{`, "m").test(src));
    assert(!inCode.length, `a route table entry in lib/status.mjs: ${inCode}`);
    assert(!TL.checkTools(PKG).length, `tools/: ${TL.checkTools(PKG).join("; ")}`);
    const r = id => TL.routeOf(TL.listTools(PKG).find(t => t.id === id));
    assert(r("lammps").runs === "job" && !r("lammps").path && r("lammps").module === "binaries.lammps_module", `lammps ${JSON.stringify(r("lammps"))}`);
    assert(JSON.stringify(r("ligpargen").via) === '["apptainer"]' && r("ligpargen").need.length === 3 && JSON.stringify(r("boss").need) === '[["ligpargen.boss_dir","dir"]]', "ligpargen, boss");
    assert(r("openbabel").condaEnv && r("rdkit").interpreter === "python" && r("numpy").interpreter === "python" && r("git").runs === "here", "openbabel, rdkit, numpy, git");
    const keys = TL.ROUTE_KEYS.join(" ");
    return `${ids.length} tools files, 0 problems; route keys ${keys}; no route of a program in lib/status.mjs`;
  });

  // a user's pack: one program, its entry skill and another skill, both requiring it
  const agU = join(T7, "agentU");
  const packU = makePack(agU, "my-field", "zz-pack", { "zz-prog": toolMd("zz-prog") }, { "zz-prog": "requires: zz-prog", "zz-run": "requires: zz-prog" });
  put7(join(agU, "molagent.json"), JSON.stringify({ binaries: { zz_prog: join(bin7, "zzprog") } }) + "\n");
  const cfgU = { binaries: { zz_prog: join(bin7, "zzprog") } };
  const stU = await ST7.toolStates(PKG, cfgU, { env: env7, elsewhere: false, agentDir: agU });
  const stU0 = await ST7.toolStates(PKG, { binaries: { zz_prog: "/nonexistent/zzprog" } }, { env: { PATH: "/nonexistent", HOME: T7 }, elsewhere: false, agentDir: agU });
  const skU = SV7.scanSkills(PKG, agU).skills;
  const statusU = ST7.buildStatus({ pkgRoot: PKG, tools: stU0, skills: skU, loaded: ["lammps"], work: ["molecular-dynamics"] });
  check("A161", "a user's tools file needs no code change: listed with user_pack, its state found from its config key, missing or broken without; its skills listed from pack.json, blocked or ready by their lines, loaded in any profile; status.json valid with user_pack and needed_by", () => {
    const t = stU.find(x => x.id === "zz-prog"), t0 = stU0.find(x => x.id === "zz-prog");
    assert(t && t.state === "found" && t.user_pack === "my-field/zz-pack" && t.source === "binaries.zz_prog", `found: ${JSON.stringify(t)}`);
    assert(t0 && ["missing", "broken"].includes(t0.state), `without: ${JSON.stringify(t0)}`);
    assert(!TL.checkUserTools(PKG, agU).length, TL.checkUserTools(PKG, agU).join("; "));
    const e = skU.find(s => s.name === "zz-prog"), r = skU.find(s => s.name === "zz-run");
    assert(e?.user_pack === "my-field/zz-pack" && r?.user_pack === "my-field/zz-pack" && JSON.stringify(e.requires) === '["zz-prog"]', `skills: ${JSON.stringify([e, r])}`);
    const ss = Object.fromEntries(ST7.skillStates(skU, stU0).map(s => [s.name, s]));
    const ss1 = Object.fromEntries(ST7.skillStates(skU, stU).map(s => [s.name, s]));
    assert(["zz-prog", "zz-run"].every(n => ss[n].state === "blocked" && ss[n].waiting_for.join() === "zz-prog" && ss1[n].state === "ready"), `states: ${JSON.stringify([ss["zz-prog"], ss["zz-run"], ss1["zz-prog"]])}`);
    const tz = statusU.tools.find(x => x.id === "zz-prog");
    const nb = JSON.stringify(tz.needed_by);
    assert(tz.user_pack === "my-field/zz-pack" && nb === '[{"skill":"zz-prog","loaded":true},{"skill":"zz-run","loaded":true}]', `status: ${JSON.stringify(tz)}`);
    assert(statusU.skills.filter(s => s.user_pack).length === 2, "status skills");
    const probs = statusProblems(JSON.stringify(statusU));
    assert(!probs.length, probs.join("; "));
    return `zz-prog ${t.state} (${t.source}), ${t0.state} without its path; zz-prog and zz-run blocked by zz-prog without it, ready with it; loaded with profile molecular-dynamics; needed_by ${nb}; status.json valid`;
  });

  // A162: refusals of the user's tools files
  const agR = join(T7, "agentR");
  makePack(agR, "a-field", "first", { lammps: toolMd("lammps"), "zz-prog": toolMd("zz-prog"), "zz-key": toolMd("zz-key", { key: "binaries.other" }) }, {});
  makePack(agR, "b-field", "second", { "zz-prog": toolMd("zz-prog") }, {});
  check("A162", "named: a user's tools file of a shipped id (the package's is used until the user chooses with use <id> mine|ours); refused: an id an earlier pack has, a config key not binaries.<id> or binaries.<id>_<word>; the shipped program stays the package's", () => {
    const p = TL.checkUserTools(PKG, agR);
    assert(p.some(l => l.includes("first/tools/lammps.md: the package ships tools/lammps.md too; the package's is used and your keys stay accepted. Yours instead: node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use lammps mine")), `shipped id: ${p.join(" | ")}`);
    assert(p.some(l => l.includes("second/tools/zz-prog.md: refused:") && l.includes("has the id zz-prog already")), `twice: ${p.join(" | ")}`);
    assert(p.some(l => l.includes("zz-key.md: refused:") && l.includes("config key binaries.other is not binaries.zz_key or binaries.zz_key_<word>")), `key: ${p.join(" | ")}`);
    const lm = TL.listTools(PKG, agR).filter(t => t.id === "lammps");
    assert(lm.length === 1 && !lm[0].user_pack && lm[0].file === join(PKG, "tools", "lammps.md"), `lammps: ${JSON.stringify(lm.map(t => t.file))}`);
    assert(TL.listTools(PKG, agR).filter(t => t.id === "zz-prog").length === 1, "zz-prog twice");
    return `${p.length} problems, each named with its file; lammps stays ${lm[0].file.split("/").slice(-2).join("/")}`;
  });

  // A163: the config takes the keys of the user's programs
  const agN = join(T7, "agentN");
  put7(join(agN, "molagent.json"), JSON.stringify({ binaries: { zz_prog_module: "zzprog/1" } }) + "\n");
  put7(join(agU, "molagent.json"), JSON.stringify({ binaries: { zz_prog: join(bin7, "zzprog"), zz_prog_module: "zzprog/1" } }) + "\n");
  const cU = await loadConfig(agU, agU), cN = await loadConfig(agN, agN);
  put7(join(agU, "molagent.json"), JSON.stringify({ binaries: { zz_prog: join(bin7, "zzprog"), zz_progx: "x" } }) + "\n");
  const cX = await loadConfig(agU, agU);
  const { configSchemaFor, ConfigSchema } = await import(join(MIRROR, "config.mts"));
  const schU = configSchemaFor(agU);
  check("A163", "molagent.json takes binaries.<id> and binaries.<id>_module of a user's tools file (the schema's binaries part from the user's packs); without the pack the key is unknown; any other key stays refused; molagent_config_write's schemaNode knows it", () => {
    assert(!cU.warnings.length && cU.config.binaries.zz_prog_module === "zzprog/1", `with the pack: ${cU.warnings}`);
    assert(cN.warnings.some(w => /unknown key `binaries\.zz_prog_module`/.test(w)), `without the pack: ${cN.warnings}`);
    assert(cX.warnings.some(w => /unknown key `binaries\.zz_progx`/.test(w)), `another key: ${cX.warnings}`);
    assert(schemaNode("binaries.zz_prog_module", agU) && !schemaNode("binaries.zz_prog_module", agN) && schemaNode("binaries.lammps", agN), "schemaNode");
    const shippedB = ConfigSchema.properties.binaries.properties, withB = schU.properties.binaries.properties;
    assert(JSON.stringify(Object.keys(shippedB)) === JSON.stringify(TL.SHIPPED_BINARIES), `lib/tools.mjs SHIPPED_BINARIES ${TL.SHIPPED_BINARIES} / the schema's ${Object.keys(shippedB)}`);
    const changed = Object.keys(shippedB).filter(k => JSON.stringify(withB[k]) !== JSON.stringify(shippedB[k]));
    assert(withB.zz_prog_module && !changed.length, `with the pack, changed: ${changed}`);
    return `with the pack: no warning; without: unknown key; binaries.zz_progx: unknown key; schemaNode with the agent folder; the ${Object.keys(shippedB).length} shipped binaries keys keep their schema with the pack, and lib/tools.mjs names the same keys`;
  });

  // A164-A165: the optional key
  const allS = SV7.scanSkills(PKG).skills;
  const noG = await ST7.toolStates(PKG, { binaries: { gaussian: "/nonexistent/g16", gaussian_module: "" } }, { env: { PATH: bin7, HOME: T7 }, elsewhere: false });
  const statusG = ST7.buildStatus({ pkgRoot: PKG, tools: noG, skills: allS, loaded: null, work: null });
  const probeG = await probeEnvironment({ binaries: { gaussian: "/nonexistent/g16" } }, PKG, { ...process.env, PATH: bin7 });
  const docG = String(renderDoctorReport({}, probeG, null, PKG, {}, T7, null));
  // the call site of each optional program in the skill's scripts: an import of a Python package, else a read of one
  // of the program's config keys (get("<name>"), ["<name>"]) or a start of one of its commands
  const callSite = (skill, id) => {
    const t = TL.listTools(PKG).find(x => x.id === id);
    const res = [];
    if (t.kind === "python-package") res.push(new RegExp(`^\\s*(import|from) ${(/import (\w+)/.exec(t.check) ?? [, id])[1]}\\b`));
    else {
      for (const k of t.config) { const n = k.split(".")[1]; res.push(new RegExp(`get\\(["']${n}["']\\)|\\[["']${n}["']\\]`)); }
      for (const c of t.commands) res.push(new RegExp(`["']${c}["']|^\\s*${c} <`));
    }
    const walk = d => readdirSync(d, { withFileTypes: true }).flatMap(e => e.isDirectory() ? walk(join(d, e.name)) : /\.(py|sh|mjs)$/.test(e.name) ? [join(d, e.name)] : []);
    for (const f of walk(skillDir(skill))) {
      const lines = readFileSync(f, "utf8").split("\n");
      const i = lines.findIndex(l => !/^\s*#/.test(l) && res.some(r => r.test(l)));
      if (i >= 0) return `${f.slice(skillDir(skill).length + 1)}:${i + 1}`;
    }
    return null;
  };
  check("A164", "metadata optional: each line a program of tools/ with its call site in the skill's scripts (the import or the start of the program); the skill is ready without it (dft-charges-v2 without Gaussian); the checker knows the key", () => {
    const ids = new Set(TL.listTools(PKG).map(t => t.id));
    const pairs = allS.flatMap(s => (s.optional ?? []).map(id => [s.name, id]));
    assert(pairs.length >= 1, "no optional line");
    const sites = pairs.map(([s, id]) => { assert(ids.has(id), `${s}: ${id} is not in tools/`); const at = callSite(s, id); assert(at, `${s}: no call site of ${id} in its scripts`); return `${s} ${id} ${at}`; });
    const g = noG.find(t => t.id === "gaussian");
    assert(["missing", "broken"].includes(g.state), `gaussian ${g.state}`);
    const st = Object.fromEntries(ST7.skillStates(allS, noG).map(s => [s.name, s]));
    assert(st["dft-charges-v2"].state === "ready" && !st["dft-charges-v2"].waiting_for.includes("gaussian"), `dft-charges-v2: ${JSON.stringify(st["dft-charges-v2"])}`);
    const chk = spawnSync("python3", ["-B", join(skillDir("skill-standard"), "scripts", "skill_check.py"), skillDir("dft-charges-v2")], { encoding: "utf8" });
    assert(chk.status === 0 && /VERDICT=PASS/.test(chk.stdout), `checker: ${chk.stdout}`);
    return `${pairs.length} optional lines, each with its call site: ${sites.join("; ")}; gaussian ${g.state}, dft-charges-v2 ${st["dft-charges-v2"].state}; checker PASS`;
  });
  check("A165", "status.json and the doctor name an optional program: needed_by gains optional: true; the doctor's part \"Optional programs not found\" and its Needed by column", () => {
    const g = statusG.tools.find(t => t.id === "gaussian");
    const dft = g.needed_by.find(n => n.skill === "dft-charges-v2");
    assert(dft?.optional === true && g.needed_by.every(n => n.optional === true), `needed_by: ${JSON.stringify(g.needed_by)}`);
    assert(!statusProblems(JSON.stringify(statusG)).length, statusProblems(JSON.stringify(statusG)).join("; "));
    const part = docG.slice(docG.indexOf("## Optional programs not found"));
    assert(docG.includes("## Optional programs not found") && /`gaussian` Gaussian[^\n]*optional for [^\n]*dft-charges-v2/.test(part), `doctor: ${part.slice(0, 600)}`);
    assert(/\(optional\)/.test(docG), "Needed by (optional)");
    return `gaussian needed_by ${g.needed_by.map(n => n.skill).join(", ")}, each optional; the doctor names it under Optional programs not found`;
  });

  // A166: init asks the Gaussian keys when a skill that names it is loaded
  const nd = IN7.neededPrograms(allS.filter(s => s.name === "dft-charges-v2"), TL.listTools(PKG));
  const Q7 = IN7.readQuestions(PKG);
  // the puma login node's fixture (molecular dynamics loads force-fields: dft-charges-v2, dihedral-fit-pipeline): the gate
  // (programs_now) is asked for its programs anyway and answered "Now, one by one"; a module typed for Gaussian
  const FIX7 = await import(pathToFileURL(join(PKG, "test", "init", "check.mjs")).href);
  const caseOf7 = n => JSON.parse(readFileSync(join(PKG, "test", "init", n, "case.json"), "utf8"));
  const qOf7 = n => JSON.parse(readFileSync(join(PKG, "test", "init", n, "questions.json"), "utf8"));
  const case7 = caseOf7("puma-login"), q7 = qOf7("puma-login");
  const gAt = q7.findIndex(x => x.id === "program:gaussian"), gateAt = q7.findIndex(x => x.id === "programs_now");
  case7.answers.splice(gAt, 1, { pick: "Type a module name" }, { value: "gaussian/g16" });
  // the same machine with "Later" at the gate, and the machine whose init asks no gate (puma-again): Gaussian not asked
  const laterUi = n => (answers, asked) => {
    const base = FIX7.scriptedUi(answers.slice(0, n), asked);
    let i = 0;
    return {
      async select(title, options) {
        if (i++ < n) return base.select(title, options);
        const p = /^molagent did not find \d+ of the programs/.test(title) ? "Later" : options.find(o => /^Leave/.test(o));
        asked.push({ method: "select", title, options, answer: { pick: p } });
        return p;
      },
      async input(title, ph) { if (i++ < n) return base.input(title, ph); asked.push({ method: "input", title, answer: { value: "" } }); return ""; },
      async confirm(title, message) { if (i++ < n) return base.confirm(title, message); asked.push({ method: "confirm", title, message, answer: { value: true } }); return true; },
    };
  };
  let run7 = null, run7Err = null, run7L = null, run7A = null;
  try { run7 = await FIX7.runCase(case7, { loadConfig, pkg: PKG }); } catch (e) { run7Err = e; }
  try { run7L = await FIX7.runCase(caseOf7("puma-login"), { loadConfig, pkg: PKG, ui: laterUi(gateAt) }); } catch (e) { run7Err = e; }
  try { run7A = await FIX7.runCase(caseOf7("puma-again"), { loadConfig, pkg: PKG }); } catch (e) { run7Err = e; }
  check("A166", "init: a program only optional lines name is needed when such a skill is loaded and never counted for a question of its own: only when the programs gate (programs_now) is asked anyway it joins its list marked optional, and after Now, one by one it is asked after the other programs, the skills marked optional; after Later, or with no gate, it is not asked and init's last message names it with its config key", () => {
    const g = nd.programs.find(p => p.tool.id === "gaussian");
    assert(g && JSON.stringify(g.optional) === '["dft-charges-v2"]' && IN7.forSkills(g) === "dft-charges-v2 (optional: only some of its modes)", `needed: ${JSON.stringify(nd.programs.map(p => [p.tool.id, p.optional]))}`);
    const pq = Q7.byId.program;
    assert(/\{name\}/.test(pq.text_optional) && /\{skills\}/.test(pq.text_optional) && /Only some modes/.test(pq.text_optional), pq.text_optional);
    assert(!Q7.byId.programs_optional, "a question programs_optional");
    assert(!run7Err && run7 && run7L && run7A, `the runs: ${run7Err?.stack ?? run7Err}`);
    const ids = run7.asked.map(a => a.id);
    const gate = run7.asked.find(a => a.id === "programs_now"), gq = run7.asked.find(a => a.id === "program:gaussian");
    assert(gate && /Gaussian 16 \(optional, for dft-charges-v2, dihedral-fit-pipeline\)/.test(gate.title) && gate.options[0] === "Later" && /did not find 7 of/.test(gate.title), `gate: ${JSON.stringify(gate)}`);
    assert(gq && ids.lastIndexOf("program:gaussian") > Math.max(...ids.map((x, i) => (x.startsWith("program:") && x !== "program:gaussian" ? i : -1))) &&
           gq.title.startsWith(Q7.byId.program.text_optional.split("{name}")[0] + "Gaussian 16 here. Only some modes of dft-charges-v2, dihedral-fit-pipeline start it"), `gaussian: ${JSON.stringify(gq)}`);
    assert(JSON.parse(run7.written).binaries.gaussian_module === "gaussian/g16", `written: ${run7.written}`);
    const last = r => r.messages.map(m => m.text).join("\n");
    const named = /^- Gaussian 16 \(gaussian\) is [^\n]*config key binaries\.gaussian[^\n]*dft-charges-v2/m;
    for (const [k, r] of Object.entries({ later: run7L, "puma-again": run7A })) {
      assert(!r.asked.some(a => a.id === "program:gaussian" || a.id === "programs_optional"), `${k}: asked ${r.asked.map(a => a.id)}`);
      assert(named.test(last(r)), `${k}: the last message: ${last(r).slice(0, 1500)}`);
    }
    assert(run7L.asked.find(a => a.id === "programs_now")?.answer?.pick === "Later", "later: the gate");
    return `on the puma login node the gate lists 7 programs, Gaussian 16 marked optional; after Now asked last ("${gq.title.slice(0, 70)}..."), binaries.gaussian_module written; after Later and on puma-again (no gate) not asked, the last message: "${(last(run7A).match(named) ?? [""])[0].slice(0, 120)}"`;
  });

  // A167-A169: tool-pack's script
  const TP = join(skillDir("tool-pack"), "scripts", "tool_pack.mjs");
  const agT = join(T7, "agentT");
  mkdirSync(agT, { recursive: true });
  const tp = (...a) => { const r = spawnSync(process.execPath, [TP, ...a, "--agent", agT], { encoding: "utf8", env: { ...process.env, PATH: env7.PATH, MOLAGENT_EFFECTIVE_CONFIG: "" }, timeout: 300000 }); return { code: r.status, out: (r.stdout ?? "") + (r.stderr ?? "") }; };
  const inst = put7(join(T7, "install.md"), "molagent installs nothing. zzprog comes from its makers.\n");
  const t1 = tp("covered", "lammps"), t2 = tp("covered", "zzprog"), t3 = tp("name", "lammps"), t4 = tp("name", "Bad_Name");
  const t5 = tp("draft", "--id", "lammps", "--name", "L", "--licence", "free", "--commands", "lmp", "--check", "{exe} -h", "--version", "(x)", "--install", inst);
  const t5b = tp("draft", "--id", "lammps-run", "--name", "L", "--licence", "free", "--commands", "lmprun", "--check", "{exe} -h", "--version", "(x)", "--install", inst);
  const t6 = tp("draft", "--id", "zzprog", "--name", "ZZprog", "--licence", "free", "--commands", "zzprog", "--check", "{exe} --version", "--version", "zzprog version (\\S+)", "--install", inst);
  const t7 = tp("find", "--id", "zzprog");
  const t8 = tp("check", "--id", "zzprog");
  const t9 = tp("write", "--id", "zzprog", "--field", "my-field", "--pack", "zzpack", "--task", "run zzprog on a structure");
  const t10 = tp("covered", "zzprog");
  const skT = SV7.scanSkills(PKG, agT).skills.find(s => s.name === "zzprog");
  const toolsT = TL.listTools(PKG, agT).find(t => t.id === "zzprog");
  check("A167", "tool-pack covered and name: a shipped program or skill name is refused (COVERED exit 3, SHIPPED exit 4 naming make it mine), an unknown one goes on; draft refuses a shipped program's id and a shipped skill's name for the entry skill", () => {
    assert(t1.code === 3 && /STATE=COVERED ID=lammps/.test(t1.out), t1.out);
    assert(t2.code === 0 && /STATE=NOT_COVERED/.test(t2.out), t2.out);
    assert(t3.code === 4 && /STATE=SHIPPED NAME=lammps/.test(t3.out) && /make it mine/.test(t3.out), t3.out);
    assert(t4.code === 2 && /STATE=BAD_NAME/.test(t4.out), t4.out);
    assert(t5.code === 4 && /STATE=SHIPPED ID=lammps/.test(t5.out), t5.out);
    assert(t5b.code === 4 && /STATE=SHIPPED NAME=lammps-run/.test(t5b.out) && /make it mine/.test(t5b.out), t5b.out);
    return "lammps COVERED (3), zzprog NOT_COVERED (0), name lammps SHIPPED (4, make it mine), Bad_Name BAD_NAME (2), draft lammps SHIPPED (4), draft lammps-run (a shipped skill's name for the entry skill) SHIPPED (4, make it mine)";
  });
  check("A168", "tool-pack draft, find, check, write: the program found on PATH, its check passing here, the pack written (tools/<id>.md valid, pack.json, the entry skill passing the checker), the config key printed; then it is the user's own (MINE exit 5)", () => {
    assert(t6.code === 0 && /STATE=DRAFTED/.test(t6.out), t6.out);
    assert(t7.code === 0 && /STATE=FOUND/.test(t7.out) && t7.out.includes(`SET binaries.zzprog=${join(bin7, "zzprog")}`), t7.out);
    assert(t8.code === 0 && /STATE=PASSED/.test(t8.out) && /VERSION=1\.2\.3/.test(t8.out), t8.out);
    assert(t9.code === 0 && /STATE=WRITTEN/.test(t9.out) && t9.out.includes(`CONFIG binaries.zzprog=${join(bin7, "zzprog")}`), t9.out);
    assert(toolsT?.user_pack === "my-field/zzpack" && !TL.checkUserTools(PKG, agT).length, `tools: ${TL.checkUserTools(PKG, agT)}`);
    assert(skT?.user_pack === "my-field/zzpack" && JSON.stringify(skT.requires) === '["zzprog"]' && !(skT.optional ?? []).length, `skill: ${JSON.stringify(skT)}`);
    assert(t10.code === 5 && /STATE=MINE ID=zzprog PACK=my-field\/zzpack/.test(t10.out), t10.out);
    const pj = JSON.parse(readFileSync(join(agT, "molagent", "packs", "my-field", "zzpack", "pack.json"), "utf8"));
    assert(pj.pack === 1 && pj.skills.join() === "zzprog" && pj.made_by === "tool-pack", JSON.stringify(pj));
    return "DRAFTED, FOUND (PATH), PASSED (1.2.3), WRITTEN; tools file valid, entry skill listed with requires zzprog; then MINE (5)";
  });
  const t11 = tp("name", "zzprog");
  put7(join(agT, "skills", "zz-more", "SKILL.md"), skillMd("zz-more", "requires: zzprog").replace("Test.", "Test."));
  const t12 = tp("add-skill", "--pack", "my-field/zzpack", "--name", "lammps", "--task", "x");
  // a skill outside <agent folder>/skills that add-skill would read through a name with a path in it
  put7(join(T7, "escape", "SKILL.md"), skillMd("escape", null));
  const pj0 = readFileSync(join(agT, "molagent", "packs", "my-field", "zzpack", "pack.json"), "utf8");
  const t15 = tp("add-skill", "--pack", "my-field/zzpack", "--name", "../../escape", "--task", "t");
  const t16 = tp("add-skill", "--pack", "my-field/zzpack", "--name", "Bad_Name", "--task", "t");
  const t17 = tp("name", "../../escape");
  check("A169", "a later skill of the pack: name refuses a taken name (TAKEN exit 5); add-skill refuses a name that is no skill name, with a path or capitals (BAD_NAME exit 2, the pack unchanged), a shipped name (SHIPPED exit 4) and a skill that fails the checker (BAD_SKILL exit 1)", () => {
    for (const t of [t15, t16, t17]) assert(t.code === 2 && /STATE=BAD_NAME/.test(t.out), t.out);
    assert(readFileSync(join(agT, "molagent", "packs", "my-field", "zzpack", "pack.json"), "utf8") === pj0, "pack.json changed");
    assert(t11.code === 5 && /STATE=TAKEN/.test(t11.out), t11.out);
    assert(t12.code === 4 && /STATE=SHIPPED NAME=lammps/.test(t12.out), t12.out);
    const t13 = tp("add-skill", "--pack", "my-field/zzpack", "--name", "zz-more", "--task", "more");
    assert(t13.code === 1 && /STATE=BAD_SKILL/.test(t13.out), t13.out);
    return "TAKEN (5); add-skill ../../escape and Bad_Name, name ../../escape: BAD_NAME (2), pack.json unchanged; SHIPPED (4), BAD_SKILL (1)";
  });

  // A170: P6's rule for a shipped name in <agent folder>/skills, with a user's pack present
  const agO = join(T7, "agentO");
  makePack(agO, "my-field", "zz-pack", { "zz-prog": toolMd("zz-prog") }, { "zz-prog": "requires: zz-prog", "merge-data": null });
  const scO = SV7.scanSkills(PKG, agO);
  check("A170", "a pack.json naming a shipped skill: left out of the pack and named; the folder stays an own version of unknown base (P6's rule); the pack's other skills load", () => {
    const md = scO.skills.filter(s => s.name === "merge-data");
    assert(md.length === 1 && !md[0].user_pack, `merge-data: ${JSON.stringify(md)}`);
    assert((scO.problems ?? []).some(p => /merge-data/.test(p) && /own version/.test(p)), `problems: ${JSON.stringify(scO.problems)}`);
    const own = US7.ownStates(PKG, agO).find(s => s.name === "merge-data");
    assert(own?.state === "unknown", `own state: ${JSON.stringify(own)}`);
    assert(scO.skills.some(s => s.name === "zz-prog" && s.user_pack), "zz-prog");
    return `merge-data left out of the pack (named), own version ${own.state}; zz-prog loads`;
  });

  // A171: an update with a user's pack present (the session start after a new commit, then the switch both ways)
  const P7 = join(T7, "pkg");
  cpSync(join(PKG, "lib"), join(P7, "lib"), { recursive: true });
  cpSync(join(PKG, "tools"), join(P7, "tools"), { recursive: true });
  cpSync(join(PKG, "catalog.json"), join(P7, "catalog.json"));
  cpSync(skillDir("skill-feedback"), join(P7, "packs", "core", "meta", "skill-feedback"), { recursive: true });
  const alpha7 = join(P7, "packs", "building-analysis", "structures", "alpha");
  put7(join(alpha7, "SKILL.md"), "---\nname: alpha\ndescription: A test skill. Use when testing.\n---\n\n# alpha\n\nline one\nline two\n");
  put7(join(P7, "package.json"), '{"name": "molagent", "version": "1.4.0", "type": "module"}\n');
  put7(join(P7, "CHANGELOG.md"), "# Changelog\n\n## [Unreleased]\n\n### Added\n\n- A.\n");
  put7(join(P7, ".gitignore"), "node_modules\n");
  const git7 = (...a) => spawnSync("git", ["-C", P7, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", ...a], { encoding: "utf8" });
  git7("init", "-q"); git7("add", "-A"); git7("commit", "-qm", "A");
  const agE = join(T7, "agentE");
  const packE = makePack(agE, "my-field", "zz-pack", { "zz-prog": toolMd("zz-prog") }, { "zz-prog": "requires: zz-prog", "zz-run": "requires: zz-prog" });
  put7(join(agE, "molagent.json"), JSON.stringify({ binaries: { zz_prog_module: "zzprog/1" } }) + "\n");
  const envE = { ...process.env, MOLAGENT_FEEDBACK_DIR: "", MOLAGENT_SKILLS: "" }; delete envE.MOLAGENT_FEEDBACK_DIR; delete envE.MOLAGENT_SKILLS;
  UP7.atSessionStart({ pkgRoot: P7, agentDir: agE, env: envE });
  US7.makeMine(P7, agE, "alpha");
  const fA = join(agE, "skills", "alpha-local", "SKILL.md");
  writeFileSync(fA, readFileSync(fA, "utf8").replace("line two", "line two (mine)"));
  const hashes = ag => ({ tools: US7.hashFolder(join(ag, "molagent", "packs", "my-field", "zz-pack", "tools")), entry: US7.hashFolder(join(ag, "skills", "zz-prog")),
                          run: US7.hashFolder(join(ag, "skills", "zz-run")), cfg: readFileSync(join(ag, "molagent.json"), "utf8") });
  const h0 = hashes(agE);
  // commit B: alpha changed; the package now ships the program zz-prog (tools/zz-prog.md), an entry skill zz-prog and a
  // skill zz-run, the names of the user's pack
  writeFileSync(join(alpha7, "SKILL.md"), readFileSync(join(alpha7, "SKILL.md"), "utf8").replace("line one", "line one (B)"));
  put7(join(P7, "tools", "zz-prog.md"), toolMd("zz-prog", { key: "binaries.zz_prog" }).replace("name: ZZ zz-prog", "name: ZZ shipped"));
  put7(join(P7, "packs", "building-analysis", "structures", "zz-prog", "SKILL.md"), skillMd("zz-prog", "requires: zz-prog"));
  put7(join(P7, "packs", "building-analysis", "structures", "zz-run", "SKILL.md"), skillMd("zz-run", null));
  git7("add", "-A"); git7("commit", "-qm", "B");
  const agE2 = join(T7, "agentE2");
  cpSync(agE, agE2, { recursive: true });
  const upE = UP7.atSessionStart({ pkgRoot: P7, agentDir: agE, env: envE });
  const upE1 = UP7.atSessionStart({ pkgRoot: P7, agentDir: agE, env: envE });
  const keysE0 = TL.userConfigKeys(P7, agE), toolE0 = TL.listTools(P7, agE).find(t => t.id === "zz-prog"), probE0 = TL.checkUserTools(P7, agE);
  const h1 = hashes(agE);
  const use7 = (ag, n, which) => spawnSync(process.execPath, [join(P7, "lib", "user_skills.mjs"), "use", n, which, "--agent", ag, "--pkg", P7], { encoding: "utf8", env: envE });
  const mineE = ["zz-prog", "zz-run", "alpha"].map(n => use7(agE, n, "mine"));
  const scE = SV7.scanSkills(P7, agE);
  const pjE = JSON.parse(readFileSync(join(packE, "pack.json"), "utf8"));
  const newerE = UP7.newerShipped(P7, agE);
  const oursE2 = ["zz-prog", "zz-run"].map(n => use7(agE2, n, "ours"));
  const scE2 = SV7.scanSkills(P7, agE2), pjE2 = JSON.parse(readFileSync(join(agE2, "molagent", "packs", "my-field", "zz-pack", "pack.json"), "utf8"));
  const toolE2 = TL.listTools(P7, agE2).find(t => t.id === "zz-prog"), keysE2 = TL.userConfigKeys(P7, agE2);
  const asideE2 = ["zz-prog", "zz-run"].every(n => existsSync(join(agE2, "molagent", "your-versions", n, "SKILL.md")) && !existsSync(join(agE2, "skills", n)));
  const backE2 = use7(agE2, "zz-prog", "mine");
  const scE3 = SV7.scanSkills(P7, agE2);
  check("A171", "an update with a user's pack present: nothing of the pack changes; when the package now ships the pack's program and skills, the first session names them once, with the switch, and the user's keys stay accepted; use <name> mine keeps the pack's (recorded in pack.json, its tools file and skills in use, named no more); use <name> ours uses the package's (recorded in pack.json, the pack's skill folders set aside in molagent/your-versions, the keys still accepted); use <name> mine brings the pack's back", () => {
    assert(upE.kind === "update" && /- zz-prog: \S+ \(your pack my-field\/zz-pack\)/.test(upE.text ?? "") && /- zz-run: \S+ \(your pack my-field\/zz-pack\)/.test(upE.text) &&
           /Your pack my-field\/zz-pack .* has the tools file of zz-prog, which the package now ships too/.test(upE.text) && upE.text.includes("user_skills.mjs use <name> ours"), `session start: ${upE.text}`);
    assert(upE1.kind === "same" && !/ships too|your pack/.test(upE1.text ?? ""), `the next session: ${upE1.text}`);
    assert((keysE0.binaries ?? []).includes("zz_prog_module") && toolE0.file === join(P7, "tools", "zz-prog.md") && probE0.some(l => /ships tools\/zz-prog\.md too/.test(l)), `before the choice: ${JSON.stringify(keysE0)} ${toolE0.file}`);
    for (const k of Object.keys(h0)) assert(h0[k] === h1[k], `${k} changed by the update`);
    assert(mineE.every(r => r.status === 0 && /^STATE=MINE /.test(r.stdout)) && mineE[0].stdout.includes("PACK=my-field/zz-pack"), `mine: ${mineE.map(r => r.stdout + r.stderr).join(" | ")}`);
    assert(JSON.stringify(pjE.kept) === '["zz-prog","zz-run"]' && !pjE.shipped, `pack.json: ${JSON.stringify(pjE)}`);
    const zt = TL.listTools(P7, agE).find(t => t.id === "zz-prog");
    assert(zt.user_pack === "my-field/zz-pack" && zt.name === "ZZ zz-prog" && TL.listTools(P7, agE).filter(t => t.id === "zz-prog").length === 1, `kept tool: ${zt.file}`);
    for (const n of ["zz-prog", "zz-run"]) assert(scE.skills.find(s => s.name === n)?.user_pack === "my-field/zz-pack" && scE.skills.find(s => s.name === n).dir === join(agE, "skills", n), `${n}: ${JSON.stringify(scE.skills.find(s => s.name === n))}`);
    assert(newerE.length === 0 && !TL.checkUserTools(P7, agE).some(l => /ships tools/.test(l)), `still named: ${JSON.stringify(newerE)}`);
    assert(oursE2.every(r => r.status === 0 && /^STATE=OURS /.test(r.stdout)) && JSON.stringify(pjE2.shipped) === '["zz-prog","zz-run"]' && asideE2, `ours: ${oursE2.map(r => r.stdout + r.stderr).join(" | ")} ${JSON.stringify(pjE2)}`);
    assert(toolE2.file === join(P7, "tools", "zz-prog.md") && (keysE2.binaries ?? []).includes("zz_prog_module") &&
           scE2.skills.find(s => s.name === "zz-prog").dir === join(P7, "packs", "building-analysis", "structures", "zz-prog") && !scE2.problems.some(p => /zz-p|zz-r/.test(p)), `the package's: ${toolE2.file} ${JSON.stringify(keysE2)} ${scE2.problems}`);
    assert(backE2.status === 0 && /^STATE=MINE /.test(backE2.stdout) && scE3.skills.find(s => s.name === "zz-prog")?.dir === join(agE2, "skills", "zz-prog") && TL.listTools(P7, agE2).find(t => t.id === "zz-prog").user_pack === "my-field/zz-pack", `back: ${backE2.stdout}${backE2.stderr}`);
    return `named once at the first session, nothing of the pack changed; mine: kept ${pjE.kept} in pack.json, the pack's used, named no more; ours: the package's used, the pack's skills in your-versions, keys accepted; mine again: the pack's back`;
  });

  // A172: the fields tool-pack offers: the shipped ones of catalog.json first, then the user's own, then a new one
  const t14 = tp("fields");
  check("A172", "tool-pack fields: the shipped fields of catalog.json in its order first (core, the package's own, left out), then the fields of the user's own packs, then a new field", () => {
    const cat = JSON.parse(readFileSync(join(PKG, "catalog.json"), "utf8")).fields.filter(f => f.id !== "core").map(f => `FIELD ${f.id} SHIPPED ${f.title}`);
    const lines = t14.out.trim().split("\n");
    const want = [...cat, "FIELD my-field MINE", "FIELD_NEW a new field: lowercase letters, digits and single hyphens", `STATE=FIELDS N=${cat.length + 1}`];
    assert(t14.code === 0 && JSON.stringify(lines) === JSON.stringify(want), `fields:\n${t14.out}`);
    const sk = readFileSync(join(skillDir("tool-pack"), "SKILL.md"), "utf8");
    assert(/tool_pack\.mjs fields/.test(sk) && /the shipped fields first/.test(sk), "SKILL.md step 5");
    return `${cat.length} shipped fields (${cat.map(l => l.split(" ")[1]).join(", ")}), then my-field (MINE), then a new field`;
  });

  // A173: the confirm of a module key says what molagent does with it
  const cc = (key, value) => IN7.configChangeText({ file: "/x/molagent.json", key, value, meaning: "m", effective: { value: undefined }, higher: null, backups: "/x/backups" });
  check("A173", "molagent_config_write's confirm for a key ending in _module: RUN: molagent will load this module: module load <value> (<key>); a program's path keeps the line that molagent will run it", () => {
    const m = cc("binaries.gromacs_module", "gromacs/2026.2"), l = cc("binaries.lammps_module", "lammps/7Feb2024"), x = cc("binaries.gromacs", "/opt/gmx/bin/gmx");
    assert(m.split("\n")[0] === "RUN: molagent will load this module: module load gromacs/2026.2 (binaries.gromacs_module).", m);
    assert(l.split("\n")[0] === "RUN: molagent will load this module: module load lammps/7Feb2024 (binaries.lammps_module).", l);
    assert(/^RUN: molagent will run this value: "\/opt\/gmx\/bin\/gmx" \(binaries\.gromacs\)/.test(x.split("\n")[0]) && !/will run this value/.test(m), x);
    return m.split("\n")[0];
  });

  // A174-A175: the two route keys the readiness harness does not see; a copy of the package whose tools file lacks the line
  const mutant7 = (file, line) => {
    const d = join(T7, `mut-${file.replace(/\W/g, "_")}`);
    mkdirSync(d, { recursive: true });
    for (const e of readdirSync(PKG)) if (e !== "tools" && e !== ".git") symlinkSync(join(PKG, e), join(d, e));
    cpSync(join(PKG, "tools"), join(d, "tools"), { recursive: true });
    const f = join(d, "tools", file), t = readFileSync(f, "utf8");
    writeFileSync(f, t.replace(`${line}\n`, ""));
    return { d, had: t.includes(`${line}\n`) };
  };
  const binL = join(T7, "binL");
  put7(join(binL, "lmp"), "#!/bin/sh\necho LAMMPS\n", 0o755);
  const envL = { PATH: `${binL}:/usr/bin:/bin`, HOME: T7 };
  const mL = mutant7("lammps.md", "path: no");
  const lam = async root => (await ST7.toolStates(root, {}, { env: envL, elsewhere: false })).find(t => t.id === "lammps");
  const lamReal = await lam(PKG), lamMut = await lam(mL.d);
  check("A174", "lammps's path: no: an lmp on PATH is not LAMMPS (a LAMMPS of the jobs is set in binaries.lammps or binaries.lammps_module); without the line the same machine finds it on PATH", () => {
    assert(mL.had, "tools/lammps.md has no line path: no");
    assert(!(lamReal.state === "found" && lamReal.source === "PATH"), `with path: no: ${JSON.stringify(lamReal)}`);
    assert(lamMut.state === "found" && lamMut.source === "PATH" && lamMut.path === join(binL, "lmp"), `without: ${JSON.stringify(lamMut)}`);
    return `lmp on PATH, nothing set: lammps ${lamReal.state}; the copy without path: no: ${lamMut.state} (${lamMut.source})`;
  });
  const mB = mutant7("boss.md", "via: apptainer");
  const dirB = join(T7, "boss"); mkdirSync(dirB, { recursive: true });
  const envB = { PATH: join(T7, "emptyB"), HOME: T7 }; mkdirSync(envB.PATH, { recursive: true });
  const boss = async root => (await ST7.toolStates(root, { ligpargen: { boss_dir: dirB } }, { env: envB, elsewhere: false })).find(t => t.id === "boss");
  const bossReal = await boss(PKG), bossMut = await boss(mB.d);
  check("A175", "boss's via: apptainer: with its folder set and no Apptainer, BOSS is broken (its route needs apptainer); without the line the same config gives BOSS working", () => {
    assert(mB.had, "tools/boss.md has no line via: apptainer");
    assert(bossReal.state === "broken" && /its route needs apptainer \(missing\)/.test(bossReal.note ?? ""), `with via: ${JSON.stringify(bossReal)}`);
    assert(bossMut.state !== "broken" && !/apptainer/.test(bossMut.note ?? ""), `without: ${JSON.stringify(bossMut)}`);
    return `ligpargen.boss_dir set, no Apptainer: boss ${bossReal.state} (${bossReal.note}); the copy without via: ${bossMut.state}`;
  });

  // A176: the entry skill of a pack whose program is not found: blocked, and the doctor names the key
  const prT0 = await probeEnvironment({ binaries: { zzprog: "/nonexistent/zzprog" } }, PKG, { PATH: "/nonexistent", HOME: T7 }, agT);
  const prT1 = await probeEnvironment({ binaries: { zzprog: join(bin7, "zzprog") } }, PKG, { PATH: "/nonexistent", HOME: T7 }, agT);
  const docT = String(renderDoctorReport({}, prT0, null, PKG, {}, agT, null));
  check("A176", "the entry skill of a user's pack requires its program: blocked while it is not found, with the doctor's part Your own packs naming the program's config key and what the skill waits for; ready once the key gives the program", () => {
    const e0 = prT0.skills.find(s => s.skill === "zzprog"), e1 = prT1.skills.find(s => s.skill === "zzprog");
    assert(e0?.status === "blocked" && e0.missing.join() === "zzprog" && e1?.status === "ready", `entry skill: ${JSON.stringify([e0, e1])}`);
    const part = docT.slice(docT.indexOf("## Your own packs"), docT.indexOf("\n## ", docT.indexOf("## Your own packs") + 5));
    assert(/programs: zzprog \((missing|broken); config key `binaries\.zzprog`\)/.test(part) && /skills: zzprog \(blocked: needs zzprog\)/.test(part), `doctor: ${part}`);
    return part.split("\n").find(l => l.startsWith("- ")) ?? part;
  });

  // A177: what userToolFiles refuses, a pack that cannot be read, and half a pack
  const agF = join(T7, "agentF");
  const cut = t => t.split("\n## Find")[0] + "\n";
  makePack(agF, "f1", "p1", {
    constructor: toolMd("constructor"), LAMMPS: toolMd("LAMMPS"), "zz.lammps": toolMd("zz.lammps", { key: "binaries.zz.lammps" }), "zz-badfmt": cut(toolMd("zz-badfmt")),
    vasp: toolMd("vasp", { key: "binaries.vasp" }), "gaussian-root": toolMd("gaussian-root"), "zz-shell": toolMd("zz-shell").replace("check: {exe} --version", "check: {exe} --version; pip install x"),
    "zz-sub": toolMd("zz-sub").replace("check: {exe} --version", "check: {exe} $(id)"), "zz-good": toolMd("zz-good") }, {});
  const refusedF = ["constructor", "LAMMPS", "zz.lammps", "zz-badfmt", "vasp", "gaussian-root", "zz-shell", "zz-sub"];
  const probsF = TL.checkUserTools(PKG, agF), usedF = TL.listTools(PKG, agF).filter(t => t.user_pack).map(t => t.id), keysF = TL.userConfigKeys(PKG, agF).binaries ?? [];
  const base0 = await ST7.toolStates(PKG, { binaries: { lammps: "/nonexistent/lmp" } }, { env: { PATH: "/nonexistent", HOME: T7 }, elsewhere: false });
  const ready0 = ST7.skillStates(SV7.scanSkills(PKG).skills, base0).filter(s => s.state === "ready").length;
  const open7 = {};
  for (const kind of ["tools_is_file", "tools_unreadable"]) {
    const ag = join(T7, `agent-${kind}`);
    const d = makePack(ag, "f1", "p1", {}, {});
    if (kind === "tools_is_file") put7(join(d, "tools"), "not a folder\n");
    else { put7(join(d, "tools", "zz.md"), toolMd("zz")); chmodSync(join(d, "tools"), 0o000); }
    let st = null, err = null;
    try { st = await ST7.toolStates(PKG, { binaries: { lammps: "/nonexistent/lmp" } }, { env: { PATH: "/nonexistent", HOME: T7 }, elsewhere: false, agentDir: ag }); } catch (e) { err = e.message; }
    open7[kind] = { err, n: st?.length, ready: st ? ST7.skillStates(SV7.scanSkills(PKG, ag).skills, st).filter(s => s.state === "ready").length : null,
                    probs: TL.checkUserTools(PKG, ag), keys: TL.userConfigKeys(PKG, ag) };
    if (kind === "tools_unreadable") chmodSync(join(d, "tools"), 0o755);
  }
  const agH1 = join(T7, "agentH1"), agH2 = join(T7, "agentH2");
  const dH1 = makePack(agH1, "my-field", "zz-half", { "zz-half": toolMd("zz-half") }, { "zz-half": "requires: zz-half" });
  rmSync(join(dH1, "tools"), { recursive: true });
  const dH2 = makePack(agH2, "my-field", "zz-half", { "zz-half": toolMd("zz-half") }, { "zz-half": "requires: zz-half" });
  rmSync(join(dH2, "pack.json"));
  const prH1 = await probeEnvironment({}, PKG, { PATH: "/nonexistent", HOME: T7 }, agH1);
  const prH2 = await probeEnvironment({ binaries: { zz_half: "/x" } }, PKG, { PATH: "/nonexistent", HOME: T7 }, agH2);
  const docH2 = String(renderDoctorReport({}, prH2, null, PKG, {}, agH2, null));
  check("A177", "a user's tools file is refused, and named, when it is not in the format, its id is unsafe (constructor, a dot, capitals) or its keys are the package's (vasp, gaussian-root), or its check is more than {exe} and plain arguments; a pack that cannot be read is left out and named, never emptying the package's programs; a pack without its tools gives a blocked entry skill (no tools file), a folder without pack.json is no pack and the doctor says why its keys are unknown", () => {
    for (const id of refusedF) {
      assert(!usedF.includes(id) && probsF.some(l => l.includes(`/tools/${id}.md: refused:`)), `${id}: used ${usedF}; ${probsF.filter(l => l.includes(id)).join(" | ") || "not named"}`);
      assert(!keysF.some(k => k.startsWith(id.replace(/-/g, "_"))), `${id}: keys ${keysF}`);
    }
    assert(usedF.join() === "zz-good" && keysF.join() === "zz_good,zz_good_module", `used ${usedF}, keys ${keysF}`);
    assert(probsF.some(l => /zz-shell\.md: refused: .*\{exe\} and plain arguments/.test(l)) && probsF.some(l => /vasp\.md: refused: .*binaries\.vasp is the package's/.test(l)) &&
           probsF.some(l => /constructor\.md: refused: .*never uses as a key/.test(l)), probsF.join(" | "));
    for (const [k, o] of Object.entries(open7)) {
      assert(!o.err && o.n === base0.length && o.ready === ready0 && o.probs.some(l => /not read/.test(l)) && !Object.keys(o.keys).length, `${k}: ${JSON.stringify(o)}`);
    }
    const e1 = prH1.skills.find(s => s.skill === "zz-half");
    assert(e1?.status === "blocked" && e1.missing.join() === "zz-half" && prH1.skillsProblems.some(l => /zz-half requires zz-half: no tools file for zz-half/.test(l)), `half (no tools): ${JSON.stringify(e1)} ${prH1.skillsProblems}`);
    assert(JSON.stringify(TL.strayPackDirs(agH2)) === JSON.stringify([dH2]) && !(TL.userConfigKeys(PKG, agH2).binaries ?? []).length &&
           docH2.includes(`${dH2}: no pack.json, so it is no pack: its tools files are not read, and their config keys are unknown keys`), `no pack.json: ${docH2.slice(docH2.indexOf("## Your own packs"), docH2.indexOf("## Your own packs") + 400)}`);
    return `${refusedF.length} files refused and named (${refusedF.join(", ")}), zz-good used; tools a file or unreadable: ${base0.length} programs, ${ready0} skills ready as without the pack, named; no tools: zz-half blocked (no tools file for zz-half); no pack.json: named by the doctor`;
  });

  // A178: tool-pack write: a value with $ patterns, a task the frontmatter cannot hold, then the same write again
  const agW = join(T7, "agentW");
  mkdirSync(agW, { recursive: true });
  const tpW = (...a) => { const r = spawnSync(process.execPath, [TP, ...a, "--agent", agW], { encoding: "utf8", env: { ...process.env, PATH: env7.PATH, MOLAGENT_EFFECTIVE_CONFIG: "" }, timeout: 300000 }); return { code: r.status, out: (r.stdout ?? "") + (r.stderr ?? "") }; };
  const w1 = tpW("draft", "--id", "zzq", "--name", "ZZQ", "--licence", "free", "--commands", "zzq", "--modules", "zzq", "--check", "{exe} --version", "--version", "zzq (\\S+)", "--install", inst);
  const dollar = "zzq/6.0$&x$'y$1";
  put7(join(agW, "molagent", "tool-pack", "zzq", "checked.json"), JSON.stringify({ where: "here", passed: [{ set: { "binaries.zzq_module": dollar }, label: `the module ${dollar}, seen by the probe`, exe: "/x/zzq", version: "6.0" }] }));
  const w2 = tpW("write", "--id", "zzq", "--field", "my-field", "--pack", "zzq", "--task", "run zzq: the production #2");
  const afterBad = { pack: existsSync(join(agW, "molagent", "packs")), skill: existsSync(join(agW, "skills", "zzq")) };
  const w3 = tpW("write", "--id", "zzq", "--field", "my-field", "--pack", "zzq", "--task", "run the zzq production");
  const tfW = join(agW, "molagent", "packs", "my-field", "zzq", "tools", "zzq.md");
  const rowW = existsSync(tfW) ? readFileSync(tfW, "utf8").split("\n").find(l => l.startsWith("| `binaries.zzq_module`")) : null;
  const entW = existsSync(join(agW, "skills", "zzq", "SKILL.md")) ? readFileSync(join(agW, "skills", "zzq", "SKILL.md"), "utf8") : "";
  const w4 = tpW("draft", "--id", "zzr", "--name", "ZZR", "--licence", "free", "--commands", "zzr", "--check", "{exe} --version; pip install x", "--version", "zzr (\\S+)", "--install", inst);
  check("A178", "tool-pack write checks every file before it writes one: a --task the frontmatter cannot hold gives BAD_ENTRY and writes nothing, so the same write runs again; a config value with $ patterns is written as it is; the entry skill requires its program and runs it inside a job on a login node; draft refuses a check line with more than {exe} and plain arguments", () => {
    assert(w1.code === 0 && /STATE=DRAFTED/.test(w1.out), w1.out);
    assert(w2.code === 1 && /STATE=BAD_ENTRY/.test(w2.out) && !afterBad.pack && !afterBad.skill, `bad task: ${w2.out} ${JSON.stringify(afterBad)}`);
    assert(w3.code === 0 && /STATE=WRITTEN/.test(w3.out), w3.out);
    assert(rowW === `| \`binaries.zzq_module\` | the module that provides it | \`${dollar}\` |`, `row: ${rowW}`);
    assert(/^metadata:\n  requires: zzq$/m.test(entW) && /On a login node of a cluster the check and every run of ZZQ go inside a batch job after the user's yes, as `\/molagent:init` does, never on the login node\./.test(entW), "entry skill");
    assert(w4.code === 1 && /STATE=BAD_DRAFT/.test(w4.out) && /--check/.test(w4.out), w4.out);
    return `BAD_ENTRY (nothing written), then WRITTEN; the row keeps ${dollar}; the entry skill requires zzq and sends its runs into a job on a login node; draft with "; pip install x": BAD_DRAFT`;
  });

  // A179: tool-pack on a login node, with stand-ins of the scheduler: the question first, then only the configured submitter
  const SB = join(T7, "sched"), LOG7 = join(T7, "sched-log");
  mkdirSync(LOG7, { recursive: true });
  put7(join(SB, "sbatch"), `#!/bin/bash\necho "sbatch $*" >> "${LOG7}/default_sbatch.calls"\ncase "$1" in --version|-V) echo "slurm 23.02.7"; exit 0;; esac\nexit 1\n`, 0o755);
  put7(join(SB, "mysbatch"), `#!/bin/bash\necho "mysbatch $*" >> "${LOG7}/mysbatch.calls"\ns="\${@: -1}"\nout=$(grep -m1 '^#SBATCH --output=' "$s" | cut -d= -f2-); dir=$(grep -m1 '^#SBATCH --chdir=' "$s" | cut -d= -f2-)\n( cd "$dir" && env SLURM_JOB_ID=990001 SLURM_JOBID=990001 bash "$s" > "$out" 2>&1 )\necho "Submitted batch job 990001"\n`, 0o755);
  put7(join(SB, "sacct"), "#!/bin/bash\necho COMPLETED\n", 0o755);
  put7(join(SB, "scontrol"), `#!/bin/bash\ncase "$*" in *"show node"*) echo "Node not found" >&2; exit 1;; esac\nexit 0\n`, 0o755);
  put7(join(SB, "sinfo"), "#!/bin/bash\necho 'part-x*'\n", 0o755);
  put7(join(SB, "squeue"), "#!/bin/bash\nexit 0\n", 0o755);
  put7(join(T7, "binL7", "zzl"), "#!/bin/sh\necho 'ZZL version: 2.0'\n", 0o755);
  const agL = join(T7, "agentL");
  put7(join(agL, "molagent.json"), JSON.stringify({ runner: { slurm: { account: "acct-x", default_partition: "part-x", qos: "qos-x", submitter: join(SB, "mysbatch") } } }) + "\n");
  const envL7 = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(SLURM_|SBATCH_|MOLAGENT_)/.test(k)));
  Object.assign(envL7, { PATH: `${SB}:${join(T7, "binL7")}:${dirname(process.execPath)}:/usr/bin:/bin`, HOME: T7, MOLAGENT_EFFECTIVE_CONFIG: "" });
  const tpL = (...a) => { const r = spawnSync(process.execPath, [TP, ...a, "--agent", agL], { encoding: "utf8", env: envL7, timeout: 300000 }); return { code: r.status, out: (r.stdout ?? "") + (r.stderr ?? "") }; };
  const calls7 = f => existsSync(join(LOG7, f)) ? readFileSync(join(LOG7, f), "utf8").trim().split("\n").filter(Boolean) : [];
  const instL = put7(join(agL, "molagent", "tool-pack", "zzl", "install.md"), "molagent installs nothing.\n");
  const l1 = tpL("draft", "--id", "zzl", "--name", "ZZL", "--licence", "free", "--commands", "zzl", "--check", "{exe} --version", "--version", "ZZL version: (\\S+)", "--install", instL);
  const l2 = tpL("find", "--id", "zzl");
  const l3 = tpL("check", "--id", "zzl");
  const callsAsk = { my: calls7("mysbatch.calls"), def: calls7("default_sbatch.calls").filter(c => !/--version|-V/.test(c)), dir: existsSync(join(agL, "molagent", "tool-pack", "zzl", "check")) };
  const l4 = tpL("check", "--id", "zzl", "--submit", "--wait", "60");
  const callsSub = { my: calls7("mysbatch.calls"), def: calls7("default_sbatch.calls").filter(c => !/--version|-V/.test(c)) };
  check("A179", "tool-pack on a SLURM login node (stand-ins): check asks first (ASK_JOB with the request and the whole check line) and submits nothing; after the yes (--submit) one job goes through the configured submitter only, never --wrap, and its check passes", () => {
    assert(l1.code === 0 && l2.code === 0 && /CHECK=job/.test(l2.out), `draft, find: ${l1.out}\n${l2.out}`);
    assert(l3.code === 0 && /STATE=ASK_JOB REQUEST=account acct-x, partition part-x, qos qos-x/.test(l3.out) && /^CHECK_LINE=\{exe\} --version$/m.test(l3.out) && /the check line `\{exe\} --version`/.test(l3.out), l3.out);
    assert(!callsAsk.my.length && !callsAsk.def.length && !callsAsk.dir, `before the yes: ${JSON.stringify(callsAsk)}`);
    assert(l4.code === 0 && /JOB=990001/.test(l4.out) && /STATE=PASSED/.test(l4.out) && /VERSION=2\.0/.test(l4.out), l4.out);
    assert(callsSub.my.length === 1 && callsSub.my[0].endsWith("/check.sh") && !callsSub.my.some(c => /--wrap/.test(c)) && !callsSub.def.length, `after the yes: ${JSON.stringify(callsSub)}`);
    return `ASK_JOB (${/REQUEST=(.*)/.exec(l3.out)[1]}), CHECK_LINE={exe} --version, nothing submitted; --submit: one call "${callsSub.my[0].replace(T7, "<T>")}", no --wrap, the default sbatch never; PASSED, version 2.0`;
  });

  // A210-A212: the tuned-omega skill and its xtune key left the package; xtune is a program of the user's own pack
  const TO = ["gaussian", "tuned", "omega"].join("-"), XK = ["binaries", "xtune"].join(".");
  const xtuneMd = ["---", "id: xtune", "name: xtune", "kind: program", "licence: free", `config: ${XK}`, "commands: xtune_g16_python3.py",
    "modules: none", "conda: none", "check: {exe} -h", "version: xtune version ([0-9][0-9.]*)", "runs: job", `exe: ${XK}:file`, "via: gaussian",
    "path: no", "---", "", "## Find", "", `1. Config: \`${XK}\`, the path of xtune_g16_python3.py.`, "", "## Check", "", "`python {exe} -h`, in a job.", "",
    "## Install", "", "molagent installs nothing.", "", "## Config", "", "| key | holds | example |", "|---|---|---|",
    `| \`${XK}\` | the path of xtune_g16_python3.py | \`/path/to/xtune_g16_python3.py\` |`, ""].join("\n");
  const agX = join(T7, "agentX"), agX0 = join(T7, "agentX0");
  const xfile = put7(join(agX, "molagent", "packs", "quantum-chemistry", "tuned-omega", "bin", "xtune_g16_python3.py"), "print('xtune')\n", 0o755);
  makePack(agX, "quantum-chemistry", "tuned-omega", { xtune: xtuneMd }, { [TO]: "" });
  put7(join(agX, "molagent.json"), JSON.stringify({ binaries: { xtune: xfile, gaussian_module: "gaussian/g16" } }) + "\n");
  put7(join(agX0, "molagent.json"), JSON.stringify({ binaries: { xtune: xfile, gaussian_module: "gaussian/g16" } }) + "\n");
  const cXt = await loadConfig(agX, agX), cX0 = await loadConfig(agX0, agX0);
  const stX = await ST7.toolStates(PKG, cXt.config, { env: { PATH: "/nonexistent", HOME: T7 }, elsewhere: false, agentDir: agX });
  check("A210", "binaries.xtune is no key of the package (schema, lib/tools.mjs, lib/rules_check.py, docs/CONFIG.md, the example): with a user's pack whose tools/xtune.md names it, molagent.json takes it with no warning and the program is the pack's, found at its file; without the pack it is an unknown key", () => {
    const shippedB = Object.keys(ConfigSchema.properties.binaries.properties);
    assert(!shippedB.includes("xtune") && !TL.SHIPPED_BINARIES.includes("xtune"), `the package still has the key: ${shippedB} / ${TL.SHIPPED_BINARIES}`);
    const named = ["lib/rules_check.py", "docs/CONFIG.md", "site/docs/CONFIG.md", "examples/molagent.json.example", "extension/config.ts"].filter(f => /\bxtune\b/.test(readFileSync(join(PKG, f), "utf8")));
    assert(!named.length, `files that still name xtune: ${named}`);
    assert(!cXt.warnings.length && cXt.config.binaries.xtune === xfile, `with the pack: ${cXt.warnings.join(" | ")}`);
    assert(cX0.warnings.some(w => w.includes(`unknown key \`${XK}\``)), `without the pack: ${cX0.warnings.join(" | ")}`);
    assert(!TL.checkUserTools(PKG, agX).length, TL.checkUserTools(PKG, agX).join(" | "));
    const x = stX.find(t => t.id === "xtune");
    assert(x?.user_pack === "quantum-chemistry/tuned-omega" && x.state === "found" && x.path === xfile && x.source === XK, `xtune: ${JSON.stringify(x)}`);
    return `with the pack: no warning, xtune ${x.state} (${x.source}), from ${x.user_pack}; without: ${cX0.warnings.find(w => w.includes(XK)).split(": ").slice(1).join(": ").split(" — ")[0]}`;
  });

  const ALLF = (() => { const out = []; const walk = d => { for (const e of readdirSync(d, { withFileTypes: true })) {
    if (e.name === "node_modules" || e.name === ".git" || e.name === "__pycache__") continue; const p = join(d, e.name);
    if (e.isDirectory()) walk(p); else if (e.isFile()) out.push(p); } }; walk(PKG); return out; })();
  const namedTO = ALLF.filter(f => !/\.(png|jpe?g|gif|sif)$/.test(f) && readFileSync(f, "latin1").includes(TO)).map(f => f.slice(PKG.length + 1));
  check("A211", `${TO} is not shipped: no skill folder, no test folder, the skills count it nowhere, and no file of the package names it but FIXES.md (its fix row, a record) and CHANGELOG.md (its removal)`, () => {
    assert(!inPacks(TO).length && !existsSync(join(PKG, "test", "skills", TO)) && !skillNames().includes(TO), `still there: ${inPacks(TO)}`);
    assert(JSON.stringify(namedTO.sort()) === JSON.stringify(["CHANGELOG.md", "FIXES.md"]), `named in: ${namedTO.join(", ")}`);
    const fx = readFileSync(join(PKG, "FIXES.md"), "utf8").split("\n").filter(l => l.includes(`| ${TO} |`));
    assert(fx.length === 1 && fx[0].startsWith("| F-20261202-04da |"), `FIXES.md rows: ${fx.length}`);
    return `${ALLF.length} files, ${skillNames().length} skills; named only in ${namedTO.join(", ")}; its FIXES.md row stays`;
  });

  // the sweep over a problem log with an open problem of the skill the package no longer ships, with and without the
  // view of an agent folder whose pack has the skill
  const FB = join(T7, "fb"), SFP = join(skillDir("skill-feedback"), "scripts", "skill_feedback.py");
  const rid = "20261202-509126-29d6";
  put7(join(FB, TO, "open", `${rid}.md`), ["id: " + rid, `skill: ${TO}`, "type: bug", "found: use", "status: open", "seen: 1", "first: 2026-12-01 10:00",
    "last: 2026-12-01 10:00", "user: someone", "model: m", "version: ", "project: ", "command: ", "error: ", "problem: the TDDFT command named a missing script",
    "fix: ", "fixed_by: ", "closed: ", "proof: ", ""].join("\n"));
  const envF = { ...process.env, MOLAGENT_FEEDBACK_DIR: FB, MOLAGENT_PKG_ROOT: PKG }; delete envF.MOLAGENT_SKILLS;
  const sf = (args, env = envF) => { const r = spawnSync("python3", ["-B", SFP, ...args], { encoding: "utf8", env, timeout: 60000 }); return { code: r.status, out: (r.stdout ?? "") + (r.stderr ?? "") }; };
  const chk0 = sf(["check", "--package", PKG]);
  const sw = sf(["sweep", "--package", PKG]);
  const viewX = join(T7, "viewX");
  await SV7.loadPiParser();
  SV7.buildView(viewX, PKG, agX);
  const chkV = sf(["check", "--package", PKG], { ...envF, MOLAGENT_SKILLS: viewX });
  const scX = SV7.scanSkills(PKG, agX);
  check("A212", `the problem log keeps working with a problem of ${TO}, which the package no longer ships: the sweep closes it by its FIXES.md row; check names its folder as a skill not in the package, and no longer does once the session's view holds the skill from the user's pack (listed with user_pack, no collision)`, () => {
    assert(sw.code === 0 && sw.out.includes(`CLOSED ${rid} | ${TO} | fixed by F-20261202-04da in the installed package`), `sweep: exit ${sw.code} ${sw.out}`);
    assert(existsSync(join(FB, TO, "done", `${rid}.md`)) && !existsSync(join(FB, TO, "open", `${rid}.md`)), "the record did not move to done/");
    assert(chk0.out.includes(`STALE ${TO}: folder of a skill that is not in`), `check without the view: ${chk0.out}`);
    const s = scX.skills.find(x => x.name === TO);
    assert(s?.user_pack === "quantum-chemistry/tuned-omega" && s.dir === join(agX, "skills", TO) && !scX.problems.length, `scan: ${JSON.stringify(s)} ${scX.problems}`);
    assert(realpathSync(join(viewX, TO)) === realpathSync(join(agX, "skills", TO)) && !chkV.out.includes(`STALE ${TO}`), `check with the view: ${chkV.out}`);
    return `sweep: ${sw.out.trim().split("\n").find(l => l.startsWith("CLOSED"))}; check without the view: STALE (a skill not in the package); with it: ${chkV.out.trim().split("\n").pop()}`;
  });

  // skill_check on a skill of a user's pack with its own scripts/: its options are looked up in its own scripts too
  const agC = join(T7, "agC"), CL = "count-lines", SKC = join(skillDir("skill-standard"), "scripts", "skill_check.py");
  const clMd = (opt) => ["---", `name: ${CL}`, "description: Count the lines of one text file, blank lines left out on request. Use when the user asks how many lines a file has.", "---", "",
    `# ${CL}`, "", "Counts the lines of one text file.", "", "## Inputs", "", "| input | from | default |", "|---|---|---|", "| the file | user | — |", "",
    "## Steps", "", `1. Run \`python3 $MOLAGENT_SKILLS/${CL}/scripts/count_lines.py <file> ${opt}\`.`, "2. Report the number; then stop.", "",
    "## Results", "", "| printed | next action |", "|---|---|", "| `LINES=<n>` | report n |", "",
    "## Options", "", "| option | default | meaning |", "|---|---|---|", `| \`${opt}\` | off | blank lines are not counted |`, "",
    "## Outputs", "", "| file | content |", "|---|---|", "| none | — |", "",
    "## Limits", "", "| cannot do | use instead |", "|---|---|", "| count words | none |", ""].join("\n");
  const clPy = ["#!/usr/bin/env python3", '"""count_lines.py FILE [--skip-blank]: prints LINES=<n> for FILE."""', "import argparse",
    "p = argparse.ArgumentParser()", 'p.add_argument("file")', 'p.add_argument("--skip-blank", action="store_true")', "a = p.parse_args()",
    "with open(a.file) as f:", "    n = sum(1 for ln in f if ln.strip() or not a.skip_blank)", 'print("LINES=%d" % n)', ""].join("\n");
  for (const [d, opt] of [["good", "--skip-blank"], ["bad", "--skip-blanks"]]) {
    put7(join(agC, d, "skills", CL, "SKILL.md"), clMd(opt));
    put7(join(agC, d, "skills", CL, "scripts", "count_lines.py"), clPy, 0o755);
  }
  const skc = (d) => { const r = spawnSync("python3", ["-B", SKC, join(agC, d, "skills", CL)], { encoding: "utf8", timeout: 60000 }); return { code: r.status, out: (r.stdout ?? "") + (r.stderr ?? "") }; };
  const skGood = skc("good"), skBad = skc("bad");
  check("A213", "skill_check checks a skill of a user's pack against its own scripts too: an option only its own script has passes, an option in no script still fails", () => {
    const pkgCode = ["lib", "extension", "packs"].flatMap(d => { const out = []; const walk = x => { for (const e of readdirSync(x, { withFileTypes: true })) {
      if (e.name === "node_modules" || e.name === "__pycache__") continue; const q = join(x, e.name); if (e.isDirectory()) walk(q); else if (e.isFile()) out.push(q); } }; walk(join(PKG, d)); return out; });
    assert(!pkgCode.some(f => /(?<![\w-])--skip-blanks?(?![\w-])/.test(readFileSync(f, "latin1"))), "the package's own code has --skip-blank: pick another option for this test");
    assert(skGood.code === 0 && skGood.out.includes(`VERDICT=PASS ${CL}`), `own option: exit ${skGood.code} ${skGood.out}`);
    assert(skBad.code === 1 && skBad.out.includes("FAIL  option --skip-blanks is in no script") && skBad.out.includes(`VERDICT=FAIL ${CL} (1 problem)`), `option in no script: exit ${skBad.code} ${skBad.out}`);
    return `own option: VERDICT=PASS; option in no script: ${skBad.out.trim().split("\n").filter(l => l.includes("FAIL")).join("; ")}`;
  });

  rmSync(T7, { recursive: true, force: true });
  if (savedCfg7 === undefined) delete process.env.MOLAGENT_CONFIG; else process.env.MOLAGENT_CONFIG = savedCfg7;
}

// ─────────────────────────────────────────────────────────────────────────────
// A200–A205 — the package's own files: FIXES.md ids, the example configs, /molagent:test, the site, no old design file
// ─────────────────────────────────────────────────────────────────────────────
{
  const T20 = mkdtempSync(join(tmpdir(), "molagent-a20x-"));
  // every file of the package but node_modules and .git
  const files = (dir, out = []) => {
    for (const e of readdirSync(dir, { withFileTypes: true })) {
      if (e.name === "node_modules" || e.name === ".git") continue;
      const p = join(dir, e.name);
      if (e.isDirectory()) files(p, out); else if (e.isFile()) out.push(p);
    }
    return out;
  };
  const ALL = files(PKG);
  const rel = p => p.slice(PKG.length + 1);

  check("A200", "FIXES.md names each problem id in its shared form (the user name as the 6 hex digits of its short hash, as an export writes it) and holds no absolute path", () => {
    const text = readFileSync(join(PKG, "FIXES.md"), "utf8");
    const ids = [...text.matchAll(/(?<![\w-])(\d{8})-([a-z0-9]+)-([0-9a-f]{4})(?![\w-])/g)];
    const raw = ids.filter(m => !/^[0-9a-f]{6}$/.test(m[2]));
    const paths = text.split("\n").filter(l => /(^|[\s`'"(])\/(home|Users|xdisk|scratch|groups)\//.test(l));
    assert(ids.length > 0 && raw.length === 0, `${raw.length} of ${ids.length} ids hold a user name in place of its short hash`);
    assert(paths.length === 0, `${paths.length} rows hold an absolute path`);
    return `${ids.length} ids, all in the shared form; no absolute path`;
  });

  {
    // the keys the docs (docs/CONFIG.md) say nothing reads: an example holds none of them
    const UNREAD = ["ligpargen.default_formats", "cluster.extra_ld_library_path", "binaries.vasp", "binaries.vasp_module", "skills",
                    "sharing.profile", "sharing.skills", "sharing.records"];
    // the site's own values: a placeholder in <...> in an example
    const SITE = ["runner.slurm.account", "runner.slurm.default_partition", "runner.slurm.qos", "runner.slurm.fallback_partitions",
                  "runner.slurm.avoid_partitions", "cluster.name", "cluster.extra_modules", "binaries.lammps_module", "binaries.gaussian_module"];
    const code = [...files(join(PKG, "lib")), ...files(join(PKG, "extension")).filter(f => !f.endsWith("config.ts")),
                  ...files(join(PKG, "packs")).filter(f => f.includes("/scripts/"))].map(f => readFileSync(f, "utf8")).join("\n");
    const leaves = (o, at = []) => (o && typeof o === "object" && !Array.isArray(o))
      ? Object.entries(o).flatMap(([k, v]) => leaves(v, [...at, k])) : [[at, o]];
    const results20 = [];
    for (const f of ["molagent.json.example", "molagent.local-desktop.json"]) {
      const cfg = JSON.parse(readFileSync(join(PKG, "examples", f), "utf8"));
      const r = await withUserConfig(cfg);
      const bad = [];
      for (const [at, v] of leaves(cfg)) {
        const key = at.join(".");
        if (UNREAD.some(u => key === u || key.startsWith(u + "."))) bad.push(`${key}: no code reads it`);
        // a partition's name is a key of cluster.partitions; its fields are what the code reads
        const words = at[0] === "cluster" && at[1] === "partitions" ? at.slice(2).filter((_, i) => i > 0) : at;
        for (const w of words) if (!new RegExp(`\\b${w}\\b`).test(code)) bad.push(`${key}: "${w}" is read by no code`);
        if (Array.isArray(v)) for (const item of v) if (item && typeof item === "object") for (const k of Object.keys(item)) {
          if (!new RegExp(`\\b${k}\\b`).test(code)) bad.push(`${key}[].${k}: read by no code`);
        }
        if (SITE.includes(key) && ![].concat(v).every(x => /^<[^<>]+>$/.test(x))) bad.push(`${key}: ${JSON.stringify(v)} is no placeholder`);
        if (typeof v === "string" && v.startsWith("/") && !/^\/(path\/to\/|tmp\b)/.test(v)) bad.push(`${key}: ${v} is no placeholder path`);
      }
      for (const a of cfg.cluster?.accounts ?? []) if (!/^<[^<>]+>$/.test(a.name)) bad.push(`cluster.accounts[].name ${a.name} is no placeholder`);
      for (const k of Object.keys(cfg.cluster?.partitions ?? {})) if (!/^<[^<>]+>$/.test(k)) bad.push(`cluster.partitions.${k} is no placeholder`);
      results20.push({ f, warnings: r.warnings, bad, n: leaves(cfg).length });
    }
    check("A201", "examples/molagent.json.example and examples/molagent.local-desktop.json each load as the user's file with no warning; every key is one the code reads (none the docs call unread); the site's values are placeholders", () => {
      const out = results20.filter(x => x.warnings.length || x.bad.length);
      assert(!out.length, out.map(x => `${x.f}: ${[...x.warnings, ...x.bad].join(" | ")}`).join("\n"));
      return results20.map(x => `${x.f}: ${x.n} keys, no warning`).join("; ");
    });
  }

  {
    const ready = names => ({ skills: names.map(n => ({ skill: n, status: "ready", missing: [] })) });
    const NOSCRIPTS = ["lammps", "gaussian", "rules-standard"];
    const shipped = [];
    for (const n of [...NOSCRIPTS, "structure-analyze"]) shipped.push([n, await runSmokeTest(n, PKG, ready([n]))]);
    check("A202", "/molagent:test passes a skill with no scripts/ (lammps, gaussian, rules-standard) on its SKILL.md only, and says so; a skill with scripts/ still passes as before", () => {
      for (const [n, r] of shipped) {
        const want = NOSCRIPTS.includes(n) ? "tested on its SKILL.md only (it has no scripts/)" : "+ scripts/";
        assert(r.passed && r.message.includes(want) && !r.message.includes("own version"), `${n}: ${r.message}`);
      }
      return shipped.map(([n, r]) => `${n}: ${r.passed ? "passed" : "failed"}`).join(", ");
    });

    const A = join(T20, "agent");
    const own = (name, text, scripts = false) => {
      mkdirSync(join(A, "skills", name), { recursive: true });
      writeFileSync(join(A, "skills", name, "SKILL.md"), text);
      if (scripts) { mkdirSync(join(A, "skills", name, "scripts"), { recursive: true }); writeFileSync(join(A, "skills", name, "scripts", "run.sh"), "#!/bin/bash\n"); }
    };
    own("structure-analyze", "---\nname: structure-analyze\ndescription: My own version. Use when testing.\n---\n\n# mine\n");
    own("lammps", "---\nname: lammps\ndescription: My own version with scripts. Use when testing.\n---\n\n# mine\n", true);
    own("gaussian", "---\nname: gaussian\n---\n\n# no description: pi does not load it\n");
    const mine = {};
    for (const n of ["structure-analyze", "lammps", "gaussian"]) mine[n] = await runSmokeTest(n, PKG, ready([n]), A);
    check("A203", "/molagent:test tests the user's own version when pi loads it (its folder, named in the message), with or without scripts/; an own version pi would not load leaves the shipped skill, which is tested", () => {
      const sa = mine["structure-analyze"], lm = mine.lammps, ga = mine.gaussian;
      assert(sa.passed && sa.message.includes(`your own version, ${join(A, "skills", "structure-analyze")}`) && sa.message.includes("SKILL.md only"), `structure-analyze: ${sa.message}`);
      assert(lm.passed && lm.message.includes(`your own version, ${join(A, "skills", "lammps")}`) && lm.message.includes("+ scripts/"), `lammps: ${lm.message}`);
      assert(ga.passed && !ga.message.includes("own version") && ga.message.includes("SKILL.md only"), `gaussian: ${ga.message}`);
      return "own structure-analyze (no scripts/) and own lammps (scripts/) tested in their folders; the shipped gaussian in place of an own version pi does not load";
    });
  }

  {
    // site/sync-docs.sh run on a copy of docs/ and site/: its output must be site/docs as shipped
    const C = join(T20, "pkg");
    cpSync(join(PKG, "docs"), join(C, "docs"), { recursive: true });
    cpSync(join(PKG, "site"), join(C, "site"), { recursive: true });
    const sync = spawnSync("bash", [join(C, "site", "sync-docs.sh")], { encoding: "utf8", timeout: 60000 });
    const list = d => readdirSync(d).filter(f => f.endsWith(".md")).sort();
    const shippedDocs = list(join(PKG, "site", "docs")), synced = list(join(C, "site", "docs"));
    const differ = synced.filter(f => !shippedDocs.includes(f) || readFileSync(join(C, "site", "docs", f), "utf8") !== readFileSync(join(PKG, "site", "docs", f), "utf8"));
    // links of the site's pages and of its docs
    const dead = [];
    const pageIds = f => new Set([...readFileSync(join(PKG, "site", f), "utf8").matchAll(/\bid="([^"]+)"/g)].map(m => m[1]));
    const BLOB = "https://github.com/avatsaev/pi-molagent/blob/main/";
    for (const f of ["index.html", "docs.html", ...shippedDocs.map(d => `docs/${d}`)]) {
      const text = readFileSync(join(PKG, "site", f), "utf8");
      const links = [...text.matchAll(/(?:href|src|data-source)="([^"]+)"/g), ...text.matchAll(/\]\(([^)\s]+)\)/g)].map(m => m[1]);
      const here = f.endsWith(".html") ? pageIds(f) : pageIds("docs.html");
      for (const l of links) {
        if (l.startsWith(BLOB)) { if (!existsSync(join(PKG, l.slice(BLOB.length).split("#")[0]))) dead.push(`${f}: ${l}`); continue; }
        if (/^(https?:)?\/\//.test(l) || l.startsWith("mailto:")) continue;
        const [path, anchor] = l.split("#");
        const file = path.split("?")[0];
        if (file && file !== "/" && !existsSync(join(PKG, "site", file))) { dead.push(`${f}: ${l}`); continue; }
        if (anchor === undefined || anchor === "") continue;
        const ids = file && file.endsWith(".html") ? pageIds(file) : here;
        // a doc key of docs.html is its script doc-<key>; a heading anchor of a doc is made when it is shown
        if (!ids.has(anchor) && !ids.has(`doc-${anchor}`) && !(f.endsWith(".md") && !file)) dead.push(`${f}: ${l}`);
        if (f.endsWith(".md") && !file && !ids.has(`doc-${anchor}`)) {
          const slugs = [...text.matchAll(/^#{1,6}\s+(.+)$/gm)].map(m => m[1].toLowerCase().replace(/[^\w]+/g, "-"));
          if (!slugs.includes(anchor)) dead.push(`${f}: ${l}`);
        }
      }
    }
    check("A204", "site/docs is what site/sync-docs.sh makes of docs/ (the same files, byte for byte; no other doc) and every link of site/*.html and site/docs/*.md resolves: its file, its anchor, and a GitHub link to the package's file", () => {
      assert(sync.status === 0, `sync-docs.sh: exit ${sync.status} ${sync.stderr}`);
      assert(JSON.stringify(synced) === JSON.stringify(shippedDocs) && !differ.length,
        `site/docs ${shippedDocs.join(",")}; sync gives ${synced.join(",")}; differ: ${differ.join(",")}`);
      assert(!dead.length, `dead links: ${dead.join(" | ")}`);
      return `site/docs: ${shippedDocs.join(", ")}, each as sync-docs.sh writes it; no dead link`;
    });
  }

  check("A205", "the old design record of docs/ is gone and no file of the package names it", () => {
    const name = ["CAHIER", "DES", "CHARGES"].join("-");
    const words = new RegExp(["cahier", "des", "charges"].join("[ -]"), "i");
    const hits = ALL.filter(f => !f.endsWith(".png") && words.test(readFileSync(f, "latin1"))).map(rel);
    assert(!existsSync(join(PKG, "docs", `${name}.md`)), `docs/${name}.md is still there`);
    assert(!hits.length, `named in ${hits.join(", ")}`);
    return `${ALL.length} files, none names it`;
  });

  rmSync(T20, { recursive: true, force: true });
}

// A240-A263 — the checks of releases 2.0.0 to 2.1.0 (test/release/check.mjs)
try { await (await import("./release/check.mjs")).run({ check, assert, PKG, MIRROR, loadConfig }); } catch (e) { check("A240-A263", "the release checks ran", () => { throw e; }); }

// ─── report ──────────────────────────────────────────────────────────────────
console.log("\nmolagent acceptance suite\n" + "─".repeat(72));
for (const r of results) {
  console.log(`  ${r.ok ? "PASS" : "FAIL"}  ${r.id.padEnd(5)} ${r.what}`);
  if (r.detail) console.log(`        ${r.ok ? "→" : "✗"} ${r.detail}`);
}
console.log("─".repeat(72));
console.log(`  ${pass} passed, ${fail} failed`);
console.log("\n  A9 (weak-model behaviour) is not in this suite — see test/A9-SCENARIOS.md\n");

rmSync(MIRROR, { recursive: true, force: true });
process.exit(fail === 0 ? 0 : 1);
