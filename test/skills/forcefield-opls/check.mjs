// forcefield-opls: one check per fixed problem of its scripts (the problem id is in each description).
import { writeFileSync, readFileSync, existsSync, mkdirSync, rmSync, copyFileSync, readdirSync, symlinkSync, cpSync, realpathSync } from "node:fs";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, readMol2, dist, skillDir, skillNames } from "../lib.mjs";
import "./engine.mjs";
import "./ligpargen.mjs";

const SCRIPTS = join(skillDir("forcefield-opls"), "scripts");
const IN = join(skillDir("forcefield-opls"), "examples", "inputs");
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
  const r = run("python3", [join(SCRIPTS, "opls_plan.py"), src, dir, "--improper-style", "cvff", ...extra], env);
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
    route_reason: "r", charge_model: "CM1A-LBCC", improper_style: "cvff", opt: 0, tidied: true,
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
      route_reason: "r", charge_model: "CM1A-LBCC", improper_style: "cvff", opt: 0, tidied: true,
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
    const ex = join(skillDir("forcefield-opls"), "examples", "outputs", "whole_vs_fragmented", "whole", "final.lmp");
    const good = readFileSync(ex, "utf8");
    const stage = (name, text) => {
      const dir = join(tmp, name);
      for (const d of [".job", "work"]) mkdirSync(join(dir, d), { recursive: true });
      writeFileSync(join(dir, "work", "final.lmp"), text);
      writeFileSync(join(dir, ".job", "net_charge"), "0\n");
      writeFileSync(join(dir, ".job", "plan.json"), JSON.stringify({ route: "fragmented", improper_style: "cvff",
        structure: { atoms: 158 } }));
      return run("python3", [join(SCRIPTS, "finish.py"), "verify", dir], env);
    };
    const r1 = stage("v_good", good);
    assert(r1.code === 0 && /VERDICT: PASS/.test(r1.out), `good file: exit ${r1.code}\n${r1.out}${r1.err}`);
    const cut = good.replace(/^(\s*1 1 19 0\.184315 10\.4892\d*) -1\.36382\d* 2\.85107\d* .*$/m, (_, five) => five);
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
    const opt = (o, st) => `improper_style ${st} (the option ${o}; \`settings.lammps\` beside final.lmp gives lammps-run that improper_style). `;
    for (const [imp, end] of [["cvff", opt("cvff", "cvff")], ["harmonic", opt("harmonic", "harmonic")],
                              ["none", "no impropers. "]]) {
      const md = reportMd(`4ac9_${imp}`, { improper_style: imp });
      assert(md.includes(styles + end) && !/lammps_defaults/.test(md), `${imp}: ${part(md, "### Using it", "## Logs")}`);
    }
  });
  check("forcefield-opls-9", "0bae: REPORT.md of a molecule without impropers says so in its improper style row", () => {
    const md = reportMd("0bae", { improper_style: "none" });
    assert(/^\| improper style \| none — no (C or N )?atom in this molecule has exactly three neighbours, so there is no improper to define \|$/m.test(md)
           && !/none — OPLS override/.test(md), part(md, "| charge model", "| BOSS"));
  });
  check("forcefield-opls-10", "94fc: the charge-leftover NEED of a chain built from a stored basis names the basis as its source", () => {
    const ex = join(skillDir("forcefield-opls"), "examples", "outputs", "whole_vs_fragmented", "whole", "final.lmp");
    const good = readFileSync(ex, "utf8");
    const plus = good.replace(/^(\s*1 1 19 )0\.184315 /m, (_, head) => `${head}0.284315 `);   // atom 1 +0.1 e: a leftover of +0.1 e
    assert(plus !== good, "the example's first Atoms line changed; update this check");
    const dir = join(tmp, "v94fc");
    for (const d of [".job", "work"]) mkdirSync(join(dir, d), { recursive: true });
    writeFileSync(join(dir, "work", "final.lmp"), plus);
    writeFileSync(join(dir, ".job", "net_charge"), "0\n");
    writeFileSync(join(dir, ".job", "plan.json"), JSON.stringify({ route: "whole", from_bundle: true, improper_style: "cvff",
      structure: { atoms: 158 } }));
    const r = run("python3", [join(SCRIPTS, "finish.py"), "verify", dir], env);
    assert(r.code === 10 && /a leftover of \+0\.1000 e from the stored basis of this polymer\./.test(r.out), `exit ${r.code}\n${r.out.slice(-600)}${r.err}`);
  });
  check("forcefield-opls-11", "2846: the stand-in search of a 782-atom chain read as one molecule ends in seconds", () => {
    const prefix = join(tmp, "pm6_5mer");   // the chain as opls_plan.py builds it
    let r = run("python3", [join(skillDir("polymer-builder"), "scripts", "build_polymer.py"), join(IN, "pm6.mol2"),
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
  // a322: VMD/TopoTools's data file of H-C-C-H (type names in comment blocks) and FF.txt files for it
  const vmdData = [
    "LAMMPS data file. CGCMM style. atom_style full generated by VMD/TopoTools v1.8", " 4 atoms", " 3 bonds",
    " 2 angles", " 1 dihedrals", " 0 impropers", " 2 atom types", " 2 bond types", " 1 angle types",
    " 1 dihedral types", " 0 improper types", " -10.0 10.0  xlo xhi", " -10.0 10.0  ylo yhi", " -10.0 10.0  zlo zhi", "",
    "# Pair Coeffs", "#", "# 1  HX", "# 2  CX", "", "# Bond Coeffs", "#", "# 1  CX-HX", "# 2  CX-CX", "",
    "# Angle Coeffs", "#", "# 1  CX-CX-HX", "", "# Dihedral Coeffs", "#", "# 1  HX-CX-CX-HX", "",
    " Masses", "", " 1 1.008000 # HX", " 2 12.011000 # CX", "", " Atoms # full", "",
    "1 1 1 0.000000 -1.800000 0.000000 0.000000 # HX", "2 1 2 0.000000 -0.700000 0.000000 0.000000 # CX",
    "3 1 2 0.000000 0.700000 0.000000 0.000000 # CX", "4 1 1 0.000000 1.800000 0.000000 0.000000 # HX", "",
    " Bonds", "", "1 1 1 2", "2 2 2 3", "3 1 3 4", "", " Angles", "", "1 1 1 2 3", "2 1 2 3 4", "",
    " Dihedrals", "", "1 1 1 2 3 4", ""].join("\n");
  const ffTxt = (withCH) => ["# Pair Coeffs", "", "### merged", "0.03 2.5 # HX", "0.066 3.5 # CX", "", "# Bond Coeffs", "",
    "### merged", ...(withCH ? ["340.0 1.09 # CX-HX"] : []), "268.0 1.529 # CX-CX", "", "# Angle Coeffs", "", "### merged",
    "37.5 110.7 # CX-CX-HX", "", "# Dihedral Coeffs", "", "### merged", "4 0.3 0.0 0.0 0.0 # HX-CX-CX-HX", ""].join("\n");
  const applyStep = (dir, ff) => {   // the apply step of finalize.py (whole route and chain), as finalize.py runs it
    writeFileSync(join(dir, "skel.data"), vmdData);
    writeFileSync(join(dir, "FF.txt"), ff);
    const py = "import sys; sys.path.insert(0, sys.argv[1]); import ff_steps; "
      + "sys.argv = ['11_apply_ff.py'] + sys.argv[2:]; ff_steps.STEPS['11_apply_ff.py']()";
    return run("python3", ["-c", py, SCRIPTS, join(dir, "skel.data"), join(dir, "FF.txt"), join(dir, "out.lmp")], env);
  };
  check("forcefield-opls-14", "a322: a term FF.txt has no coefficients for stops the build, named by its atoms; nothing is written as zero (apply step, stitch writer)", () => {
    const dir = join(tmp, "a322_apply");
    mkdirSync(dir);
    let r = applyStep(dir, ffTxt(false));
    const lmp = join(dir, "out.lmp");
    assert(r.code === 3 && /MISSING bond CX-HX: 2 instances, the first atoms 1-2/.test(r.out) && !existsSync(lmp),
           `FF.txt without CX-HX: exit ${r.code}, out.lmp ${existsSync(lmp) ? "written:\n" + readFileSync(lmp, "utf8").slice(0, 600) : "not written"}\n${r.out.slice(-400)}${r.err.slice(-300)}`);
    r = applyStep(dir, ffTxt(true));
    assert(r.code === 0 && existsSync(lmp) && /^\s*1 340\.0 1\.09\s+# CX-HX$/m.test(readFileSync(lmp, "utf8")),
           `complete FF.txt: exit ${r.code}\n${r.out.slice(-300)}${r.err.slice(-300)}`);
    // the stitch writer (fragmented and assembled routes): an atom without pair coefficients, a bond without any
    const py = "import sys, importlib.util; s = importlib.util.spec_from_file_location('st', sys.argv[1]); "
      + "st = importlib.util.module_from_spec(s); s.loader.exec_module(st); "
      + "a = {i: {'mol': 1, 'type': 1, 'q': 0.0, 'x': float(i), 'y': 0.0, 'z': 0.0} for i in (1, 2)}; "
      + "ref = {'atoms': a, 'bonds': [(1, 1, 2)], 'angles': [], 'dihedrals': [], 'impropers': [], 'box': None}; "
      + "pair = () if sys.argv[3] == 'pair' else ('0.03', '2.5'); bonds = {} if sys.argv[3] == 'bond' else {(1, 2): ('340.0', '1.09')}; "
      + "asm = {'atom_instances': {1: (1.008, ('0.03', '2.5')), 2: (1.008, pair)}, 'bond_instances': bonds, "
      + "'angle_instances': {}, 'dihedral_instances': {}, 'improper_instances': {}, 'charges': {}}; "
      + "st.compress_and_write(ref, asm, sys.argv[2])";
    for (const [what, want] of [["pair", /pair of atom 2/], ["bond", /bond 1-2/]]) {
      const out = join(dir, `stitch_${what}.lmp`);
      const s = run("python3", ["-c", py, join(SCRIPTS, "12_stitch_v2.py"), out, what], env);
      assert(s.code !== 0 && /ERROR: 1 terms have no coefficients/.test(s.err) && want.test(s.err) && !existsSync(out),
             `stitch writer, no ${what} coefficients: exit ${s.code}, ${existsSync(out) ? "written" : "not written"}\n${s.err.slice(-300)}`);
    }
  });
  check("forcefield-opls-15", "a322: a chain from a stored basis takes each atom's name and charge from the same unit role and place of the basis (the terminal H the builder keeps inside the end units)", () => {
    // butane, its two polymerization H written last (HEAD 13, TAIL 14), as some monomers have them
    const xyz = ["C1 0.0000 -0.4446 0.0000 C.3", "C2 1.2574 0.4446 0.0000 C.3", "C3 2.5148 -0.4446 0.0000 C.3",
      "C4 3.7722 0.4446 0.0000 C.3", "H1 0.0000 -1.0739 -0.8900 H", "H2 0.0000 -1.0739 0.8900 H", "H3 1.2574 1.0739 0.8900 H",
      "H4 1.2574 1.0739 -0.8900 H", "H5 2.5148 -1.0739 -0.8900 H", "H6 2.5148 -1.0739 0.8900 H", "H7 3.7722 1.0739 -0.8900 H",
      "H8 3.7722 1.0739 0.8900 H", "HH -0.8900 0.1848 0.0000 H", "HT 4.6622 -0.1848 0.0000 H"];
    const bonds = [[1, 2], [2, 3], [3, 4], [1, 5], [1, 6], [2, 7], [2, 8], [3, 9], [3, 10], [4, 11], [4, 12], [1, 13], [4, 14]];
    const dir = join(tmp, "a322_names");
    mkdirSync(dir);
    const mono = join(dir, "butane.mol2");
    writeFileSync(mono, ["@<TRIPOS>MOLECULE", "butane", " 14 13 1 0 0", "SMALL", "USER_CHARGES", "", "@<TRIPOS>ATOM",
      ...xyz.map((l, i) => { const [n, x, y, z, t] = l.split(" "); return `${i + 1} ${n} ${x} ${y} ${z} ${t} 1 RES1 0.0000`; }),
      "@<TRIPOS>BOND", ...bonds.map(([a, b], i) => `${i + 1} ${a} ${b} 1`), ""].join("\n"));
    for (const n of [3, 6]) {
      const b = run("python3", [join(skillDir("polymer-builder"), "scripts", "build_polymer.py"), mono, "--head", "13",
        "--tail", "14", "--n-monomers", String(n), "--regio", "ht", "--tacticity", "iso", "--junction-dihedral", "180",
        "--seed", "42", "--output-prefix", join(dir, `b${n}`)], env);
      assert(b.code === 0, `polymer-builder ${n}-mer: exit ${b.code}: ${(b.out + b.err).slice(-300)}`);
    }
    // every atom named by its unit role (first, interior, last: the builder's residue column) and its place in that
    // unit's block, its charge a number of its own; the basis named so gives the names and charges of the 6-mer
    const py = "import sys; sys.path.insert(0, sys.argv[1]); import polymer as P; from molio.mol2_rows import rows\n"
      + "def role(path):\n  res = [a['resid'] for a in rows(path)[0]]; seen = {}; out = []\n"
      + "  for r in res:\n    seen[r] = seen.get(r, -1) + 1; out.append(('F' if r == 1 else 'L' if r == max(res) else 'I') + str(seen[r]))\n"
      + "  return out\n"
      + "b, c = role(sys.argv[2]), role(sys.argv[3]); code = {x: i for i, x in enumerate(sorted(set(b)))}\n"
      + "P.apply_names(sys.argv[2], ['n%03d' % code[x] for x in b], sys.argv[4], [code[x] / 1000 for x in b])\n"
      + "r = P.roles_from_basis(sys.argv[4], 14, 3); back = {'n%03d' % v: k for k, v in code.items()}\n"
      + "names, qs = P.names_for(r, 6), P.charges_for(r, 6)\n"
      + "bad = [i + 1 for i in range(len(c)) if back[names[i]] != c[i] or abs(qs[i] - code[c[i]] / 1000) > 1e-9]\n"
      + "print('MISNAMED', len(bad), bad)";
    const r = run("python3", ["-c", py, SCRIPTS, join(dir, "b3.mol2"), join(dir, "b6.mol2"), join(dir, "b3_named.mol2")], env);
    assert(r.code === 0 && /^MISNAMED 0 \[\]$/m.test(r.out), `exit ${r.code}\n${r.out.slice(-400)}${r.err.slice(-400)}`);
  });
  check("forcefield-opls-16", "a0d7: plan of a mol2 whose atom types are not SYBYL types stops at once and says to start from a pdb, xyz or sdf; every SYBYL type passes", () => {
    const dir = join(tmp, "a0d7");
    mkdirSync(dir);
    const chcl3 = (types) => ["@<TRIPOS>MOLECULE", "chloroform", " 5 4 1 0 0", "SMALL", "USER_CHARGES", "", "@<TRIPOS>ATOM",
      `1 C1 0.0000 0.0000 0.0000 ${types[0]} 1 RES 0.0000`, `2 H1 0.0000 0.0000 1.0900 ${types[1]} 1 RES 0.0000`,
      `3 Cl1 1.6800 0.0000 -0.5900 ${types[2]} 1 RES 0.0000`, `4 Cl2 -0.8400 1.4500 -0.5900 ${types[2]} 1 RES 0.0000`,
      `5 Cl3 -0.8400 -1.4500 -0.5900 ${types[2]} 1 RES 0.0000`, "@<TRIPOS>BOND", "1 1 2 1", "2 1 3 1", "3 1 4 1", "4 1 5 1", ""].join("\n");
    const lpg = join(dir, "chloroform_lpg.mol2"), syb = join(dir, "chloroform_sybyl.mol2");
    writeFileSync(lpg, chcl3(["CHL2_C11", "CHL2_H11", "CHL2_Cl11"]));
    writeFileSync(syb, chcl3(["C.3", "H", "Cl"]));
    let r = plan(lpg);
    assert(r.code === 3 && /not SYBYL types \(CHL2_C11, CHL2_Cl11, CHL2_H11: 5 of 5 atoms/.test(r.text)
           && /Start\s+from a pdb, xyz or sdf of the molecule: opls\.sh prep/.test(r.text) && !r.plan, tail(r));
    r = plan(syb);
    assert(r.code === 0 && r.plan && r.plan.route === "whole" && r.plan.input.formula === "CHCl3", tail(r));
    const all = ["C.3", "C.2", "C.1", "C.ar", "C.cat", "N.3", "N.2", "N.1", "N.ar", "N.am", "N.pl3", "N.4", "O.3", "O.2", "O.co2",
      "O.spc", "O.t3p", "S.3", "S.2", "S.O", "S.O2", "S.o", "S.o2", "P.3", "F", "H", "H.spc", "H.t3p", "LP", "Du", "Du.C", "Any",
      "Hal", "Het", "Hev", "Li", "Na", "Mg", "Al", "Si", "K", "Ca", "Cr.th", "Cr.oh", "Mn", "Fe", "Co.oh", "Cu", "Cl", "Br", "I",
      "Zn", "Se", "Mo", "Sn", "B", "C", "N", "O", "S", "P"];
    const every = join(dir, "every_type.mol2");
    writeFileSync(every, ["@<TRIPOS>MOLECULE", "types", ` ${all.length} 0 1 0 0`, "SMALL", "USER_CHARGES", "", "@<TRIPOS>ATOM",
      ...all.map((t, i) => `${i + 1} X${i + 1} ${(3 * i).toFixed(4)} 0.0000 0.0000 ${t} 1 RES 0.0000`), "@<TRIPOS>BOND", ""].join("\n"));
    const g = run("python3", ["-c", "import sys; sys.path.insert(0, sys.argv[1]); import opls_plan; print('REFUSED', opls_plan.non_sybyl(sys.argv[2]))",
      SCRIPTS, every], env);
    assert(g.code === 0 && /^REFUSED \[\]$/m.test(g.out), `${all.length} SYBYL types: exit ${g.code}\n${g.out}${g.err.slice(-300)}`);
  });
  check("forcefield-opls-17", "2a26: a chain of at most 200 atoms whose basis would exceed 200 atoms is planned WHOLE, the chain itself; a longer chain keeps its stand-ins", () => {
    const one = plan("pm6.mol2", "--head", "106", "--tail", "1", "--n-monomers", "1");
    const p = one.plan || {};
    assert(one.code === 0 && p.route === "whole" && p.structure && p.structure.atoms === 158 && p.target
           && p.structure.path === p.target.path && !p.bundle && p.fragments.length === 1, tail(one));
    const two = plan("pm6.mol2", "--head", "106", "--tail", "1", "--n-monomers", "2");
    assert(two.code === 0 && two.plan && two.plan.route === "standin" && two.plan.structure.atoms === 314, tail(two));
  });
  check("forcefield-opls-18", "dce0: a stand-in whose LigParGen charges do not add up to its formal charge stops the job, naming the stand-in and both numbers", () => {
    const dir = join(tmp, "dce0");
    mkdirSync(dir);
    const lmp = (qs) => ["LAMMPS data file", ` ${qs.length} atoms`, " 1 atom types", " -5 5 xlo xhi", " -5 5 ylo yhi", " -5 5 zlo zhi", "",
      "Masses", "", "1 12.011", "", "Atoms", "", ...qs.map((q, i) => `${i + 1} 1 1 ${q} ${i}.0 0.0 0.0`), ""].join("\n");
    writeFileSync(join(dir, "s2.lmp"), lmp(["5.5000", "5.5000", "0.0000"]));
    writeFileSync(join(dir, "s1.lmp"), lmp(["-0.1235", "0.1235", "0.0000"]));
    const bad = run("python3", [join(SCRIPTS, "finish.py"), "charge", join(dir, "s2.lmp"), "0", "stand-in S2"], env);
    assert(bad.code === 1 && /^stand-in S2: LigParGen's charges add up to \+11\.0000 e, but its formal charge is 0 e$/m.test(bad.out),
           `exit ${bad.code}: ${bad.out}${bad.err.slice(-300)}`);
    const good = run("python3", [join(SCRIPTS, "finish.py"), "charge", join(dir, "s1.lmp"), "0", "stand-in S1"], env);
    assert(good.code === 0, `exit ${good.code}: ${good.out}${good.err.slice(-300)}`);
    const job = readFileSync(join(SCRIPTS, "opls_job.sh"), "utf8");
    const loop = job.slice(job.indexOf("for S in $(jq_get"), job.indexOf("[3/5] assembling"));
    assert(/standin_charge "\$S" "\$D" \|\| fail "\$\(cat "\$LOGS\/charge_\$S\.txt"\)/.test(loop)
           && loop.indexOf("standin_charge") < loop.indexOf("finalize.py"), "the stand-in loop does not stop on the charge total before finalize");
  });
  check("forcefield-opls-19", "f868: a chain with --force-fragment and no cap that no design fits names the flag and says to drop it, not to supply the monomer", () => {
    const tri = join(PKG, "test", "skills", "fixtures", "tri_cyclo_C40.mol2");
    const r = redesign(deferredPlan({ mode: "polymer", structure: { path: tri }, max_fragment_atoms: null, bridge_radius_pinned: false }));
    assert(r.code === 3 && /--force-fragment does not produce a usable design of this chain:/.test(r.text)
           && /Drop the flag to let the plan choose\./.test(r.text) && !/supply the monomer/.test(r.text), tail(r));
  });
  check("forcefield-opls-20", "5d60: the water models live in data/water/, described by references/water.md, which SKILL.md names; opls.sh water copies both models from there", () => {
    const FFO = skillDir("forcefield-opls");
    const data = join(FFO, "data", "water");
    assert(!existsSync(join(FFO, "water")), "forcefield-opls/water/ is still there");
    assert(existsSync(join(FFO, "references", "water.md")) && readFileSync(join(FFO, "SKILL.md"), "utf8").includes("`references/water.md`"),
           "references/water.md is missing or SKILL.md does not name it");
    for (const model of ["tip4p", "tip4p-2005"]) {
      const out = join(tmp, `water_${model}`);
      const r = run("bash", [join(SCRIPTS, "opls.sh"), "water", out, "--model", model], env);
      assert(r.code === 0 && /^STATE=DONE$/m.test(r.out), `${model}: exit ${r.code}\n${r.out}${r.err.slice(-300)}`);
      const f = `${model}.data`;
      assert(existsSync(join(data, f)) && existsSync(join(out, f)) && readFileSync(join(out, f), "utf8") === readFileSync(join(data, f), "utf8"),
             `${model}: ${f} is not the copy of data/water/${f}`);
      const got = existsSync(join(out, "settings.lammps")) ? readFileSync(join(out, "settings.lammps"), "utf8") : null;
      const from = readdirSync(data).filter(x => /^settings.*\.lammps$/.test(x) && readFileSync(join(data, x), "utf8") === got);
      assert(from.length === 1, `${model}: settings.lammps is not the copy of a settings file of data/water/`);
    }
  });
  // a linear alkane of n carbons in a zigzag, its two polymerization H written last (HEAD, TAIL = the last two ids)
  const alkane = (path, n) => {
    const at = [], bd = [];
    for (let i = 0; i < n; i++) at.push([`C${i + 1}`, 1.2574 * i, i % 2 ? 0.4446 : -0.4446, 0, "C.3"]);
    for (let i = 0; i < n; i++) {
      for (const z of [-0.89, 0.89]) { at.push([`H${at.length - n + 1}`, 1.2574 * i, i % 2 ? 1.0739 : -1.0739, z, "H"]); bd.push([i + 1, at.length]); }
    }
    at.push(["HH", -0.89, 0.1848, 0, "H"]); bd.push([1, at.length]);
    at.push(["HT", 1.2574 * (n - 1) + 0.89, (n - 1) % 2 ? -0.1848 : 0.1848, 0, "H"]); bd.push([n, at.length]);
    for (let i = 1; i < n; i++) bd.push([i, i + 1]);
    writeFileSync(path, ["@<TRIPOS>MOLECULE", `alkane${n}`, ` ${at.length} ${bd.length} 1 0 0`, "SMALL", "USER_CHARGES", "", "@<TRIPOS>ATOM",
      ...at.map(([nm, x, y, z, t], i) => `${i + 1} ${nm} ${x.toFixed(4)} ${y.toFixed(4)} ${z.toFixed(4)} ${t} 1 RES1 0.0000`),
      "@<TRIPOS>BOND", ...bd.map(([a, b], i) => `${i + 1} ${a} ${b} 1`), ""].join("\n"));
    return path;
  };
  // a stored basis beside <mono> whose key matches a plan of it with HEAD 13, TAIL 14, <regio>, cvff, CM1A-LBCC
  const storeBasis = (mono, regio) => {
    const py = "import sys, json; sys.path.insert(0, sys.argv[1]); import polymer as P\n"
      + "k = P.make_key(sys.argv[2], 13, 14, sys.argv[3], 'cvff', 'CM1A-LBCC')\n"
      + "d = P.store_dir(sys.argv[2]) / P.key_id(k); d.mkdir(parents=True, exist_ok=True)\n"
      + "(d / 'manifest.json').write_text(json.dumps({'key': k, 'basis_n': 13, 'built': 'x', 'geometry': {}}))";
    const r = run("python3", ["-c", py, SCRIPTS, mono, regio], env);
    assert(r.code === 0, `storing a ${regio} basis: exit ${r.code}\n${r.err.slice(-300)}`);
  };
  const bashBlock = (sh) => {   // bash with stdin closed, so that it reads no rc file
    const r = spawnSync("bash", ["-c", sh], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, ...env } });
    return { code: r.status, out: (r.stdout || "") + (r.stderr || "") };
  };
  const chargeLmp = (qs) => ["LAMMPS data file", ` ${qs.length} atoms`, " 1 atom types", " -5 5 xlo xhi", " -5 5 ylo yhi", " -5 5 zlo zhi", "",
    "Masses", "", "1 12.011", "", "Atoms", "", ...qs.map((q, i) => `${i + 1} 1 1 ${q} ${i}.0 0.0 0.0`), ""].join("\n");
  check("forcefield-opls-21", "418a: the fragmented route stops on a fragment whose LigParGen charges do not add up to the formal charge LigParGen read, naming the fragment, both numbers and the logs that hold them", () => {
    const job = readFileSync(join(SCRIPTS, "opls_job.sh"), "utf8");
    const at = job.indexOf("# The charges LigParGen gave each fragment");
    assert(at >= 0, "opls_job.sh checks no fragment's charge total");
    const block = job.slice(at, job.indexOf("\nfi\n", at) + 4);
    assert(at < job.indexOf("[3/5] finalize"), "the fragment charge check does not come before finalize");
    const dir = join(tmp, "418a");
    const setup = (qJ) => {
      for (const d of ["work/.ligpargen_work/fragK1", "work/.ligpargen_work/fragJ1", "logs"]) mkdirSync(join(dir, d), { recursive: true });
      writeFileSync(join(dir, "work", "fragK1.lammps.lmp"), chargeLmp(["-0.1235", "0.1235", "0.0000"]));
      writeFileSync(join(dir, "work", "fragJ1.lammps.lmp"), chargeLmp(qJ));
      for (const f of ["fragK1", "fragJ1"]) {
        writeFileSync(join(dir, "work", ".ligpargen_work", f, `${f}.log`), "2026-12-02 16:55:19 — INFO — AUTO DETECTED CHARGE: 0\n");
      }
    };
    const go = (route) => bashBlock(`set -uo pipefail\nWORK=${join(dir, "work")}; LOGS=${join(dir, "logs")}; SCRIPTS=${SCRIPTS}; ROUTE=${route}\n`
      + `jq_get() { echo "fragK1 fragJ1"; }\nfail() { printf 'FAILED: %s\\n' "$1"; exit 1; }\n${block}\necho PASSED\n`);
    setup(["0.6000", "0.4000", "0.0000"]);   // the bridge of a cut double bond: +1.0000 e
    let r = go("fragmented");
    assert(r.code === 1 && /^FAILED: fragment fragJ1: LigParGen's charges add up to \+1\.0000 e, but its formal charge is 0 e\. Both totals are in logs\/charge_fragJ1\.txt;$/m.test(r.out)
           && /^ {3}LigParGen's own log is work\/\.ligpargen_work\/fragJ1\/fragJ1\.log\.$/m.test(r.out) && !/fragment fragK1/.test(r.out)
           && /\+1\.0000 e, but its formal charge is 0 e/.test(readFileSync(join(dir, "logs", "charge_fragJ1.txt"), "utf8")),
           `a fragment at +1 e: exit ${r.code}\n${r.out.slice(-600)}`);
    r = go("whole");
    assert(r.code === 0 && /^PASSED$/m.test(r.out), `the whole route: exit ${r.code}\n${r.out.slice(-300)}`);
    setup(["0.6000", "-0.6000", "0.0000"]);
    r = go("fragmented");
    assert(r.code === 0 && /^PASSED$/m.test(r.out), `fragments that add up to 0 e: exit ${r.code}\n${r.out.slice(-300)}`);
  });
  check("forcefield-opls-22", "25cf: a chain of regio alt or random is parameterized itself and uses no stored basis, the reason in the plan; regio ht keeps its stored basis", () => {
    const dir = join(tmp, "25cf");
    mkdirSync(dir);
    const mono = alkane(join(dir, "butane.mol2"), 4);
    for (const regio of ["ht", "alt", "random"]) storeBasis(mono, regio);
    const ht = plan(mono, "--head", "13", "--tail", "14", "--n-monomers", "4", "--regio", "ht");
    assert(ht.code === 0 && ht.plan && ht.plan.route === "reuse", `regio ht: ${tail(ht)}`);
    for (const regio of ["alt", "random"]) {
      const r = plan(mono, "--head", "13", "--tail", "14", "--n-monomers", "4", "--regio", regio);
      const p = r.plan || {};
      assert(r.code === 0 && p.route && p.route !== "reuse" && !p.bundle && p.structure && p.target && p.structure.path === p.target.path
             && (p.alerts || []).some(a => a.startsWith(`regio ${regio}:`) && /head to tail/.test(a)),
             `regio ${regio}: ${tail(r)}\nalerts ${JSON.stringify(p.alerts)}`);
    }
  });
  check("forcefield-opls-23", "912d: a 1-unit chain is the monomer itself, parameterized whole, without a basis to build or a stored one", () => {
    const dir = join(tmp, "912d");
    mkdirSync(dir);
    const mono = alkane(join(dir, "butane.mol2"), 4);
    storeBasis(mono, "ht");
    const r = plan(mono, "--head", "13", "--tail", "14", "--n-monomers", "1");
    const p = r.plan || {};
    assert(r.code === 0 && p.route === "whole" && !p.bundle && p.structure && p.target && p.structure.atoms === 14
           && p.structure.path === p.target.path && (p.alerts || []).some(a => /^a 1-unit chain is the monomer itself/.test(a)),
           `${tail(r)}\nbundle ${JSON.stringify(p.bundle)}`);
  });
  check("forcefield-opls-24", "e78a: a built chain's ends are the HEAD and TAIL parents of its first and last unit; a 3-mer of a 101-atom alkane plans its stand-ins", () => {
    const dir = join(tmp, "e78a");
    mkdirSync(dir);
    const mono = alkane(join(dir, "c33.mol2"), 33);   // HEAD 100, TAIL 101
    const b = run("python3", [join(skillDir("polymer-builder"), "scripts", "build_polymer.py"), mono, "--head", "100", "--tail", "101",
      "--n-monomers", "3", "--regio", "ht", "--tacticity", "iso", "--junction-dihedral", "180", "--seed", "42", "--output-prefix", join(dir, "c33_3mer")], env);
    assert(b.code === 0, `polymer-builder: exit ${b.code}: ${(b.out + b.err).slice(-300)}`);
    const e = run("python3", ["-c", "import sys; sys.path.insert(0, sys.argv[1]); import opls_plan as P; print('ENDS', P.chain_ends(sys.argv[2], sys.argv[3], 100, 101))",
      SCRIPTS, join(dir, "c33_3mer.mol2"), mono], env);
    assert(e.code === 0 && /^ENDS \[1, 232\]$/m.test(e.out), `chain ends: exit ${e.code}\n${e.out}${e.err.slice(-300)}`);
    const r = plan(mono, "--head", "100", "--tail", "101", "--n-monomers", "3");
    assert(r.code === 0 && r.plan && r.plan.route === "standin" && !(r.plan.alerts || []).some(a => /stand-in design failed/.test(a)),
           `${tail(r)}\nalerts ${JSON.stringify((r.plan || {}).alerts)}`);
  });
  check("forcefield-opls-25", "7cdf: SKILL.md waits for a job a set time at most, then reads status, and says what to tell the user of a job still queued or running", () => {
    const md = readFileSync(join(skillDir("forcefield-opls"), "SKILL.md"), "utf8");
    const waits = md.split("\n").filter(l => /squeue -h -j <job_id>/.test(l));
    assert(waits.length === 2 && waits.every(l => /for _ in \$\(seq \d+\); do squeue -h -j <job_id> \| grep -q \. \|\| break; sleep 30; done; bash \$S status <outdir>/.test(l))
           && !/while squeue/.test(md), `the waits:\n${waits.join("\n")}`);
    assert(/^\| `status` after the wait of step 2 or 5: `STATE=PREPARING`, `STATE=SUBMITTED` or `STATE=RUNNING` \| the job is still queued or running: tell the user its job id/m.test(md),
           "no Results row for a job still queued or running after the wait");
  });
  check("forcefield-opls-26", "a63e: ff_design.py's comments say what the code does, not which runs it met (no 184-atom bridge, no 40-mer halves, no 40-mer of polystyrene)", () => {
    const src = readFileSync(join(SCRIPTS, "ff_design.py"), "utf8");
    const left = ["observed: a 184-atom", "a 40-mer splits into two", "On a 40-mer of polystyrene"].filter(x => src.includes(x));
    assert(left.length === 0, `still in ff_design.py: ${left.join("; ")}`);
  });
  check("forcefield-opls-27", "90b9: each water model comes with its own settings.lammps, whose active pair_style has the model's qdist (TIP4P 0.1500, TIP4P/2005 0.1546), from opls.sh water and from plan, as lammps-run reads it", () => {
    const qdist = (p) => { const m = existsSync(p) && readFileSync(p, "utf8").match(/^pair_style\s+lj\/cut\/tip4p\/long\s+\S+\s+\S+\s+\S+\s+\S+\s+(\S+)/m); return m ? m[1] : null; };
    const wat = join(tmp, "90b9_w.mol2");
    writeFileSync(wat, ["@<TRIPOS>MOLECULE", "water", " 3 2 1 0 0", "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
      "1 O 0.0000 0.0000 0.0000 O.3 1 WAT 0.0000", "2 H 0.9572 0.0000 0.0000 H 1 WAT 0.0000", "3 H -0.2400 0.9266 0.0000 H 1 WAT 0.0000",
      "@<TRIPOS>BOND", "1 1 2 1", "2 1 3 1", ""].join("\n"));
    for (const [model, want] of [["tip4p", "0.1500"], ["tip4p-2005", "0.1546"]]) {
      const a = join(tmp, `90b9_water_${model}`);
      const r = run("bash", [join(SCRIPTS, "opls.sh"), "water", a, "--model", model], env);
      assert(r.code === 0 && qdist(join(a, "settings.lammps")) === want, `opls.sh water --model ${model}: exit ${r.code}, qdist ${qdist(join(a, "settings.lammps"))}`);
      const b = join(tmp, `90b9_plan_${model}`);
      const p = run("python3", [join(SCRIPTS, "opls_plan.py"), wat, b, "--water-model", model], env);
      assert(p.code === 0 && existsSync(join(b, `${model}.data`)) && qdist(join(b, "settings.lammps")) === want,
             `plan --water-model ${model}: exit ${p.code}, qdist ${qdist(join(b, "settings.lammps"))}\n${p.err.slice(-300)}`);
      const s = run("python3", ["-c", "import sys; sys.path.insert(0, sys.argv[1]); import deck; print('PAIR', deck.load_settings(sys.argv[2])['styles']['pair_style'])",
        join(skillDir("lammps-run"), "scripts"), join(a, "settings.lammps")], env);
      assert(s.code === 0 && s.out.includes(`PAIR lj/cut/tip4p/long 1 2 1 1 ${want} 12.0 12.0`), `lammps-run reads: ${s.out}${s.err.slice(-300)}`);
    }
  });
  check("forcefield-opls-28", "fd9d: the stand-in charge stop names logs/charge_S<k>.txt, which holds both totals, and LigParGen's own log of the stand-in", () => {
    const job = readFileSync(join(SCRIPTS, "opls_job.sh"), "utf8");
    const at = job.indexOf('standin_charge "$S" "$D" ||');
    const stop = job.slice(at, job.indexOf("# LigParGen's own (cvff) impropers", at));
    const dir = join(tmp, "fd9d");
    mkdirSync(join(dir, "logs"), { recursive: true });
    const r = bashBlock(`LOGS=${join(dir, "logs")}; S=S2; D=${join(dir, "S2")}\n`
      + `standin_charge() { echo "stand-in $1: LigParGen's charges add up to +6.0000 e, but its formal charge is 0 e" > "$LOGS/charge_$1.txt"; return 1; }\n`
      + `fail() { printf 'FAILED: %s\\n' "$1"; exit 1; }\n${stop}\n`);
    assert(at >= 0 && r.code === 1 && /^FAILED: stand-in S2: LigParGen's charges add up to \+6\.0000 e, but its formal charge is 0 e\./m.test(r.out)
           && r.out.includes("logs/charge_S2.txt") && r.out.includes("work/S2/.ligpargen_work/whole/whole.log") && !r.out.includes("ligpargen_S2.log"),
           `the stop: exit ${r.code}\n${r.out}`);
  });
  check("forcefield-opls-29", "2519: the options the examples README gives whole_vs_fragmented_y6/fragmented plan y6 FRAGMENTED, into the example's fragments of 157, 32 and 169 atoms", () => {
    const md = readFileSync(join(skillDir("forcefield-opls"), "examples", "README.md"), "utf8");
    const row = md.split("\n").find(l => l.startsWith("| `whole_vs_fragmented_y6/fragmented` |"));
    assert(row, "no README row for whole_vs_fragmented_y6/fragmented");
    const opts = row.split("|")[3].replace(/`/g, "").trim().split(/\s+/).filter(Boolean);
    const r = plan("y6.mol2", ...opts);
    const sizes = (((r.plan || {}).fragments) || []).map(f => f.atoms).sort((x, y) => x - y).join(", ");
    assert(r.code === 0 && r.plan.route === "fragmented" && sizes === "32, 157, 169", `options ${opts.join(" ")}: fragments ${sizes}\n${tail(r)}`);
  });
  check("forcefield-opls-30", "dce0, 7f37: the chain examples are those whose README command finishes, n1, n2, n3 and n5, each with its files and a DONE report; n3 is back since its stand-ins are cut from the chain as built", () => {
    const EX = join(skillDir("forcefield-opls"), "examples");
    const md = readFileSync(join(EX, "README.md"), "utf8");
    const rows = md.split("\n").filter(l => l.startsWith("| `chain_scaling/")).map(l => l.split("`")[1]);
    assert(rows.join(" ") === "chain_scaling/n1 chain_scaling/n2 chain_scaling/n3 chain_scaling/n5", `README chain rows: ${rows.join(" ")}`);
    for (const n of ["n1", "n2", "n3", "n5"]) {
      for (const f of ["final.lmp", "details/final.mol2", "details/REPORT.md"]) {
        assert(existsSync(join(EX, "outputs", "chain_scaling", n, f)), `chain_scaling/${n}/${f} is missing`);
      }
      assert(/^\*\*STATE: DONE\*\*/m.test(readFileSync(join(EX, "outputs", "chain_scaling", n, "details", "REPORT.md"), "utf8")),
             `chain_scaling/${n}: its REPORT.md is not of a DONE run`);
    }
    assert(/^\| chain length 1, 2, 3, 5 \|/m.test(md), "the comparison row does not name the chain lengths 1, 2, 3, 5");
  });
  // the rows of the Impropers section of a LAMMPS data file, each as its four atom ids
  const improperRows = (path) => {
    const L = readFileSync(path, "utf8").split("\n");
    const at = L.findIndex(l => /^Impropers\b/.test(l.trim()));
    const out = [];
    for (const l of L.slice(at + 1)) {
      const f = l.trim().split(/\s+/);
      if (!l.trim()) { if (out.length) break; continue; }
      if (f.length < 6 || !f.slice(0, 6).every(x => /^\d+$/.test(x))) break;
      out.push(f.slice(2, 6).map(Number));
    }
    return at < 0 ? [] : out;
  };
  check("forcefield-opls-32", "7f37: the stand-ins of a chain are cut from the chain as built, before the job relaxes it for final.lmp; a stand-in holding a pair of atoms closer than a bond stops at its identity check, with its own message", () => {
    const dir = join(tmp, "7f37");
    mkdirSync(dir);
    const mono = alkane(join(dir, "c33.mol2"), 33);
    const r = plan(mono, "--head", "100", "--tail", "101", "--n-monomers", "3");
    assert(r.code === 0 && r.plan && r.plan.route === "standin", tail(r));
    // the job of a chain the plan relaxes, from a copy of the scripts without lammps-run beside them: the relaxation fails
    const pj = join(r.dir, ".job", "plan.json");
    const p = JSON.parse(readFileSync(pj, "utf8"));
    p.relax = { target: 1, worst: 0.5, pairs: [] };
    writeFileSync(pj, JSON.stringify(p, null, 2));
    // a package of its own: lib/, a copy of forcefield-opls's scripts, every other skill but lammps-run
    const copy = join(dir, "pkg"), lone = join(copy, "packs", "force-fields", "opls", "forcefield-opls");
    cpSync(join(PKG, "lib"), join(copy, "lib"), { recursive: true });
    cpSync(SCRIPTS, join(lone, "scripts"), { recursive: true });
    for (const s of skillNames().filter(s => s !== "lammps-run" && s !== "forcefield-opls")) {
      mkdirSync(join(copy, "packs", "f", "p"), { recursive: true });
      symlinkSync(skillDir(s), join(copy, "packs", "f", "p", s));
    }
    const built = p.target.path;
    const j = bashBlock(`MOLAGENT_SKILLS= bash ${join(lone, "scripts", "opls_job.sh")} ${r.dir}`);
    assert(j.code === 1 && j.out.includes(`[1/5] carving the stand-ins from ${built}`)
           && /FAILED: could not relax the requested chain before assembling/.test(j.out), `the job: exit ${j.code}\n${j.out.slice(-600)}`);
    const s1 = join(r.dir, "work", "S1.mol2");
    assert(existsSync(s1), "no stand-in was cut before the relaxation");
    const info = JSON.parse(readFileSync(join(r.dir, "work", "S1_info.json"), "utf8"));
    const B = Object.fromEntries(readMol2(built).atoms.map(x => [x.id, x]));
    const kept = readMol2(s1).atoms.filter(x => info.atom_map[String(x.id)] && !info.atom_map[String(x.id)][1]);
    const off = kept.filter(x => dist(x, B[info.atom_map[String(x.id)][0]]) > 1e-3);
    assert(kept.length > 0 && off.length === 0, `S1: ${kept.length} atoms of the chain, ${off.length} not at the chain's coordinates`);
    // the identity check's stop on a pair of atoms closer than a bond
    const job = readFileSync(join(SCRIPTS, "opls_job.sh"), "utf8");
    const at = job.indexOf("standin_contacts() {");
    assert(at >= 0, "opls_job.sh has no contact check of the stand-ins");
    const fn = job.slice(at, job.indexOf("\n    }\n", at) + 6);
    const loop = job.slice(job.indexOf("for S in $(jq_get"), job.indexOf("[3/5] assembling"));
    assert(/MSG=\$\(standin_contacts "\$S" "\$D\/whole\.mol2"\) \|\| fail "\$MSG"/.test(loop)
           && loop.indexOf("identity.py") < loop.indexOf("standin_contacts") && loop.indexOf("standin_contacts") < loop.indexOf("parameterize.sh"),
           "the stand-in loop does not run the contact check after identity.py and before LigParGen");
    const ethane = (h7) => ["@<TRIPOS>MOLECULE", "S2", ` ${h7 ? 9 : 8} ${h7 ? 8 : 7} 1 0 0`, "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
      "1 C1 0.0000 0.0000 0.0000 C.3 1 RES 0.0000", "2 C2 1.5300 0.0000 0.0000 C.3 1 RES 0.0000",
      "3 H3 -0.3600 1.0300 0.0000 H 1 RES 0.0000", "4 H4 -0.3600 -0.5100 0.8900 H 1 RES 0.0000",
      "5 H5 -0.3600 -0.5100 -0.8900 H 1 RES 0.0000", "6 H6 1.8900 -1.0300 0.0000 H 1 RES 0.0000",
      "7 H7 1.8900 0.5100 0.8900 H 1 RES 0.0000", "8 H8 1.8900 0.5100 -0.8900 H 1 RES 0.0000",
      ...(h7 ? ["9 H9 -0.3600 1.0300 0.4000 H 1 RES 0.0000"] : []),
      "@<TRIPOS>BOND", "1 1 2 1", "2 1 3 1", "3 1 4 1", "4 1 5 1", "5 2 6 1", "6 2 7 1", "7 2 8 1", ...(h7 ? ["8 2 9 1"] : []), ""].join("\n");
    mkdirSync(join(dir, "logs"));
    const stop = (name, text) => {
      writeFileSync(join(dir, `${name}.mol2`), text);
      return bashBlock(`LOGS=${join(dir, "logs")}; MOLAGENT_LIB_PKG=${PKG}\n${fn}\nstandin_contacts ${name} ${join(dir, `${name}.mol2`)}; echo "RC=$?"`);
    };
    const clean = stop("S1", ethane(false));
    assert(/^RC=0$/m.test(clean.out) && /^# contacts: 8 atoms, 0 fused/m.test(readFileSync(join(dir, "logs", "identity_S1.txt"), "utf8")),
           `a stand-in without close pairs: ${clean.out}`);
    const fused = stop("S2", ethane(true));
    assert(/^RC=1$/m.test(fused.out) && /^stand-in S2, cut from the chain as built, has 1 pair\(s\) of atoms closer than a bond \(the first 3\(H\)-9\(H\) at 0\.4 A\), which LigParGen reads as bonded - see logs\/identity_S2\.txt$/m.test(fused.out),
           `a stand-in with a pair closer than a bond: ${fused.out}`);
  });
  check("forcefield-opls-33", "e2da: no fragment or bridge ends at a double bond: the plan of IEICO-4F, whose old design cut its C92=C93, cuts single bonds only, and every fragment it carves has an even electron count", () => {
    const r = plan("IEICO-4F.mol2");
    assert(r.code === 0 && r.plan && r.plan.route === "fragmented", tail(r));
    const parent = readMol2(join(IN, "IEICO-4F.mol2"));
    const order = new Map(parent.bonds.map(b => [[b.a, b.b].sort((x, y) => x - y).join("-"), b.order]));
    const design = JSON.parse(readFileSync(join(r.dir, "work", "design.json"), "utf8"));
    const cuts = design.fragments.flatMap(f => f.cuts.map(c => [c.a, c.b].sort((x, y) => x - y).join("-")));
    const notSingle = [...new Set(cuts)].filter(k => order.get(k) !== "1");
    assert(cuts.length > 0 && notSingle.length === 0, `cuts at bonds of order other than 1: ${notSingle.map(k => `${k} (${order.get(k)})`).join(", ")}`);
    const VAL = { H: 1, C: 4, N: 5, O: 6, F: 7, S: 6, Cl: 7, Br: 7 };
    const odd = [];
    for (const f of design.fragments) {
      const m = readMol2(join(r.dir, "work", `${f.name}.mol2`));
      const e = m.atoms.reduce((s, x) => s + (VAL[x.type.split(".")[0]] ?? NaN), 0);
      if (!(m.atoms.length > 0 && e % 2 === 0)) odd.push(`${f.name} ${e}`);
    }
    assert(odd.length === 0, `fragments with an odd electron count: ${odd.join(", ")}`);
  });
  check("forcefield-opls-34", "5588: the plan's sanitize step leaves a carboxylate's two O.co2 as written, so a glycine zwitterion mol2 keeps its zwitterion; an ester's O.co2 still become O.2 and O.3", () => {
    const dir = join(tmp, "5588");
    mkdirSync(dir);
    const gly = join(dir, "glycine_zw.mol2");
    const glyText = ["@<TRIPOS>MOLECULE", "glycine_zw", " 10 9 1 0 0", "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
      "1 N -0.5200 -1.3900 0.0000 N.4 1 GLY 0.0000", "2 CA 0.0000 0.0000 0.0000 C.3 1 GLY 0.0000",
      "3 C 1.5200 0.0000 0.0000 C.2 1 GLY 0.0000", "4 O1 2.1300 1.0900 0.0000 O.co2 1 GLY 0.0000",
      "5 O2 2.1300 -1.0900 0.0000 O.co2 1 GLY 0.0000", "6 HA1 -0.3600 0.5200 0.8900 H 1 GLY 0.0000",
      "7 HA2 -0.3600 0.5200 -0.8900 H 1 GLY 0.0000", "8 H1 0.2700 -2.0520 0.0000 H 1 GLY 0.0000",
      "9 H2 -1.0960 -1.5420 0.8410 H 1 GLY 0.0000", "10 H3 -1.0960 -1.5420 -0.8410 H 1 GLY 0.0000",
      "@<TRIPOS>BOND", "1 1 2 1", "2 2 3 1", "3 3 4 ar", "4 3 5 ar", "5 2 6 1", "6 2 7 1", "7 1 8 1", "8 1 9 1", "9 1 10 1", ""].join("\n");
    writeFileSync(gly, glyText);
    const ester = join(dir, "methyl_acetate.mol2");   // as Materials Studio writes an ester: both oxygens O.co2
    writeFileSync(ester, ["@<TRIPOS>MOLECULE", "methyl_acetate", " 11 10 1 0 0", "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
      "1 C1 0.0000 0.0000 0.0000 C.3 1 MAC 0.0000", "2 C2 1.5000 0.0000 0.0000 C.2 1 MAC 0.0000",
      "3 O3 2.1000 1.0400 0.0000 O.co2 1 MAC 0.0000", "4 O4 2.1600 -1.1700 0.0000 O.co2 1 MAC 0.0000",
      "5 C5 3.5900 -1.1700 0.0000 C.3 1 MAC 0.0000", "6 H6 -0.3600 -1.0300 0.0000 H 1 MAC 0.0000",
      "7 H7 -0.3600 0.5100 0.8900 H 1 MAC 0.0000", "8 H8 -0.3600 0.5100 -0.8900 H 1 MAC 0.0000",
      "9 H9 3.9500 -2.2000 0.0000 H 1 MAC 0.0000", "10 H10 3.9500 -0.6600 0.8900 H 1 MAC 0.0000",
      "11 H11 3.9500 -0.6600 -0.8900 H 1 MAC 0.0000",
      "@<TRIPOS>BOND", "1 1 2 1", "2 2 3 2", "3 2 4 1", "4 4 5 1", "5 1 6 1", "6 1 7 1", "7 1 8 1", "8 5 9 1", "9 5 10 1", "10 5 11 1", ""].join("\n"));
    const types = (path) => readMol2(path).atoms.map(x => x.type).join(" ");
    for (const [inp, want] of [[gly, "N.4 C.3 C.2 O.co2 O.co2 H H H H H"], [ester, "C.3 C.2 O.2 O.3 C.3 H H H H H H"]]) {
      const out = inp.replace(/\.mol2$/, ".sanitized.mol2");
      const r = run("python3", [join(SCRIPTS, "ff_design.py"), "00_sanitize_sybyl.py", inp, out], env);
      assert(r.code === 0 && existsSync(out) && types(out) === want, `sanitize of ${inp}: exit ${r.code}, types ${existsSync(out) ? types(out) : "-"}\n${r.err.slice(-300)}`);
    }
    assert(readFileSync(gly.replace(/\.mol2$/, ".sanitized.mol2"), "utf8") === glyText, "the sanitized glycine is not the file as written");
    const pl = plan(gly);
    const san = join(pl.dir, "work", "glycine_zw.sanitized.mol2");
    assert(pl.code === 0 && existsSync(san) && types(san) === "N.4 C.3 C.2 O.co2 O.co2 H H H H H", `plan of the glycine mol2: ${tail(pl)}`);
  });
  // ethylene, one H of each carbon out of plane: final.lmp as VMD and the FF.txt lookup leave it (improper 1 with its
  // centre last, 2 with it first; cvff K by name), and LigParGen's own file of it (LigParGen's rule: C1 first, the
  // lines 2-1-3-4 and 1-2-5-6)
  const ethylene = (dir, { vmdImps = ["1 1 4 3 2 1", "2 1 2 1 5 6"], dih = "4 7.25 0.0 -7.25 0.0", lpgK = ["2.500", "2.500"],
                          icoef = "1 2.5 -1 2", type2 = "C.2" } = {}) => {
    mkdirSync(dir, { recursive: true });
    const xyz = [[0, 0, 0], [1.33, 0, 0], [-0.57, 0.93, 0.1], [-0.57, -0.93, 0], [1.9, 0.93, 0], [1.9, -0.93, -0.08]];
    const el = ["C", "C", "H", "H", "H", "H"];
    writeFileSync(join(dir, "eth.mol2"), ["@<TRIPOS>MOLECULE", "eth", " 6 5 1 0 0", "SMALL", "USER_CHARGES", "", "@<TRIPOS>ATOM",
      ...xyz.map((p, i) => `${i + 1} ${el[i]}${i + 1} ${p.map(v => v.toFixed(4)).join(" ")} ${i === 1 ? type2 : el[i] === "C" ? "C.2" : "H"} 1 ETH ${el[i] === "C" ? "-0.2300" : "0.1150"}`),
      "@<TRIPOS>BOND", "1 1 2 2", "2 1 3 1", "3 1 4 1", "4 2 5 1", "5 2 6 1", ""].join("\n"));
    const body = (types, imps, icoefs, dcoef, title, extra = []) => [title, "", " 6 atoms", " 5 bonds", " 6 angles", " 4 dihedrals",
      ` ${imps.length} impropers`, ` ${types.length} atom types`, " 2 bond types", " 2 angle types", " 1 dihedral types", ` ${icoefs.length} improper types`, "",
      " -5.0 5.0 xlo xhi", " -5.0 5.0 ylo yhi", " -5.0 5.0 zlo zhi", "", "Masses", "", ...types.map((t, i) => `${i + 1} ${t[0]}${t[1] ? "  # " + t[1] : ""}`), "",
      "Pair Coeffs", "", ...types.map((t, i) => `${i + 1} ${t[0] > 2 ? "0.076 3.55" : "0.03 2.42"}${t[1] ? "  # " + t[1] : ""}`), "",
      "Bond Coeffs", "", "1 549.0 1.34", "2 340.0 1.08", "", "Angle Coeffs", "", "1 35.0 121.0", "2 35.0 117.0", "",
      "Dihedral Coeffs", "", `1 ${dcoef}`, "", "Improper Coeffs", "", ...icoefs, "", "Atoms # full", "",
      ...xyz.map((p, i) => `${i + 1} 1 ${extra[i] || (el[i] === "C" ? 1 : 2)} ${el[i] === "C" ? "-0.23" : "0.115"} ${p.join(" ")}`), "",
      "Bonds", "", "1 1 1 2", "2 2 1 3", "3 2 1 4", "4 2 2 5", "5 2 2 6", "", "Angles", "", "1 1 2 1 3", "2 1 2 1 4", "3 2 3 1 4",
      "4 1 1 2 5", "5 1 1 2 6", "6 2 5 2 6", "", "Dihedrals", "", "1 1 3 1 2 5", "2 1 3 1 2 6", "3 1 4 1 2 5", "4 1 4 1 2 6", "",
      "Impropers", "", ...imps, ""].join("\n");
    writeFileSync(join(dir, "final.lmp"), body([["12.011", "ET_C1"], ["1.008", "ET_H1"]], vmdImps, [`${icoef}  # ET_C1-ET_C1-ET_H1-ET_H1`],
      dih, "LAMMPS data file. CGCMM style. atom_style full generated by VMD/TopoTools (check)"));
    writeFileSync(join(dir, "whole.lammps.lmp"), body([["12.011"], ["1.008"]], ["1 1 2 1 3 4", "2 2 1 2 5 6"],
      lpgK.map((k, i) => `${i + 1} ${k} -1 2`), "0.000 7.250 0.000 0.000", "LAMMPS data file generated with LigParGen (israel.cabezadevaca@yale.edu)"));
    return dir;
  };
  // finalize.py's improper step on <dir> (final.lmp, eth.mol2)
  const improperStep = (dir, option) => run("python3", ["-c", "import sys; sys.path.insert(0, sys.argv[1]); import finalize\n"
    + "from pathlib import Path\nw = Path(sys.argv[2])\nfinalize.impropers_and_names(w, w / 'eth.mol2', sys.argv[3])",
    SCRIPTS, dir, option], env);
  const sectionLines = (path, name) => {
    const L = readFileSync(path, "utf8").split("\n");
    const at = L.findIndex(l => l.split("#")[0].trim() === name);
    const out = [];
    for (const l of L.slice(at + 2)) { if (!l.trim()) break; out.push(l.trim()); }
    return { header: at < 0 ? null : L[at], lines: out };
  };
  const impRows = (path) => sectionLines(path, "Impropers").lines.map(l => l.split(/\s+/).slice(2, 6).join(" "));
  check("forcefield-opls-31", "68f8, aef5: the impropers follow LigParGen's rule, not VMD's order or the input format: two VMD orders of one molecule give the same rows, the mol2 and pdb examples list the same 36 impropers in the same order, and SKILL.md names no pdb or xyz order as a limit", () => {
    const got = [];
    for (const [k, vmdImps] of [["a", ["1 1 4 3 2 1", "2 1 2 1 5 6"]], ["b", ["1 1 3 1 4 2", "2 1 5 2 1 6"]]]) {
      const dir = ethylene(join(tmp, `68f8_${k}`), { vmdImps });
      const r = improperStep(dir, "cvff");
      assert(r.code === 0, `the improper step on VMD order ${k}: exit ${r.code}\n${(r.out + r.err).slice(-300)}`);
      got.push(impRows(join(dir, "final.lmp")).join("; "));
    }
    assert(got[0] === "2 1 3 4; 1 2 5 6" && got[1] === got[0], `impropers written: ${got.join(" | ")}`);
    const md = readFileSync(join(skillDir("forcefield-opls"), "SKILL.md"), "utf8");
    assert(!/^\| the same improper order from a pdb or xyz/m.test(md), "SKILL.md names the improper order of a pdb or xyz as a limit");
    const EXO = join(skillDir("forcefield-opls"), "examples", "outputs", "input_formats");
    const [a, b] = ["from_mol2", "from_pdb"].map(n => improperRows(join(EXO, n, "final.lmp")));
    const order = a.filter((x, i) => JSON.stringify(x) !== JSON.stringify(b[i])).length;
    assert(a.length === 36 && b.length === 36 && order === 0, `input_formats: ${a.length} and ${b.length} impropers, ${order} in another order`);
  });
  // LigParGen 2.1's own Impropers of examples/inputs/pm6.mol2 (its LAMMPS file, in its order)
  const PM6_LPG = "22-18-23-14 18-23-29-28 22-27-29-34 23-29-27-35 27-34-42-43 34-43-54-55 42-53-54-68 43-54-53-69 53-68-79-80 54-69-81-82 68-79-81-89 68-80-90-91 69-81-79-92 69-82-93-94 79-89-98-99 80-90-101-100 82-93-104-103 89-98-92-106 90-101-102-107 91-102-101-108 93-104-105-109 94-105-104-110 18-14-11-12 14-12-15-10 12-15-19-20 15-19-24-16 19-24-25-30 11-8-10-5 12-10-8-13 10-13-16-17 19-16-13-21 25-21-16-26 8-5-6-3 5-6-4-9 6-4-2-7 3-2-4-1";
  check("forcefield-opls-35", "9e67: the impropers are LigParGen's by LigParGen's own atom-order rule on the mol2: the rule gives LigParGen 2.1's 36 lines of pm6.mol2, atoms and order; the improper step writes them with the K of their atom names, d -1, n 2 (cvff); final.lmp names the option after its title and the style after Improper Coeffs", () => {
    const rule = run("python3", ["-c", "import sys; sys.path.insert(0, sys.argv[1]); import ff_steps\n"
      + "from molio.mol2_rows import rows\nA, B = rows(sys.argv[2], min_fields=5)\n"
      + "L, f = ff_steps.ligpargen_improper_lines([(a['id'], a['type'].split('.')[0], (a['x'], a['y'], a['z'])) for a in A], "
      + "[(b['a'], b['b']) for b in B])\nprint(' '.join('-'.join(map(str, x)) for x in L))", SCRIPTS, join(IN, "pm6.mol2")], env);
    assert(rule.code === 0 && rule.out.trim() === PM6_LPG, `the rule on pm6.mol2: exit ${rule.code}: ${(rule.out + rule.err).slice(-300)}`);
    const dir = ethylene(join(tmp, "9e67"));
    const r = improperStep(dir, "cvff");
    assert(r.code === 0, `the improper step: exit ${r.code}\n${(r.out + r.err).slice(-400)}`);
    const out = join(dir, "final.lmp");
    const co = sectionLines(out, "Improper Coeffs");
    assert(impRows(out).join("; ") === "2 1 3 4; 1 2 5 6", `impropers written: ${impRows(out).join("; ")}`);
    assert(co.lines.length === 1 && /^1 2\.5 -1 2\b/.test(co.lines[0]) && /^Improper Coeffs\s+# cvff$/.test(co.header), `coefficients: ${co.header} | ${co.lines.join(" | ")}`);
    assert(/^# forcefield-opls improper option: cvff \(LigParGen's impropers/.test(readFileSync(out, "utf8").split("\n")[1]), "no option line after the title");
  });
  check("forcefield-opls-36", "3a56: the OPLS to nharmonic conversion of a torsion with LigParGen's V4 writes the 5-term line n = 5, C1..C5 with C5 = -4 V4, in the compressed file and FF.txt, and keeps all five when it reads them back; a torsion with V4 = 0 keeps its 4-term line", () => {
    const merge = (name, dcoef, nharm) => {
      // LigParGen's own file of ethylene: one atom type per atom, as LigParGen writes it
      const dir = join(tmp, name);
      mkdirSync(dir, { recursive: true });
      const xyz = [[0, 0, 0], [1.33, 0, 0], [-0.57, 0.93, 0.1], [-0.57, -0.93, 0], [1.9, 0.93, 0], [1.9, -0.93, -0.08]];
      const heavy = (i) => i < 2;
      writeFileSync(join(dir, "whole.lmp"), ["LAMMPS data file generated with LigParGen (israel.cabezadevaca@yale.edu)", "",
        " 6 atoms", " 5 bonds", " 6 angles", " 4 dihedrals", " 2 impropers", " 6 atom types", " 5 bond types", " 6 angle types",
        " 4 dihedral types", " 2 improper types", "", " -5.0 5.0 xlo xhi", " -5.0 5.0 ylo yhi", " -5.0 5.0 zlo zhi", "",
        "Masses", "", ...xyz.map((_, i) => `${i + 1} ${heavy(i) ? "12.011" : "1.008"}`), "",
        "Pair Coeffs", "", ...xyz.map((_, i) => `${i + 1} ${heavy(i) ? "0.076 3.55" : "0.03 2.42"}`), "",
        "Bond Coeffs", "", "1 549.0 1.34", ...[2, 3, 4, 5].map(k => `${k} 340.0 1.08`), "",
        "Angle Coeffs", "", ...[1, 2, 4, 5].map(k => `${k} 35.0 121.0`), ...[3, 6].map(k => `${k} 35.0 117.0`), "",
        "Dihedral Coeffs", "", ...[1, 2, 3, 4].map(k => `${k} ${dcoef}`), "",
        "Improper Coeffs", "", "1 2.500 -1 2", "2 2.500 -1 2", "", "Atoms", "",
        ...xyz.map((p, i) => `${i + 1} 1 ${i + 1} ${heavy(i) ? "-0.23" : "0.115"} ${p.join(" ")}`), "",
        "Bonds", "", "1 1 1 2", "2 2 1 3", "3 3 1 4", "4 4 2 5", "5 5 2 6", "",
        "Angles", "", "1 1 2 1 3", "2 2 2 1 4", "3 3 3 1 4", "4 4 1 2 5", "5 5 1 2 6", "6 6 5 2 6", "",
        "Dihedrals", "", "1 1 3 1 2 5", "2 2 3 1 2 6", "3 3 4 1 2 5", "4 4 4 1 2 6", "",
        "Impropers", "", "1 1 2 1 3 4", "2 2 1 2 5 6", ""].join("\n"));
      // run from <dir>, as finalize.py runs it: its lammps/, mol2/ and summary/ are written there
      const r = run("bash", ["-c", 'cd "$1" && exec python3 "$2" whole.lmp', "_", dir, join(SCRIPTS, "06_index_merge.py")],
        { ...env, OPLS_OUTDIR: dir, OPLS_PREFIX_NAME: "ETH", ...(nharm ? { OPLS_DIHEDRALS: "nharmonic" } : {}) });
      const red = join(dir, "lammps", "whole_reduced.lmp");
      const ff = existsSync(join(dir, "FF.txt")) ? readFileSync(join(dir, "FF.txt"), "utf8") : "";
      const ffl = part(ff, "# Dihedral Coeffs", "# Improper Coeffs").split("\n").filter(l => /^\d/.test(l)).map(l => l.split("#")[0].trim().split(/\s+/).join(" "));
      return { r, dih: existsSync(red) ? sectionLines(red, "Dihedral Coeffs").lines.map(l => l.split("#")[0].trim()) : [], ff: ffl };
    };
    const show = (m) => `exit ${m.r.code}: ${m.dih.join(" | ")} | FF.txt ${m.ff.join(" | ")}\n${(m.r.out + m.r.err).slice(-300)}`;
    let m = merge("3a56_v4", "1.000 -0.500 0.300 0.700", false);
    const five = "5 0.150000 0.050000 3.300000 0.600000 -2.800000";
    assert(m.r.code === 0 && m.dih.length === 1 && m.dih[0] === `1 ${five}` && m.ff.join() === five, `V4 = 0.7: ${show(m)}`);
    m = merge("3a56_v0", "0.000 7.250 0.000 0.000", false);
    const four = "4 7.250000 0.000000 -7.250000 0.000000";
    assert(m.r.code === 0 && m.dih[0] === `1 ${four}` && m.ff.join() === four, `V4 = 0: ${show(m)}`);
    m = merge("3a56_nh", five, true);
    assert(m.r.code === 0 && m.dih[0] === `1 ${five}` && m.ff.join() === five, `a 5-term nharmonic line read back: ${show(m)}`);
  });
  check("forcefield-opls-37", "0a30: the improper option is cvff unless one is given; harmonic writes the same impropers in the same order as K_h = 2 K, chi0 = 180, improper_style harmonic, and stops on a d other than -1", () => {
    const d0 = join(tmp, "0a30_default");
    let r = run("python3", [join(SCRIPTS, "opls_plan.py"), join(IN, "pm6.mol2"), d0], env);
    const pl = readPlan(d0) || {};
    assert(r.code === 0 && pl.improper_style === "cvff" && pl.improper_style_source === "default"
           && /LigParGen's impropers/.test(pl.improper_label || ""), `plan without --improper-style: exit ${r.code}, ${pl.improper_style}\n${(r.out + r.err).slice(-300)}`);
    const dir = ethylene(join(tmp, "0a30"));
    r = improperStep(dir, "harmonic");
    const co = sectionLines(join(dir, "final.lmp"), "Improper Coeffs");
    const imp = impRows(join(dir, "final.lmp"));
    assert(r.code === 0 && imp.join("; ") === "2 1 3 4; 1 2 5 6" && co.lines.length === 1 && /^1 5\.0 180\.0\b/.test(co.lines[0])
           && /# harmonic$/.test(co.header), `harmonic: exit ${r.code}, ${imp.join("; ")} | ${co.header} | ${co.lines.join(" | ")}\n${(r.out + r.err).slice(-300)}`);
    const bad = ethylene(join(tmp, "0a30_bad"), { icoef: "1 2.5 1 2" });
    r = improperStep(bad, "harmonic");
    assert(r.code !== 0 && /d = -1 and n = 2 only/.test(readFileSync(join(bad, "fix_imp.log"), "utf8")), `d = 1: exit ${r.code}`);
  });
  const verifyEth = (name, opts, option) => {
    const dir = join(tmp, name);
    ethylene(join(dir, "work"), opts);
    if (option !== null) {
      const r = improperStep(join(dir, "work"), option);
      assert(r.code === 0, `the improper step: exit ${r.code}\n${(r.out + r.err).slice(-400)}`);
    }
    mkdirSync(join(dir, ".job"), { recursive: true });
    writeFileSync(join(dir, ".job", "net_charge"), "0\n");
    writeFileSync(join(dir, ".job", "plan.json"), JSON.stringify({ route: "whole", improper_style: option || "cvff", structure: { atoms: 6 } }));
    const r = run("python3", [join(SCRIPTS, "finish.py"), "verify", dir], env);
    const find = (what) => r.out.split("\n").find(l => new RegExp(`^\\s+LigParGen's ${what}\\s`).test(l)) || "";
    return { dir, out: r.out + r.err, line: find("impropers"), dih: find("dihedrals") };
  };
  check("forcefield-opls-38", "0ea6: on the whole route verify compares every improper and dihedral with LigParGen's own file term by term, at final.lmp's coordinates and moved 0.05 A: the hinge and energy of each improper (VMD's order fails), each dihedral's energy (another form is a warning)", () => {
    let v = verifyEth("0ea6_ok", {}, "cvff");
    assert(/LigParGen's impropers\s+ok\s+impropers 2 of 2 on LigParGen's hinge/.test(v.line) && /LigParGen's dihedrals\s+ok\s+dihedrals 4 of 4/.test(v.dih),
           `LigParGen's order: ${v.line || v.out.slice(-600)} | ${v.dih}`);
    v = verifyEth("0ea6_harmonic", {}, "harmonic");
    assert(/LigParGen's impropers\s+ok/.test(v.line) && /LigParGen's as K_h = 2 K, chi0 = 180/.test(v.line), `harmonic: ${v.line || v.out.slice(-600)}`);
    v = verifyEth("0ea6_vmd", {}, null);
    assert(/LigParGen's impropers\s+FAIL/.test(v.line) && /2 of 2 NOT on LigParGen's hinge/.test(v.line), `VMD's order: ${v.line || v.out.slice(-600)}`);
    v = verifyEth("0ea6_dih", { dih: "4 0.0 7.25 0.0 0.0" }, "cvff");
    assert(/LigParGen's dihedrals\s+ok\s+warning: 4 of 4 dihedrals differ from LigParGen's/.test(v.dih), `OPLS V1..V4 in an nharmonic line: ${v.dih || v.out.slice(-600)}`);
  });
  check("forcefield-opls-39", "7c11: tidy writes settings.lammps beside final.lmp with the improper_style of the option, and lammps-run's deck takes it", () => {
    const dir = join(tmp, "7c11");
    ethylene(join(dir, "work"));
    mkdirSync(join(dir, ".job"), { recursive: true });
    writeFileSync(join(dir, ".job", "plan.json"), JSON.stringify({ route: "whole", improper_style: "cvff", structure: { atoms: 6 } }));
    for (const f of ["final.mol2", "final.FF.txt"]) writeFileSync(join(dir, "work", f), "x\n");
    const t = run("python3", [join(SCRIPTS, "finish.py"), "tidy", dir], env);
    const st = join(dir, "settings.lammps");
    assert(t.code === 0 && existsSync(st) && /^improper_style cvff$/m.test(readFileSync(st, "utf8")), `tidy: exit ${t.code}\n${(t.out + t.err).slice(-300)}`);
    const d = run("python3", ["-c", "import sys; sys.path.insert(0, sys.argv[1]); import deck\n"
      + "print(deck._styles({'lammps_defaults': {'improper_style': 'harmonic'}}, deck.load_settings(sys.argv[2])))",
      join(skillDir("lammps-run"), "scripts"), st], env);
    assert(d.code === 0 && /^improper_style\s+cvff$/m.test(d.out), `the deck's styles: ${d.out}${d.err}`);
  });
  check("forcefield-opls-40", "9e67: the improper step leaves out VMD's improper on a centre other than C or N and counts it, and stops with an ERROR when LigParGen's rule and VMD's topology put impropers on different C or N atoms", () => {
    const dir = ethylene(join(tmp, "9e67_s"), { type2: "S.3" });
    let r = improperStep(dir, "cvff");
    const log = existsSync(join(dir, "fix_imp.log")) ? readFileSync(join(dir, "fix_imp.log"), "utf8") : "";
    assert(r.code === 0 && impRows(join(dir, "final.lmp")).join("; ") === "2 1 3 4" && /other centres left out: 1 on S;/.test(log),
           `an S centre: exit ${r.code}, ${impRows(join(dir, "final.lmp")).join("; ")}\n${log}${(r.out + r.err).slice(-300)}`);
    const one = ethylene(join(tmp, "9e67_one"), { vmdImps: ["1 1 4 3 2 1"] });
    r = improperStep(one, "cvff");
    const log2 = existsSync(join(one, "fix_imp.log")) ? readFileSync(join(one, "fix_imp.log"), "utf8") : "";
    assert(r.code !== 0 && /^ERROR: LigParGen's rule puts impropers on the C and N atoms 2 that VMD's topology has none on/m.test(log2),
           `C2 without VMD's improper: exit ${r.code}\n${log2}`);
  });
  check("forcefield-opls-41", "10df: on the FRAGMENTED and STANDIN routes (finalize.py recompress) final.FF.txt is written after the improper step: its impropers are those of final.lmp, harmonic K_h 180 and cvff K d n", () => {
    const got = [];
    const norm = (l, skip) => { const [v, c = ""] = l.split("#"); return `${v.trim().split(/\s+/).slice(skip).map(Number).join(" ")} # ${c.trim()}`; };
    for (const option of ["harmonic", "cvff"]) {
      const dir = ethylene(join(tmp, `10df_${option}`));
      copyFileSync(join(dir, "final.lmp"), join(dir, "skeleton.data"));
      const r = run("python3", ["-c", "import sys; sys.path.insert(0, sys.argv[1]); import finalize\n"
        + "from pathlib import Path\nw = Path(sys.argv[2])\nfinalize.recompress(w, w / 'eth.mol2', sys.argv[3])", SCRIPTS, dir, option], env);
      assert(r.code === 0 && existsSync(join(dir, "final.FF.txt")), `recompress ${option}: exit ${r.code}\n${(r.out + r.err).slice(-400)}`);
      const lmp = sectionLines(join(dir, "final.lmp"), "Improper Coeffs").lines.map((l) => norm(l, 1));
      const ff = part(readFileSync(join(dir, "final.FF.txt"), "utf8"), "# Improper Coeffs", "\u0000").split("\n")
        .filter((l) => /^-?\d/.test(l.trim())).map((l) => norm(l, 0));
      assert(lmp.length > 0 && ff.length === lmp.length && ff.every((x) => lmp.includes(x)), `${option}: final.lmp ${lmp.join(" | ")}; final.FF.txt ${ff.join(" | ")}`);
      got.push(`${option}: ${ff.join(" | ")}`);
    }
    return got.join("; ");
  });
  check("forcefield-opls-42", "4c4d: DMSO, whose S has three neighbours and no C or N has, gets the improper option none, and the plan and REPORT.md say that no C or N atom has exactly three neighbours", () => {
    const dir = join(tmp, "4c4d");
    mkdirSync(dir, { recursive: true });
    const xyz = [[0, 0, 0], [0, 0, 1.5], [1.7, 0, -0.6], [-0.85, 1.472, -0.6], [2.0431, -1.0275, -0.7211], [1.747, 0.5137, -1.5602],
      [2.3393, 0.5137, 0.118], [-0.1318, 2.2829, -0.7211], [-1.3184, 1.2557, -1.5602], [-1.6146, 1.7687, 0.118]];
    const type = ["S.o", "O.2", "C.3", "C.3", "H", "H", "H", "H", "H", "H"];
    writeFileSync(join(dir, "dmso.mol2"), ["@<TRIPOS>MOLECULE", "dmso", " 10 9 1 0 0", "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
      ...xyz.map((p, i) => `${i + 1} ${type[i].split(".")[0]}${i + 1} ${p.map((v) => v.toFixed(4)).join(" ")} ${type[i]} 1 DMS 0.0000`),
      "@<TRIPOS>BOND", "1 1 2 2", "2 1 3 1", "3 1 4 1", "4 3 5 1", "5 3 6 1", "6 3 7 1", "7 4 8 1", "8 4 9 1", "9 4 10 1", ""].join("\n"));
    const out = join(dir, "out");
    const p = run("python3", [join(SCRIPTS, "opls_plan.py"), join(dir, "dmso.mol2"), out], env);
    const pl = readPlan(out) || {};
    const r = run("python3", [join(SCRIPTS, "opls_plan.py"), "render", join(out, ".job", "plan.json")], env);
    const md = reportMd("4c4d_report", { improper_style: "none" });
    assert(p.code === 0 && pl.improper_style === "none" && pl.improper_label === "no C or N atom has exactly three neighbours",
           `plan exit ${p.code}: ${pl.improper_style}, '${pl.improper_label}'\n${(p.out + p.err).slice(-300)}`);
    assert(/^  impropers      none — no C or N atom in this molecule has exactly\n {17}three neighbours, so there is no improper to define$/m.test(r.out),
           `the plan: ${r.out.split("\n").filter((l) => /impropers|neighbours/.test(l)).join(" / ")}`);
    assert(md.includes("| improper style | none — no C or N atom in this molecule has exactly three neighbours, so there is no improper to define |"),
           part(md, "| charge model", "| BOSS"));
  });
  check("forcefield-opls-43", "3a65: the printed plan names the improper option and where it came from: 'improper style cvff  [default]  (improper_style cvff)' without --improper-style, 'improper style harmonic  [you asked]  (improper_style harmonic)' with it", () => {
    const got = [];
    for (const [name, extra, want] of [["3a65_default", [], /^  improper style cvff  \[default\]  \(improper_style cvff\)$/m],
                                       ["3a65_harmonic", ["--improper-style", "harmonic"], /^  improper style harmonic  \[you asked\]  \(improper_style harmonic\)$/m]]) {
      const d = join(tmp, name);
      const p = run("python3", [join(SCRIPTS, "opls_plan.py"), join(IN, "pm6.mol2"), d, ...extra], env);
      const r = run("python3", [join(SCRIPTS, "opls_plan.py"), "render", join(d, ".job", "plan.json")], env);
      const line = r.out.split("\n").find((l) => /improper style/.test(l)) || "";
      assert(p.code === 0 && r.code === 0 && want.test(r.out), `${name}: plan exit ${p.code}, render exit ${r.code}: '${line}'\n${(p.out + p.err).slice(-300)}`);
      got.push(line.trim());
    }
    return got.join(" | ");
  });
  check("forcefield-opls-44", "dcc4: a mol2 with a bond of order un: plan stops with NEEDS_INPUT naming the bond and opls.sh prep; a mol2 with more than 10 names 10 and the count of the rest; prep perceives its bond orders and converts it with structure-convert (bond orders: perceived, converted), a mol2 with every order set is copied (read, copied verbatim); after prep, plan shows the perceived molecule for the user's confirmation and goes on with --confirm-perceived; the mol2 with every order set plans as before", () => {
    mkdirSync(join(tmp, "dcc4"), { recursive: true });
    const dir = realpathSync(join(tmp, "dcc4"));   // plan prints resolved paths
    const un = join(dir, "pm6_un.mol2");
    const text = readFileSync(join(IN, "pm6.mol2"), "utf8");
    writeFileSync(un, text.replace(/^(@<TRIPOS>BOND\r?\n\s*1\s+2\s+1\s+)1\b/m, "$1un"));
    assert(/^@<TRIPOS>BOND\r?\n\s*1\s+2\s+1\s+un\b/m.test(readFileSync(un, "utf8")), "the fixture's bond 1 is not of order un");
    // plan before prep
    const out = join(dir, "out");
    const p1 = run("python3", [join(SCRIPTS, "opls_plan.py"), un, out], env);
    const t1 = p1.out + p1.err;
    assert(p1.code === 10 && /1 bond\(s\) of order 'un'/.test(t1) && /bond 1: atoms 2 \S+ and 1 \S+/.test(t1)
           && t1.includes(`opls.sh prep ${un} ${out}`), `plan before prep: exit ${p1.code}\n${t1.slice(-500)}`);
    // every bond of order un: 10 named, then the count of the rest
    const all = join(dir, "pm6_all_un.mol2");
    const [head, bonds] = text.split(/(?<=@<TRIPOS>BOND\r?\n)/);
    writeFileSync(all, head + bonds.replace(/^(\s*\d+\s+\d+\s+\d+\s+)\S+/gm, "$1un"));
    const nb = (bonds.match(/^\s*\d+\s+\d+\s+\d+\s+\S+/gm) || []).length;
    const pa = run("python3", [join(SCRIPTS, "opls_plan.py"), all, join(dir, "out_all")], env);
    const ta = pa.out + pa.err;
    assert(pa.code === 10 && nb > 10 && new RegExp(`${nb} bond\\(s\\) of order 'un'`).test(ta)
           && (ta.match(/^NEED: +bond \d+: atoms /gm) || []).length === 10 && new RegExp(`^NEED: +and ${nb - 10} more$`, "m").test(ta),
           `plan on ${nb} bonds of order un: exit ${pa.code}\n${ta.slice(0, 900)}`);
    // what prep does with each, in its first line (the test config has no RDKit env, so it stops soon after)
    const said = (src, name) => {
      const d = join(dir, name);
      mkdirSync(join(d, ".job"), { recursive: true });
      const r = run("bash", [join(SCRIPTS, "opls_prep.sh"), src, d], env);
      return (r.out.match(/^format: mol2 +bond orders: (\S+ +(?:copied verbatim|converted by structure-convert))$/m) || [])[1];
    };
    const sun = said(un, "prep_un"), sset = said(join(IN, "pm6.mol2"), "prep_set");
    assert(/^perceived +converted by structure-convert$/.test(sun) && /^read +copied verbatim$/.test(sset),
           `prep says "${sun}" for the un mol2, "${sset}" for pm6.mol2`);
    // plan after prep: the prep.json a finished prep leaves (bond orders perceived), then --confirm-perceived
    const sha = createHash("sha256").update(readFileSync(un)).digest("hex");
    writeFileSync(join(out, "prep.json"), JSON.stringify({
      source: { path: un, format: "mol2", sha256: sha }, mol2: join(IN, "pm6.mol2"), converted: true,
      bond_orders: "perceived", formula: "test", net_charge: 0, atoms: 158, hydrogens: 60, smiles: "test" }));
    const p2 = run("python3", [join(SCRIPTS, "opls_plan.py"), un, out], env);
    const t2 = p2.out + p2.err;
    assert(p2.code === 10 && /This input is a 'mol2' file with bonds of order 'un' \(unknown\)\./.test(t2)
           && /PERCEIVED from the geometry/.test(t2) && /--confirm-perceived/.test(t2), `plan after prep: exit ${p2.code}\n${t2.slice(-500)}`);
    const p3 = run("python3", [join(SCRIPTS, "opls_plan.py"), un, out, "--confirm-perceived"], env);
    const pl = readPlan(out) || {};
    const prov = pl.provenance || {};
    assert(p3.code === 0 && prov.bond_orders === "perceived" && prov.source_format === "mol2",
           `plan --confirm-perceived: exit ${p3.code}, provenance ${JSON.stringify(prov)}\n${(p3.out + p3.err).slice(-500)}`);
    const p4 = plan("pm6.mol2");
    assert(p4.code === 0 && !/order 'un'/.test(p4.text), `pm6.mol2: exit ${p4.code}\n${p4.text.slice(-300)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}

check("forcefield-opls-shake-stats", "shake: each shipped water settings file prints SHAKE statistics (N > 0), since N = 0 segfaults a minimisation in LAMMPS 22Jul2025", () => {
  const bad = ["settings.lammps", "settings_tip4p-2005.lammps"].map((f) => [f, (readFileSync(join(skillDir("forcefield-opls"), "data", "water", f), "utf8").match(/^fix\s+\S+\s+all\s+shake\s+\S+\s+\S+\s+(\S+)/m) || [])[1]])
    .filter(([, n]) => !(Number(n) > 0));
  assert(bad.length === 0, `SHAKE statistics interval: ${JSON.stringify(bad)}`);
});
report();
