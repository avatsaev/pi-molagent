// dihedral-fit-pipeline: one check per fixed problem of its scripts (the problem id is in each description).
// Fixtures: test/skills/fixtures/dihedral-fit-pipeline (DME as mol2 and as LAMMPS data), fixtures/ps.mol2 and tri_cyclo_C40.mol2.
import { copyFileSync, readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture, readMol2, dist } from "../lib.mjs";

const S = join(PKG, "skills", "dihedral-fit-pipeline", "scripts");
const tmp = tempDir("dihedral-fit-pipeline");
const cfg = join(tmp, "config.json");
writeFileSync(cfg, JSON.stringify({ runner: { mode: "dry-run", slurm: { default_partition: "p" } }, cluster: {}, binaries: {} }));
// the stage gates return under --no-interactive with this variable (checks only)
const ENV = { MOLAGENT_EFFECTIVE_CONFIG: cfg, MOLAGENT_PKG_ROOT: PKG, DIHFIT_ALLOW_AUTOPILOT: "yes-i-explicitly-authorized" };
const py = (script, args) => run("python3", ["-B", join(S, script), ...args, "--no-interactive"], ENV);
const last = (r) => (r.out.trim().split("\n").pop() || r.err.trim().split("\n").pop() || "");
const DME = join(fixture("dihedral-fit-pipeline"), "dme.mol2");
const dme = readMol2(DME);

