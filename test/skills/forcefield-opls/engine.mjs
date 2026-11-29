// forcefield-opls, engine scripts: one check per fixed problem of the scripts and examples (the problem id is in each description).
import { readdirSync, readFileSync, writeFileSync, mkdirSync, rmSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, fixture } from "../lib.mjs";

const SCRIPTS = join(PKG, "skills", "forcefield-opls", "scripts");
const EX = join(PKG, "skills", "forcefield-opls", "examples");
const PS = fixture("ps.mol2");   // polystyrene unit; its phenyl ring is written in Kekule form (bonds 1 and 2)
const CROWN = fixture("crown18c6_C16.mol2");   // 18-crown-6 with a C16 tail: one 18-atom ring
const tmp = tempDir("opls-pipeline");

function mol2(path) {
  const atoms = new Map(), bonds = [];
  let sec = "";
  for (const raw of readFileSync(path, "utf8").split("\n")) {
    const l = raw.replace(/\r$/, "").trim();
    if (l.startsWith("@<TRIPOS>")) { sec = l.slice(9); continue; }
    const p = l.split(/\s+/);
    if (sec === "ATOM" && p.length >= 6) atoms.set(p[0], p[5]);
    else if (sec === "BOND" && p.length >= 4) bonds.push([p[1], p[2], p[3]]);
  }
  const adj = new Map([...atoms.keys()].map(a => [a, new Set()]));
  for (const [a, b] of bonds) { adj.get(a).add(b); adj.get(b).add(a); }
  const inRing = (a, b) => {           // a and b stay connected without the bond a-b
    const seen = new Set([a]), stack = [a];
    while (stack.length) {
      const x = stack.pop();
      for (const y of adj.get(x)) {
        if ((x === a && y === b) || (x === b && y === a)) continue;
        if (y === b) return true;
        if (!seen.has(y)) { seen.add(y); stack.push(y); }
      }
    }
    return false;
  };
  return { atoms, bonds, inRing };
}
const examples = () => readdirSync(join(EX, "inputs")).filter(f => f.endsWith(".mol2")).map(f => join(EX, "inputs", f));

