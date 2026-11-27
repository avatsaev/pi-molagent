// opls-pipeline: one check per fixed problem of its scripts and examples (the problem id is in each description).
import { readdirSync, readFileSync, writeFileSync, mkdirSync, rmSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture } from "../lib.mjs";

const SCRIPTS = join(PKG, "skills", "opls-pipeline", "scripts");
const EX = join(PKG, "skills", "opls-pipeline", "examples");
const PS = fixture("ps.mol2");   // polystyrene unit; its phenyl ring is written in Kekule form (bonds 1 and 2)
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
    const r = run("python3", [join(SCRIPTS, "04_preflight_cuts.py"), design]);
    assert(r.code !== 0 && /cut 5-6 lies inside a ring/.test(r.out) && /PREFLIGHT: FAIL/.test(r.out), r.out.slice(-400));
  });
  check("opls-pipeline-2", "28cb: the multi-bridge designer grows a fragment over a whole Kekule-written ring", () => {
    const py = join(tmp, "close_set.py");
    writeFileSync(py, [
      "import importlib.util, sys",
      `spec = importlib.util.spec_from_file_location('mb', ${JSON.stringify(join(SCRIPTS, "08b_multibridge.py"))})`,
      "mb = importlib.util.module_from_spec(spec); spec.loader.exec_module(mb)",
      `atoms, bonds = mb.ad.parse_mol2(${JSON.stringify(PS)})`,
      "adj = mb.ad.build_adj(atoms, bonds)",
      "bbk = {frozenset({b['a'], b['b']}): b for b in bonds}",
      `_, res = mb.ad.run_structure(${JSON.stringify(PS)})`,
      "rb = mb.ad.ring_bond_keys(res.get('all_rings') or [], adj)",
      "S = mb.close_set({5}, adj, bbk, res['ring_systems'], atoms, rb)",
      "cuts = mb.to_cuts(S, adj, bbk, rb)",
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
    const verify = join(PKG, "skills", "forcefield-opls", "scripts", "verify_final.py");
    const outs = [];
    for (const d of readdirSync(join(EX, "outputs"))) outs.push(join(EX, "outputs", d, "final.lmp"));
    for (const t of readdirSync(join(EX, "tests"))) for (const k of ["whole", "fragmented"]) outs.push(join(EX, "tests", t, k, "final.lmp"));
    for (const lmp of outs) {
      const text = readFileSync(lmp, "utf8");
      const atoms = +text.match(/^\s*(\d+)\s+atoms/m)[1];
      const d = join(tmp, `v${outs.indexOf(lmp)}`);
      mkdirSync(join(d, "work"), { recursive: true });
      mkdirSync(join(d, ".job"), { recursive: true });
      writeFileSync(join(d, "work", "final.lmp"), text);
      writeFileSync(join(d, ".job", "plan.json"), JSON.stringify({ structure: { atoms } }));
      const r = run("python3", [verify, d]);
      assert(r.code === 0 && /VERDICT: PASS/.test(r.out), `${lmp}: exit ${r.code}\n${r.out.slice(-300)}`);
    }
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