function molDir(name, molFile, ext, quads) {
  const d = join(tmp, name);
  mkdirSync(join(d, "results_pipeline", "00_topology"), { recursive: true });
  copyFileSync(molFile, join(d, `molecule.${ext}`));
  writeFileSync(join(d, "gaussian_template.gjf"), "%chk=x.chk\n%nprocshared=4\n%mem=4GB\n#p opt=modredundant b3lyp/6-31g(d)\n\ndme\n\n0 1\n");
  if (quads) writeFileSync(join(d, "results_pipeline", "00_topology", "dihedrals_proposed.json"),
    JSON.stringify({ proposed_dihedrals: quads, approved_dihedrals_for_scan: quads }));
  return d;
}
function gjfAtoms(path) {
  const L = readFileSync(path, "utf8").split("\n");
  let i = L.findIndex((l) => l.trim() === "0 1") + 1;
  const out = [];
  for (; L[i].trim(); i++) { const w = L[i].trim().split(/\s+/); out.push({ el: w[0], x: +w[1], y: +w[2], z: +w[3] }); }
  return out;
}
function dihedral(p1, p2, p3, p4) {
  const s = (a, b) => [b.x - a.x, b.y - a.y, b.z - a.z];
  const cr = (u, v) => [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
  const dt = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
  const b1 = s(p1, p2), b2 = s(p2, p3), b3 = s(p3, p4);
  return Math.atan2(Math.sqrt(dt(b2, b2)) * dt(b1, cr(b2, b3)), dt(cr(b1, b2), cr(b2, b3))) * 180 / Math.PI;
}
const QUADS = [[1, 2, 5, 6], [5, 6, 9, 12]];
const RES = ["--mem", "4GB", "--nprocshared", "2"];  // the user's %mem and %nprocshared

try {
  check("dihedral-fit-pipeline-1", "6c71: 00a reports structure-analyze's ring count and sidechain arms, no head/tail line, and proposes no quartets for a molecule with rings", () => {
    const d = molDir("rings", join(PKG, "test", "skills", "fixtures", "ps.mol2"), "mol2");
    const r = py("00a_topology_report.py", ["--mol-dir", d]);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const sa = run("python3", ["-B", join(PKG, "skills", "structure-analyze", "scripts", "describe_molecule.py"), join(d, "molecule.mol2"), "--json"]);
    const st = JSON.parse(sa.out).structure;
    const rep = readFileSync(join(d, "results_pipeline", "00_topology", "REPORT.md"), "utf8");
    assert(st.rings_total > 0 && rep.includes(`- Rings: ${st.rings_total} (`), `rings ${st.rings_total}: ${rep.split("\n").find((l) => l.startsWith("- Rings")) || "no Rings line"}`);
    assert(rep.includes(`- Sidechain arms: ${st.n_sidechain_arms}`) && !/Polymerization|head=/.test(rep), "sidechain line, or a head/tail line");
    const p = JSON.parse(readFileSync(join(d, "results_pipeline", "00_topology", "dihedrals_proposed.json"), "utf8"));
    assert(p.approved_dihedrals_for_scan.length === 0 && p.n_rings === st.rings_total && /has rings/.test(rep), "a proposal, or no rings sentence");
  });
  check("dihedral-fit-pipeline-2", "f223: 00b turns each quartet to 0 deg about its central bond with every bond length kept, and refuses a bond in a ring", () => {
    const d = molDir("turn", DME, "mol2", QUADS);
    const r = py("00b_gaussian_setup.py", ["--mol-dir", d, ...RES]);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    for (const q of QUADS) {
      const g = gjfAtoms(join(d, "results_pipeline", "00_gaussian", q.join("-"), "scan_relaxed_scan.com"));
      const phi = dihedral(...q.map((k) => g[k - 1]));
      assert(Math.abs(phi) < 0.05, `${q.join("-")} starts at ${phi.toFixed(3)} deg`);
      for (const b of dme.bonds) {
        const was = dist(dme.atoms[b.a - 1], dme.atoms[b.b - 1]), now = dist(g[b.a - 1], g[b.b - 1]);
        assert(Math.abs(was - now) < 1e-3, `${q.join("-")}: bond ${b.a}-${b.b} ${was.toFixed(4)} -> ${now.toFixed(4)} A`);
      }
    }
    const ring = molDir("ring_bond", join(PKG, "test", "skills", "fixtures", "tri_cyclo_C40.mol2"), "mol2");
    const m = readMol2(join(ring, "molecule.mol2"));
    const adj = {};
    for (const b of m.bonds) { (adj[b.a] ||= []).push(b.b); (adj[b.b] ||= []).push(b.a); }
    const reach = (from, to, a, b) => {  // is `to` reached from `from` without bond a-b?
      const seen = new Set([from]), todo = [from];
      while (todo.length) {
        const x = todo.pop();
        for (const y of adj[x]) {
          if ((x === a && y === b) || (x === b && y === a) || seen.has(y)) continue;
          if (y === to) return true;
          seen.add(y); todo.push(y);
        }
      }
      return false;
    };
    const rb = m.bonds.find((b) => adj[b.a].length > 1 && adj[b.b].length > 1 && reach(b.a, b.b, b.a, b.b));
    assert(rb, "fixture: no ring bond");
    const q = [adj[rb.a].find((x) => x !== rb.b), rb.a, rb.b, adj[rb.b].find((x) => x !== rb.a)];
    writeFileSync(join(ring, "results_pipeline", "00_topology", "dihedrals_proposed.json"), JSON.stringify({ proposed_dihedrals: [q], approved_dihedrals_for_scan: [q] }));
    const r2 = py("00b_gaussian_setup.py", ["--mol-dir", ring, ...RES]);
    assert(r2.code === 1 && new RegExp(`bond ${rb.a}-${rb.b} is in a ring`).test(r2.out + r2.err), `ring bond ${rb.a}-${rb.b}: exit ${r2.code} ${last(r2)}`);
  });
  check("dihedral-fit-pipeline-3", "d4c1: 00b given molecule.data writes the elements of the masses, as from the mol2", () => {
    const d = molDir("data", join(fixture("dihedral-fit-pipeline"), "dme.data"), "data", QUADS);
    const r = py("00b_gaussian_setup.py", ["--mol-dir", d, ...RES]);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const els = gjfAtoms(join(d, "results_pipeline", "00_gaussian", "1-2-5-6", "scan_relaxed_scan.com")).map((a) => a.el).join("");
    assert(els === "COHHCCHHOHHCHHHH", `elements ${els}`);
    const a = readFileSync(join(d, "results_pipeline", "00_gaussian", "1-2-5-6", "scan_relaxed_scan.com"), "utf8");
    const b = readFileSync(join(tmp, "turn", "results_pipeline", "00_gaussian", "1-2-5-6", "scan_relaxed_scan.com"), "utf8");
    assert(a === b, "the scan input from molecule.data differs from the one from molecule.mol2");
  });
  check("dihedral-fit-pipeline-4", "68bd: 00c collect writes every element of the log (Cl here) into scan_optimized.xyz, one frame per converged point", () => {
    const d = join(tmp, "g16");
    const job = join(d, "results_pipeline", "00_gaussian", "1-2-3-4");
    mkdirSync(job, { recursive: true });
    const xyz = [[17, 1.7, 0.0, 0.0], [6, 0.0, 0.0, 0.0], [6, -0.5, 1.4, 0.0], [17, -2.2, 1.6, 0.3]];
    writeFileSync(join(job, "scan_relaxed_scan.com"), "#p opt=modredundant\n\nt\n\n0 1\n" + xyz.map((a) => ` ${a[0] === 17 ? "Cl" : "C"} ${a[1]} ${a[2]} ${a[3]}`).join("\n") + "\n\nD 1 2 3 4 S 36 10.000000\n\n");
    const block = (dz) => ["                         Standard orientation:", " ------", " Center     Atomic      Atomic             Coordinates (Angstroms)",
      " Number     Number       Type             X           Y           Z", " ------",
      ...xyz.map((a, k) => `      ${k + 1}         ${a[0]}           0        ${a[1].toFixed(6)}    ${a[2].toFixed(6)}    ${(a[3] + dz).toFixed(6)}`), " ------"];
    const log = [...block(0), " SCF Done:  E(RB3LYP) =  -999.100000     A.U. after   10 cycles", "    Optimization completed.",
      ...block(0.1), " SCF Done:  E(RB3LYP) =  -999.090000     A.U. after   10 cycles", "    Optimization completed.", " Normal termination of Gaussian 16"];
    writeFileSync(join(job, "scan.log"), log.join("\n") + "\n");
    writeFileSync(join(d, "results_pipeline", "00_gaussian", "manifest.json"), JSON.stringify({ jobs: [{ dihedral: [1, 2, 3, 4], label: "1-2-3-4", dir: job }] }));
    const r = py("00c_gaussian_submit.py", ["--mol-dir", d, "--mode", "collect"]);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const lines = readFileSync(join(job, "scan_optimized.xyz"), "utf8").trim().split("\n");
    const els = lines.filter((l) => l.trim().split(/\s+/).length === 4).map((l) => l.trim().split(/\s+/)[0]).join(" ");
    assert(els === "Cl C C Cl Cl C C Cl", `elements ${els}`);
    const csv = readFileSync(join(job, "scan_pes.csv"), "utf8").trim().split("\n");
    assert(csv.length === 3, `scan_pes.csv has ${csv.length - 1} rows`);
  });
  check("dihedral-fit-pipeline-5", "bdb0: a scan's data file whose atoms lie outside its box gets a box around the atoms; one that encloses them stays as it was", () => {
    const scan = (dir) => run("python3", ["-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lammps_runner as L; "
      + "L.write_scan_inputs(sys.argv[2], 'molecule.data', (1, 2, 5, 6), [0.0, 10.0])", join(S, "lib"), dir], ENV);
    const box = (p) => Object.fromEntries(readFileSync(p, "utf8").split("\n").filter((l) => /[xyz]lo [xyz]hi/.test(l))
      .map((l) => { const w = l.trim().split(/\s+/); return [w[2][0], [+w[0], +w[1]]]; }));
    const atoms = (p) => { const L = readFileSync(p, "utf8").split("\n"); const k = L.findIndex((l) => l.startsWith("Atoms"));
      const out = []; for (const l of L.slice(k + 2)) { if (!l.trim()) break; const w = l.trim().split(/\s+/); out.push([+w[4], +w[5], +w[6]]); } return out; };
    const d = join(tmp, "box_out");
    mkdirSync(d, { recursive: true });
    copyFileSync(join(fixture("dihedral-fit-pipeline"), "dme.data"), join(d, "molecule.data"));
    const before = atoms(join(d, "molecule.data"));
    const r = scan(d);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const b = box(join(d, "molecule.data")), after = atoms(join(d, "molecule.data"));
    assert(JSON.stringify(after) === JSON.stringify(before), "atom positions changed");
    for (const [k, i] of [["x", 0], ["y", 1], ["z", 2]]) assert(after.every((p) => p[i] > b[k][0] && p[i] < b[k][1]), `an atom outside ${k} ${b[k]}`);
    const d2 = join(tmp, "box_in");
    mkdirSync(d2, { recursive: true });
    copyFileSync(join(d, "molecule.data"), join(d2, "molecule.data"));
    const text = readFileSync(join(d2, "molecule.data"), "utf8");
    assert(scan(d2).code === 0 && readFileSync(join(d2, "molecule.data"), "utf8") === text, "a box that encloses the atoms was rewritten");
  });
  check("dihedral-fit-pipeline-6", "da65: the scan deck takes the improper_style the data file names after Improper Coeffs (cvff, harmonic)", () => {
    // pm6 of forcefield-opls's examples; its largest atom-atom distance (32.2 A) needs a Coulomb cutoff above 30 A
    const ex = join(PKG, "skills", "forcefield-opls", "examples", "outputs");
    const cvff = readFileSync(join(ex, "whole_vs_fragmented", "whole", "final.lmp"), "utf8");
    const dih = (t) => { const L = t.split("\n"); const k = L.findIndex((l) => l.split("#")[0].trim() === "Dihedrals");
      return L[k + 2].trim().split(/\s+/).slice(2, 6).map(Number); };
    const deck = (name, text) => {
      const d = join(tmp, `da65_${name}`);
      mkdirSync(d, { recursive: true });
      writeFileSync(join(d, "molecule.data"), text);
      const q = dih(text);
      const r = run("python3", ["-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lammps_runner as L; L.COUL_CUTOFF_A = 40.0; "
        + "L.write_scan_inputs(sys.argv[2], 'molecule.data', tuple(int(v) for v in sys.argv[3:7]), [0.0])", join(S, "lib"), d, ...q.map(String)], ENV);
      const t = r.code === 0 ? readFileSync(join(d, "opls.in"), "utf8") : "";
      return { r, imp: (t.match(/^improper_style\s+(\S+)/m) || [])[1] };
    };
    const a = deck("cvff", cvff);
    const b = deck("harmonic", readFileSync(join(ex, "improper_styles", "harmonic", "final.lmp"), "utf8"));
    assert(a.r.code === 0 && a.imp === "cvff", `cvff: exit ${a.r.code}, improper_style ${a.imp} ${last(a.r)}`);
    assert(b.r.code === 0 && b.imp === "harmonic", `harmonic: exit ${b.r.code}, improper_style ${b.imp} ${last(b.r)}`);
  });
  check("dihedral-fit-pipeline-7", "c55d: the scan deck of a data file without the comment takes the improper_style of its improper coefficient lines, 3 values cvff, 2 values harmonic; a file without impropers gets cvff", () => {
    const ex = join(PKG, "skills", "forcefield-opls", "examples", "outputs");
    const bare = (p) => readFileSync(p, "utf8").replace(/^Improper Coeffs\s+#\s*\S+$/m, "Improper Coeffs");
    const deck = (name, text, quad) => {
      const d = join(tmp, `c55d_${name}`);
      mkdirSync(d, { recursive: true });
      writeFileSync(join(d, "molecule.data"), text);
      const r = run("python3", ["-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lammps_runner as L; L.COUL_CUTOFF_A = 40.0; "
        + "L.write_scan_inputs(sys.argv[2], 'molecule.data', tuple(int(v) for v in sys.argv[3:7]), [0.0])", join(S, "lib"), d, ...quad.map(String)], ENV);
      const t = r.code === 0 ? readFileSync(join(d, "opls.in"), "utf8") : "";
      return { r, imp: (t.match(/^improper_style\s+(\S+)/m) || [])[1] };
    };
    const dih = (t) => { const L = t.split("\n"); const k = L.findIndex((l) => l.split("#")[0].trim() === "Dihedrals");
      return L[k + 2].trim().split(/\s+/).slice(2, 6).map(Number); };
    const three = bare(join(ex, "whole_vs_fragmented", "whole", "final.lmp"));
    const two = bare(join(ex, "improper_styles", "harmonic", "final.lmp"));
    const none = readFileSync(join(fixture("dihedral-fit-pipeline"), "dme.data"), "utf8");
    const got = [deck("three", three, dih(three)), deck("two", two, dih(two)), deck("none", none, [1, 2, 5, 6])];
    assert(got.every((g) => g.r.code === 0) && got.map((g) => g.imp).join(" ") === "cvff harmonic cvff",
           `improper_style of 3 values, 2 values, none: ${got.map((g) => `${g.imp} (exit ${g.r.code})`).join(", ")} ${got.map((g) => last(g.r)).join(" | ")}`);
  });
} finally {
  report();
}