try {
  check("opls-pipeline-1", "28cb: preflight rejects a cut inside a ring, whatever its bond label", () => {
    const design = join(tmp, "ring_cut.json");
    writeFileSync(design, JSON.stringify({ input_mol2: PS, R: 2, size_target: [5, 20], size_hardcap: 200,
      fragments: [{ name: "fragA", cuts: [{ a: 5, b: 6, keep: "A" }] }] }));
    const r = run("python3", [join(SCRIPTS, "ff_design.py"), "04_preflight_cuts.py", design]);
    assert(r.code !== 0 && /cut 5-6 lies inside a ring/.test(r.out) && /PREFLIGHT: FAIL/.test(r.out), r.out.slice(-400));
  });
  check("opls-pipeline-2", "28cb: the multi-bridge designer grows a fragment over a whole Kekule-written ring", () => {
    const py = join(tmp, "close_set.py");
    writeFileSync(py, [
      "import importlib.util, sys",
      `spec = importlib.util.spec_from_file_location('fd', ${JSON.stringify(join(SCRIPTS, "ff_design.py"))})`,
      "fd = importlib.util.module_from_spec(spec); spec.loader.exec_module(fd)",
      `atoms, bonds = fd.design_parse_mol2(${JSON.stringify(PS)})`,
      "adj = fd.design_build_adj(atoms, bonds)",
      "bbk = {frozenset({b['a'], b['b']}): b for b in bonds}",
      `_, res = fd.design_run_structure(${JSON.stringify(PS)})`,
      "rb = fd.design_ring_bond_keys(adj)",
      "S = fd.multibridge_close_set({5}, adj, bbk, res['ring_systems'], atoms, rb)",
      "cuts = fd.multibridge_to_cuts(S, adj, bbk, rb)",
      "print('RING', sorted(a for a in S if a in {5, 6, 7, 8, 9, 10}))",
      "print('CUTS', [(c['a'], c['b']) for c in cuts])",
    ].join("\n"));
    const r = run("python3", [py]);
    assert(r.code === 0 && r.out.includes("RING [5, 6, 7, 8, 9, 10]"), `${r.out}${r.err.slice(-300)}`);
  });
  check("opls-pipeline-3", "2acf: no example input labels a bond between aromatic carbons 'am'", () => {
    for (const f of examples()) {
      const m = mol2(f);
      const bad = m.bonds.filter(([a, b, o]) => o === "am" && m.atoms.get(a) === "C.ar" && m.atoms.get(b) === "C.ar");
      assert(bad.length === 0, `${f}: ${bad.length} 'am' bonds between C.ar atoms`);
    }
  });
  check("opls-pipeline-4", "0662: every 'ar' bond of an example input lies inside a ring, as RDKit and LigParGen require", () => {
    for (const f of examples()) {
      const m = mol2(f);
      const bad = m.bonds.filter(([a, b, o]) => o === "ar" && !m.inRing(a, b));
      assert(bad.length === 0, `${f}: 'ar' bonds outside a ring: ${bad.slice(0, 4).map(x => x.slice(0, 2).join("-")).join(", ")}`);
    }
  });
  check("opls-pipeline-5", "2acf: every example output passes forcefield-opls's verification", () => {
    const verify = join(PKG, "skills", "forcefield-opls", "scripts", "finish.py");
    const outs = [];
    const walk = (d) => { for (const x of readdirSync(d, { withFileTypes: true })) {
      if (x.isDirectory()) walk(join(d, x.name)); else if (x.name === "final.lmp") outs.push(join(d, x.name)); } };
    walk(join(EX, "outputs"));
    for (const lmp of outs) {
      const text = readFileSync(lmp, "utf8");
      const atoms = +text.match(/^\s*(\d+)\s+atoms/m)[1];
      const d = join(tmp, `v${outs.indexOf(lmp)}`);
      mkdirSync(join(d, "work"), { recursive: true });
      mkdirSync(join(d, ".job"), { recursive: true });
      writeFileSync(join(d, "work", "final.lmp"), text);
      writeFileSync(join(d, ".job", "plan.json"), JSON.stringify({ structure: { atoms } }));
      const r = run("python3", [verify, "verify", d]);
      assert(r.code === 0 && /VERDICT: PASS/.test(r.out), `${lmp}: exit ${r.code}\n${r.out.slice(-300)}`);
    }
  });
  check("opls-pipeline-6", "89a0: Phase A says DESIGN FAILED or PREFLIGHT FAILED and exits 3 when the design or the preflight fails", () => {
    const cfg = join(tmp, "dryrun.json");
    writeFileSync(cfg, JSON.stringify({ runner: { mode: "dry-run" } }));
    const env = { MOLAGENT_PKG_ROOT: PKG, MOLAGENT_EFFECTIVE_CONFIG: cfg };
    const cases = [   // pm6 forced below the 120-atom cap has no design; IEICO-4F's radius-8 design fails the preflight
      [join(EX, "inputs", "pm6.mol2"), ["--force-fragment"], { OPLS_FRAG_HARDCAP: "120" }, /DESIGN FAILED — see .*design\.log/],
      [join(EX, "inputs", "IEICO-4F.mol2"), [], {}, /PREFLIGHT FAILED — see .*preflight\.log/],
    ];
    for (const [input, flags, extra, msg] of cases) {
      const wd = join(tmp, `phaseA_${cases.findIndex(c => c[0] === input)}`);
      const r = run("bash", [join(SCRIPTS, "09_run_pipeline.sh"), input, wd, ...flags], { ...env, ...extra });
      assert(r.code === 3 && msg.test(r.err), `${input}: exit ${r.code}\n${(r.out + r.err).slice(-300)}`);
    }
  });
  check("opls-pipeline-7", "9533: the designers cut no bond of an 18-membered ring, which structure-analyze does not find", () => {
    const m = mol2(CROWN);
    const ringCuts = (path) => JSON.parse(readFileSync(path, "utf8")).fragments.flatMap(f => f.cuts)
      .filter(c => m.inRing(String(c.a), String(c.b))).map(c => `${c.a}-${c.b}`);
    // 08_auto_design.py, forced below the cap: the bridge around the tail cut reaches the crown ring
    const dj = join(tmp, "crown_design.json");
    const r = run("python3", [join(SCRIPTS, "ff_design.py"), "08_auto_design.py", CROWN, dj, "--force-fragment", "--radius", "6"], { OPLS_FRAG_HARDCAP: "54" });
    assert(r.code === 0, `08_auto_design.py exit ${r.code}\n${(r.out + r.err).slice(-300)}`);
    const cutA = ringCuts(dj);
    assert(cutA.length === 0, `08_auto_design.py cut ring bonds ${cutA.join(" ")}`);
    // 08b_multibridge.py from one fragment of the whole molecule, above its cap
    const din = join(tmp, "crown_one.json"), dout = join(tmp, "crown_mb.json");
    writeFileSync(din, JSON.stringify({ input_mol2: CROWN, R: 2, size_target: [30, 60], size_hardcap: 60,
      fragments: [{ name: "fragK1", cuts: [] }] }));
    const q = run("python3", [join(SCRIPTS, "ff_design.py"), "08b_multibridge.py", CROWN, din, dout, "--hardcap", "60"]);
    const stuck = q.code === 3 && /STUCK/.test(q.err);
    assert(stuck || (q.code === 0 && ringCuts(dout).length === 0),
      `08b_multibridge.py exit ${q.code}: ring cuts ${q.code === 0 ? ringCuts(dout).join(" ") : "-"}\n${q.err.slice(-300)}`);
  });
  check("opls-pipeline-8", "f680: Phase A shows parameterize.sh's refusal with SUBMIT FAILED and keeps its exit code", () => {
    const cfg = join(tmp, "nopartition.json");   // runner.mode slurm without a partition: parameterize.sh exits 4 before submitting
    writeFileSync(cfg, JSON.stringify({ runner: { mode: "slurm", slurm: {} },
      ligpargen: { container: "/x.sif", boss_dir: "/x", src_dir: "/x", conda_python: "/x/python" } }));
    const r = run("bash", [join(SCRIPTS, "09_run_pipeline.sh"), join(EX, "inputs", "pm6.mol2"), join(tmp, "phaseA_submit")],
      { MOLAGENT_PKG_ROOT: PKG, MOLAGENT_EFFECTIVE_CONFIG: cfg });
    assert(r.code === 4 && /SUBMIT FAILED: whole \(parameterize\.sh exit 4\)/.test(r.err) && /default_partition not set/.test(r.err),
      `exit ${r.code}\n${(r.out + r.err).slice(-300)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
