// forcefield-opls: one check per fixed problem of its scripts (the problem id is in each description).
import { writeFileSync, readFileSync, existsSync, mkdirSync, rmSync, copyFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";
import "./engine.mjs";
import "./ligpargen.mjs";

const SCRIPTS = join(PKG, "skills", "forcefield-opls", "scripts");
const IN = join(PKG, "skills", "forcefield-opls", "examples", "inputs");
const tmp = tempDir("forcefield-opls");
const cfg = join(tmp, "config.json");
writeFileSync(cfg, JSON.stringify({
  runner: { mode: "slurm", slurm: { default_partition: "standard", submitter: "sbatch" } },
  ligpargen: { conda_profile: "/nonexistent/conda.sh", conda_env: "x" } }));
const env = { MOLAGENT_PKG_ROOT: PKG, MOLAGENT_EFFECTIVE_CONFIG: cfg };
let n = 0;
const readPlan = (dir) => {
  const pj = join(dir, ".job", "plan.json");
  return existsSync(pj) ? JSON.parse(readFileSync(pj, "utf8")) : null;
};
const plan = (input, ...extra) => {
  const dir = join(tmp, `p${n++}`);
  const src = input.startsWith("/") ? input : join(IN, input);
  const r = run("python3", [join(SCRIPTS, "opls_plan.py"), src, dir, "--improper-style", "harmonic", ...extra], env);
  return { code: r.code, text: r.out + r.err, dir, plan: readPlan(dir) };
};
const redesign = (pj, ...extra) => {
  const r = run("python3", [join(SCRIPTS, "opls_plan.py"), "redesign", pj, ...extra], env);
  return { code: r.code, text: r.out + r.err, plan: JSON.parse(readFileSync(pj, "utf8")) };
};
const deferredPlan = (extra) => {   // the plan.json a chain that must be relaxed first leaves for the job
  const dir = join(tmp, `d${n++}`);
  for (const d of [".job", "work", "logs"]) mkdirSync(join(dir, d), { recursive: true });
  const pj = join(dir, ".job", "plan.json");
  writeFileSync(pj, JSON.stringify({ route: "deferred", outdir: dir, workdir: join(dir, "work"), resname: "PM6",
    structure: { path: join(IN, "pm6.mol2") }, max_fragment_atoms: 120, force_fragment: true, ...extra }));
  return pj;
};
const tail = (r) => `exit ${r.code}, route ${r.plan && r.plan.route}\n${r.text.slice(-300)}`;
const reportMd = (name, extra) => {   // details/REPORT.md of a finished, tidied run with a made-up plan
  const dir = join(tmp, name);
  for (const d of [".job", "details/logs"]) mkdirSync(join(dir, d), { recursive: true });
  for (const f of ["final.lmp", "details/final.mol2", "details/final.FF.txt"]) writeFileSync(join(dir, f), "x\n");
  writeFileSync(join(dir, ".job/STATE"), "DONE\n");
  writeFileSync(join(dir, ".job/plan.json"), JSON.stringify({ molname: "m", mode: "as-is", route: "whole",
    route_reason: "r", charge_model: "CM1A-LBCC", improper_style: "harmonic", opt: 0, tidied: true,
    input: { path: "m.mol2", atoms: 3, heavy: 1, formula: "H2O", sha256: "0".repeat(64) }, ...extra }));
  const r = run("python3", [join(SCRIPTS, "finish.py"), "report", dir], env);
  const p = join(dir, "details/REPORT.md");
  return existsSync(p) ? readFileSync(p, "utf8") : `no REPORT.md: ${r.err.slice(-300)}`;
};
const part = (md, from, to) => md.slice(Math.max(0, md.indexOf(from)), md.indexOf(to) > 0 ? md.indexOf(to) : undefined);

try {
  check("forcefield-opls-1", "62c6: a fragment option that cannot be met stops with NEEDS_INPUT, not a stand-in plan", () => {
    for (const [input, extra, want] of [
      ["pm6.mol2", ["--force-fragment"], /nothing to cut/],
      ["bo.mol2", ["--bridge-radius", "6"], /--bridge-radius 6 does not produce a usable design/],
      ["pm6.mol2", ["--force-fragment", "--max-fragment-atoms", "40"], /--max-fragment-atoms 40 does not produce a usable design/],
    ]) {
      const r = plan(input, ...extra);
      assert(r.code === 10 && want.test(r.text), `${input} ${extra.join(" ")}: ${tail(r)}`);
    }
  });
  check("forcefield-opls-2", "b085, ccc5: fragment options on a chain select the fragmented basis and stay in the plan for the job", () => {
    const mono = join(tmp, "chain", "pm6.mol2");   // a fresh folder: no force field stored beside the monomer
    mkdirSync(join(tmp, "chain"));
    copyFileSync(join(IN, "pm6.mol2"), mono);
    const r = plan(mono, "--head", "106", "--tail", "1", "--n-monomers", "2",
                   "--force-fragment", "--max-fragment-atoms", "120", "--bridge-radius", "3");
    if (r.code === 10) {
      assert(/--bridge-radius 3 does not produce a usable design/.test(r.text), tail(r));
      return;
    }
    const p = r.plan || {};
    assert(r.code === 0 && p.route === "deferred", tail(r));
    assert(p.force_fragment === true && p.max_fragment_atoms === 120 && p.bridge_radius === 3 && p.bridge_radius_pinned === true,
           `the deferred plan does not keep the options: ${JSON.stringify([p.force_fragment, p.max_fragment_atoms, p.bridge_radius, p.bridge_radius_pinned])}`);
  });
  check("forcefield-opls-3", "ccc5: opls_plan.py redesign applies the plan's fragment options and reports a deferred design as one", () => {
    let r = redesign(deferredPlan({ bridge_radius_pinned: false }));
    assert(r.code === 0 && r.plan.route === "fragmented" && r.plan.fragments.length > 1, tail(r));
    assert(/relaxed chain/.test(r.plan.route_reason), `route reason: ${r.plan.route_reason}`);
    r = redesign(deferredPlan({ bridge_radius_pinned: true, bridge_radius: 3 }));
    assert(r.code === 3 && /--bridge-radius 3 does not produce a usable design/.test(r.text), tail(r));
  });
  check("forcefield-opls-4", "c069: opls_plan.py redesign accepts --force-fragment, as the job's whole -> fragment fallback calls it", () => {
    const w = plan("pm6.mol2");
    assert(w.code === 0 && w.plan.route === "whole", tail(w));
    const r = redesign(join(w.dir, ".job", "plan.json"), "--force-fragment");
    assert(r.code === 3 && /nothing to cut/.test(r.text), tail(r));
  });
  check("forcefield-opls-5", "d649, 4162: REPORT.md of a finished run finds its files, verification and logs, and states the charges right", () => {
    const dir = join(tmp, "tidied");
    for (const d of [".job", "details/logs"]) mkdirSync(join(dir, d), { recursive: true });
    for (const f of ["final.lmp", "details/final.mol2", "details/final.FF.txt"]) writeFileSync(join(dir, f), "x\n");
    writeFileSync(join(dir, "details/logs/verify.log"), "VERDICT: PASS\n");
    writeFileSync(join(dir, "details/logs/neutralize.log"), "SPREAD total -0.02 e -> 0 e\n");
    writeFileSync(join(dir, ".job/STATE"), "DONE\n");
    writeFileSync(join(dir, ".job/plan.json"), JSON.stringify({ molname: "m", mode: "molecule", route: "fragmented",
      route_reason: "r", charge_model: "CM1A-LBCC", improper_style: "harmonic", opt: 0, tidied: true,
      input: { path: "m.mol2", atoms: 3, heavy: 1, formula: "H2O", sha256: "0".repeat(64) },
      fragments: [{ name: "fragK1", atoms: 3, n_cuts: 1, resname: "M00" }] }));
    const r = run("python3", [join(SCRIPTS, "finish.py"), "report", dir], env);
    const md = existsSync(join(dir, "details/REPORT.md")) ? readFileSync(join(dir, "details/REPORT.md"), "utf8") : "";
    for (const f of ["final.lmp", "details/final.mol2", "details/final.FF.txt"])
      assert(md.includes(`| \`${join(dir, f)}\` | 2 B | ok |`), `${f} is not listed as ok:\n${md.slice(md.indexOf("## Files"), md.indexOf("## Files") + 500)}${r.err}`);
    assert(md.includes(`read_data ${join(dir, "final.lmp")}`), "read_data does not point at final.lmp");
    assert(/## Verification\n\n```\nVERDICT: PASS/.test(md), "no verification table");
    assert(md.includes(join(dir, "details/logs/verify.log")), "the logs are not listed");
    assert(/leftover spread evenly/.test(md) && /dft-charges-v2/.test(md) && !/need not be an exact integer/.test(md),
           "the charge sentence is wrong");
  });
  check("forcefield-opls-ring-1", "ring cuts: a molecule that only ring cuts can split stops and names every ring bond; preflight with ring cuts allowed reports them", () => {
    const tri = join(PKG, "test", "skills", "fixtures", "tri_cyclo_C40.mol2");   // three C40 rings joined by -CH2CH2-, 368 atoms
    const r = plan(tri);
    assert(r.code === 10 && /No design of this molecule avoids cutting a ring/.test(r.text)
           && /fragment fragJ1: bond 49-50/.test(r.text) && /--allow-ring-cuts/.test(r.text), tail(r));
    assert(!existsSync(join(r.dir, "work", "carved.json")), "the question was asked but fragments were carved");
    const design = join(tmp, "ring_ok.json");
    writeFileSync(design, JSON.stringify({ input_mol2: join(PKG, "test", "skills", "fixtures", "ps.mol2"), R: 2,
      size_target: [5, 20], size_hardcap: 200, fragments: [{ name: "fragA", cuts: [{ a: 5, b: 6, keep: "A" }] }] }));
    const q = run("python3", [join(SCRIPTS, "ff_design.py"), "04_preflight_cuts.py", design], { OPLS_RING_CUTS: "allow" });
    assert(/RING_CUT: \[fragA\] 5-6/.test(q.out) && !/lies inside a ring/.test(q.out), q.out.slice(-400));
  });
  check("forcefield-opls-ring-2", "ring cuts: --allow-ring-cuts plans the design, records each cut ring bond, and covers every atom, bond and angle", () => {
    const tri = join(PKG, "test", "skills", "fixtures", "tri_cyclo_C40.mol2");
    const r = plan(tri, "--allow-ring-cuts");
    assert(r.code === 0 && r.plan && r.plan.route === "fragmented" && r.plan.allow_ring_cuts === true, tail(r));
    assert(r.plan.ring_cuts.length === 8, `ring cuts recorded: ${JSON.stringify(r.plan.ring_cuts)}`);
    for (const [k, v] of Object.entries(r.plan.coverage)) assert(v[0] === v[1], `${k} coverage ${v.join("/")}`);
  });
  check("forcefield-opls-verify-1", "verify reads final.lmp with molio.lammps_full: a good file passes; an Atoms line without its coordinates fails and is named", () => {
    const ex = join(PKG, "skills", "forcefield-opls", "examples", "outputs", "whole_vs_fragmented", "whole", "final.lmp");
    const good = readFileSync(ex, "utf8");
    const stage = (name, text) => {
      const dir = join(tmp, name);
      for (const d of [".job", "work"]) mkdirSync(join(dir, d), { recursive: true });
      writeFileSync(join(dir, "work", "final.lmp"), text);
      writeFileSync(join(dir, ".job", "net_charge"), "0\n");
      writeFileSync(join(dir, ".job", "plan.json"), JSON.stringify({ route: "fragmented", improper_style: "harmonic",
        structure: { atoms: 158 } }));
      return run("python3", [join(SCRIPTS, "finish.py"), "verify", dir], env);
    };
    const r1 = stage("v_good", good);
    assert(r1.code === 0 && /VERDICT: PASS/.test(r1.out), `good file: exit ${r1.code}\n${r1.out}${r1.err}`);
    const cut = good.replace(/^ 1 1 19 0\.184315 10\.489200 -1\.363820 2\.851070 .*$/m, " 1 1 19 0.184315 10.489200");
    assert(cut !== good, "the example's first Atoms line changed; update this check");
    const r2 = stage("v_cut", cut);
    assert(r2.code !== 0 && /final\.lmp reads as atom_style full\s+FAIL\s+Atoms line with 5 values/.test(r2.out),
           `cut file: exit ${r2.code}\n${r2.out}${r2.err}`);
  });
  check("forcefield-opls-6", "dbd2: a --max-fragment-atoms that no design meets names the flag and offers dropping or raising it, in plan and in the job's redesign of a chain", () => {
    const want = /--max-fragment-atoms 40 does not produce a usable design:[\s\S]*Drop the flag to let the plan choose, or give a larger value/;
    const r = plan("pm6.mol2", "--force-fragment", "--max-fragment-atoms", "40");
    assert(r.code === 10 && want.test(r.text) && !/Do not raise the cap|supply the monomer/.test(r.text), tail(r));
    const c = redesign(deferredPlan({ mode: "polymer", max_fragment_atoms: 40, bridge_radius_pinned: false }));
    assert(c.code === 3 && want.test(c.text) && !/Do not raise the cap|supply the monomer/.test(c.text), tail(c));
  });
  check("forcefield-opls-7", "a260: REPORT.md names the charge model of the run", () => {
    const md = reportMd("a260", { charge_model: "CM1A" });
    assert(/The charges are CM1A\. DFT/.test(md), part(md, "### Using it", "## Logs"));
  });
  check("forcefield-opls-8", "4ac9: REPORT.md names the styles final.lmp is written for, with the run's improper style", () => {
    const styles = "Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, angle_style harmonic, dihedral_style nharmonic and ";
    for (const [imp, end] of [["cvff", "improper_style cvff. "], ["harmonic", "improper_style harmonic. "], ["none", "no impropers. "]]) {
      const md = reportMd(`4ac9_${imp}`, { improper_style: imp });
      assert(md.includes(styles + end) && !/lammps_defaults/.test(md), `${imp}: ${part(md, "### Using it", "## Logs")}`);
    }
  });
  check("forcefield-opls-9", "0bae: REPORT.md of a molecule without impropers says so in its improper style row", () => {
    const md = reportMd("0bae", { improper_style: "none" });
    assert(md.includes("| improper style | none — no atom in this molecule has exactly three neighbours, so there is no improper to define |")
           && !/none — OPLS override/.test(md), part(md, "| charge model", "| BOSS"));
  });
  check("forcefield-opls-10", "94fc: the charge-leftover NEED of a chain built from a stored basis names the basis as its source", () => {
    const ex = join(PKG, "skills", "forcefield-opls", "examples", "outputs", "whole_vs_fragmented", "whole", "final.lmp");
    const good = readFileSync(ex, "utf8");
    const plus = good.replace(/^ 1 1 19 0\.184315 /m, " 1 1 19 0.284315 ");   // atom 1 +0.1 e: a leftover of +0.1 e
    assert(plus !== good, "the example's first Atoms line changed; update this check");
    const dir = join(tmp, "v94fc");
    for (const d of [".job", "work"]) mkdirSync(join(dir, d), { recursive: true });
    writeFileSync(join(dir, "work", "final.lmp"), plus);
    writeFileSync(join(dir, ".job", "net_charge"), "0\n");
    writeFileSync(join(dir, ".job", "plan.json"), JSON.stringify({ route: "whole", from_bundle: true, improper_style: "harmonic",
      structure: { atoms: 158 } }));
    const r = run("python3", [join(SCRIPTS, "finish.py"), "verify", dir], env);
    assert(r.code === 10 && /a leftover of \+0\.1000 e from the stored basis of this polymer\./.test(r.out), `exit ${r.code}\n${r.out.slice(-600)}${r.err}`);
  });
  check("forcefield-opls-11", "2846: the stand-in search of a 782-atom chain read as one molecule ends in seconds", () => {
    const prefix = join(tmp, "pm6_5mer");   // the chain as opls_plan.py builds it
    let r = run("python3", [join(PKG, "skills", "polymer-builder", "scripts", "build_polymer.py"), join(IN, "pm6.mol2"),
      "--head", "106", "--tail", "1", "--n-monomers", "5", "--regio", "ht", "--tacticity", "iso",
      "--junction-dihedral", "180", "--seed", "42", "--output-prefix", prefix], env);
    assert(r.code === 0, `polymer-builder exit ${r.code}: ${(r.out + r.err).slice(-300)}`);
    const t0 = Date.now();
    r = run("python3", [join(SCRIPTS, "polymer.py"), "design", `${prefix}.mol2`, join(tmp, "standin_5mer.json")], env);
    const s = (Date.now() - t0) / 1000;
    assert(r.code === 0 && /^STANDINS=/m.test(r.out) && s < 60, `exit ${r.code} after ${s.toFixed(0)} s: ${(r.out + r.err).slice(-300)}`);
  });
  check("forcefield-opls-12", "25b8: IEICO-4F, which no single bridge radius covers, plans a multi-bridge design, and its plan says so", () => {
    const r = plan("IEICO-4F.mol2");
    const p = r.plan || {};
    const win = p.bridge_window || [];
    assert(r.code === 0 && p.route === "fragmented" && p.bridge_radius === "multi", tail(r));
    assert(win.length === 7 && win.slice(0, 6).every((w) => !w.ok) && win[6].radius === 0 && win[6].ok
           && win[6].verdict === "multi-bridge", JSON.stringify(win));
    const t = run("python3", [join(SCRIPTS, "opls_plan.py"), "render", join(r.dir, ".job", "plan.json")], env);
    assert(/bridge radius  n\/a — multi-bridge cover/.test(t.out), t.out.slice(-600));
  });
  check("forcefield-opls-13", "f2ac: prep of a SMILES file stops with the reason, no 3D coordinates and no hydrogens, before converting it", () => {
    const dir = join(tmp, "f2ac");
    mkdirSync(join(dir, "out", ".job"), { recursive: true });
    const smi = join(dir, "toluene.smi");
    writeFileSync(smi, "Cc1ccccc1 toluene\n");
    const r = run("bash", [join(SCRIPTS, "opls_prep.sh"), smi, join(dir, "out")], env);
    const sd = join(dir, "out", ".job", "STATE.detail");
    const detail = existsSync(sd) ? readFileSync(sd, "utf8") : "";
    assert(r.code === 1 && /a 'smi' file has no 3D coordinates and no hydrogens/.test(detail)
           && !existsSync(join(dir, "out", "prepared", "input.converted.mol2")), `exit ${r.code}: ${detail}${r.out.slice(-300)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
