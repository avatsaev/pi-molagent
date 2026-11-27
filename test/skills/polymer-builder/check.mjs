// polymer-builder: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture, readMol2, dist, angle, volume } from "../lib.mjs";

const BUILD = join(PKG, "skills", "polymer-builder", "scripts", "build_polymer.py");
const PS = fixture("ps.mol2");   // polystyrene unit: HEAD 1 = H on C2, TAIL 4 = H on C3 (the stereocentre)
const PM6 = join(PKG, "skills", "polymer-builder", "examples", "inputs", "pm6.mol2");   // HEAD 106, TAIL 1
const tmp = tempDir("polymer-builder");

function build(mono, head, tail, n, name, ...extra) {
  const prefix = join(tmp, name);
  const r = run("python3", [BUILD, mono, "--head", String(head), "--tail", String(tail), "--n-monomers", String(n),
                            "--output-prefix", prefix, ...extra]);
  assert(r.code === 0, `build ${name}: exit ${r.code} ${r.err.slice(-300)}`);
  return readMol2(prefix + ".mol2");
}
const byId = (mol) => new Map(mol.atoms.map(a => [a.id, a]));
const junctions = (chain) => {
  const res = new Map(chain.atoms.map(a => [a.id, a.resid]));
  return chain.bonds.filter(b => res.get(b.a) !== res.get(b.b));
};
/** Head-to-tail chain: for each unit, monomer atom id -> chain atom (units keep the monomer's order). */
function units(chain, mono, head, tail, n) {
  const maps = [];
  for (let u = 1; u <= n; u++) {
    const kept = mono.atoms.filter(a => !((u > 1 && a.id === head) || (u < n && a.id === tail)));
    const here = chain.atoms.filter(a => a.resid === u);
    assert(kept.length === here.length, `unit ${u}: ${here.length} atoms, ${kept.length} expected`);
    maps.push(new Map(kept.map((a, k) => [a.id, here[k]])));
  }
  return maps;
}
const neighbours = (mol, id) => mol.bonds.filter(b => b.a === id || b.b === id).map(b => (b.a === id ? b.b : b.a));

try {
  check("polymer-builder-1", "c5ad: every angle at a junction atom equals the monomer's angle with the removed H", () => {
    const mono = readMol2(PS), m = byId(mono), n = 4;
    const maps = units(build(PS, 1, 4, n, "ps_iso"), mono, 1, 4, n);
    let worst = 0;
    for (let u = 0; u < n - 1; u++) {
      const B = maps[u].get(3), C = maps[u + 1].get(2);
      for (const k of neighbours(mono, 3).filter(k => k !== 4)) {
        worst = Math.max(worst, Math.abs(angle(maps[u].get(k), B, C) - angle(m.get(k), m.get(3), m.get(4))));
      }
      for (const k of neighbours(mono, 2).filter(k => k !== 1)) {
        worst = Math.max(worst, Math.abs(angle(maps[u + 1].get(k), C, B) - angle(m.get(k), m.get(2), m.get(1))));
      }
    }
    assert(worst < 0.5, `largest junction angle error ${worst.toFixed(1)} degrees`);
  });
  check("polymer-builder-2", "be85: with --regio alt and random every junction bond has the set length", () => {
    for (const regio of ["alt", "random"]) {
      const chain = build(PS, 1, 4, 6, `ps_${regio}`, "--regio", regio, "--bond-length", "1.54");
      const pos = byId(chain);
      for (const b of junctions(chain)) {
        const d = dist(pos.get(b.a), pos.get(b.b));
        assert(Math.abs(d - 1.54) < 0.002, `${regio}: junction ${b.a}-${b.b} is ${d.toFixed(2)} A`);
      }
    }
  });
  check("polymer-builder-3", "a9ee: at sp3 junctions iso keeps the stereocentres alike and syn alternates them", () => {
    const mono = readMol2(PS), n = 4;
    const signs = (tacticity) => {
      const maps = units(build(PS, 1, 4, n, `ps_${tacticity}`, "--tacticity", tacticity), mono, 1, 4, n);
      return maps.map((mp, u) => {
        const across = u < n - 1 ? maps[u + 1].get(2) : mp.get(4);
        return volume(mp.get(3), mp.get(2), across, mp.get(5)) > 0 ? "+" : "-";
      }).join("");
    };
    const iso = signs("iso"), syn = signs("syn");
    assert(new Set(iso).size === 1, `iso gives ${iso}`);
    assert([...syn].every((s, k) => k === 0 || s !== syn[k - 1]), `syn gives ${syn}`);
  });
  check("polymer-builder-4", "11b9: the example monomer has no amide bond label between aromatic carbons", () => {
    const mono = readMol2(PM6), t = byId(mono);
    const bad = mono.bonds.filter(b => b.order === "am" && t.get(b.a).type === "C.ar" && t.get(b.b).type === "C.ar");
    assert(bad.length === 0, `${bad.length} 'am' bonds between C.ar atoms`);
  });
  check("polymer-builder-5", "fc92: an element in exact case (Hg) is not read as hydrogen", () => {
    const hg = join(tmp, "hg.mol2");
    writeFileSync(hg, ["@<TRIPOS>MOLECULE", "hg", " 7 6 0 0 0", "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
      "1 C1 0.000 0.000 0.000 C.3 1 MOL", "2 Hg1 0.000 2.100 0.000 Hg 1 MOL", "3 H1 -0.900 -0.500 0.000 H 1 MOL",
      "4 C2 1.540 0.000 0.000 C.3 1 MOL", "5 H2 2.000 -0.900 0.300 H 1 MOL", "6 H3 2.000 0.500 0.800 H 1 MOL",
      "7 H4 2.000 0.400 -0.900 H 1 MOL", "@<TRIPOS>BOND", "1 1 2 1", "2 1 3 1", "3 1 4 1", "4 4 5 1", "5 4 6 1",
      "6 4 7 1", ""].join("\n"));
    const count = build(hg, 1, 5, 2, "hg2").atoms.filter(a => a.type === "Hg").length;
    assert(count === 2, `${count} Hg atoms in the 2-unit chain, 2 expected`);
  });
  check("polymer-builder-6", "dea2: the junction bond is 1.48 A between sp2 carbons and 1.54 A between sp3 carbons", () => {
    for (const [mono, head, tail, want, name] of [[PM6, 106, 1, 1.48, "pm6"], [PS, 1, 4, 1.54, "ps"]]) {
      const chain = build(mono, head, tail, 2, `${name}_default`), pos = byId(chain);
      const [b] = junctions(chain);
      const d = dist(pos.get(b.a), pos.get(b.b));
      assert(Math.abs(d - want) < 0.002, `${name}: ${d.toFixed(3)} A, ${want} expected`);
    }
  });
  check("polymer-builder-7", "cd4f: the --junction-dihedral help says syn alternates the dihedral", () => {
    const help = run("python3", [BUILD, "--help"]).out.replace(/\s+/g, " ");
    const at = help.lastIndexOf("--junction-dihedral JUNCTION_DIHEDRAL");
    assert(at >= 0 && /syn[^.;]*alternately/.test(help.slice(at, at + 600)), help.slice(at, at + 400));
  });
  check("polymer-builder-8", "5115: the --help describes the monomer as a .mol2 file only", () => {
    const help = run("python3", [BUILD, "--help"]).out.replace(/\s+/g, " ");
    assert(/monomer the repeat unit, a \.mol2 file/.test(help) && !help.includes("LAMMPS"), help.slice(0, 300));
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
