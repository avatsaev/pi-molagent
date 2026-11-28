// polymer-builder: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, readFileSync, rmSync } from "node:fs";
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
/** A copy of a mol2 whose atom types are bare elements, as structure-convert writes them; without the bonds in drop. */
function bareCopy(src, dst, drop = []) {
  let sec = "";
  const out = readFileSync(src, "utf8").split("\n").filter(line => {
    const p = line.trim().split(/\s+/);
    if (line.startsWith("@<TRIPOS>")) sec = line.trim();
    return !(sec === "@<TRIPOS>BOND" && p.length >= 4 && drop.some(([a, b]) => +p[1] === a && +p[2] === b));
  }).map(line => {
    if (line.startsWith("@<TRIPOS>")) sec = line.trim();
    const p = line.trim().split(/\s+/);
    return sec === "@<TRIPOS>ATOM" && p.length >= 6 ? [...p.slice(0, 5), p[5].split(".")[0], ...p.slice(6)].join(" ") : line;
  });
  writeFileSync(dst, out.join("\n"));
  return dst;
}
function buildLog(mono, head, tail, n, name, ...extra) {
  const prefix = join(tmp, name);
  const r = run("python3", [BUILD, mono, "--head", String(head), "--tail", String(tail), "--n-monomers", String(n),
                            "--output-prefix", prefix, ...extra]);
  return { code: r.code, out: r.out + r.err, prefix };
}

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
  check("polymer-builder-9", "22b1: a monomer with bare element types gets its junction type from its bonds; a bare N junction builds as before; a carbon that fits no rule stops", () => {
    const pm6 = buildLog(bareCopy(PM6, join(tmp, "pm6_bare.mol2")), 106, 1, 2, "pm6_bare");
    assert(pm6.code === 0 && /# polymer type: CONJUGATED/.test(pm6.out), pm6.out.slice(-300));
    const chain = readMol2(pm6.prefix + ".mol2"), pos = byId(chain), [b] = junctions(chain);
    const d = dist(pos.get(b.a), pos.get(b.b));
    assert(Math.abs(d - 1.48) < 0.002, `bare PM6: junction ${d.toFixed(3)} A, 1.48 expected`);
    const ps = readMol2(PS), n = 4, path = bareCopy(PS, join(tmp, "ps_bare.mol2"));
    const syn = buildLog(path, 1, 4, n, "ps_bare_syn", "--tacticity", "syn");
    assert(syn.code === 0 && /# polymer type: VINYL-like/.test(syn.out), syn.out.slice(-300));
    const maps = units(readMol2(syn.prefix + ".mol2"), ps, 1, 4, n);
    const signs = maps.map((mp, u) => volume(mp.get(3), mp.get(2), u < n - 1 ? maps[u + 1].get(2) : mp.get(4), mp.get(5)) > 0 ? "+" : "-").join("");
    assert([...signs].every((s, k) => k === 0 || s !== signs[k - 1]), `bare PS syn gives ${signs}`);
    // aniline as structure-convert writes it from a pdb: HEAD 13 (H on N7), TAIL 10 (H on C4)
    const ani = join(tmp, "aniline_bare.mol2");
    writeFileSync(ani, ["@<TRIPOS>MOLECULE", "aniline", " 14 14 0 0 0", "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
      "1 C1 1.3900 0.0000 0.0000 C 1 MOL", "2 C2 0.6950 1.2038 0.0000 C 1 MOL", "3 C3 -0.6950 1.2038 0.0000 C 1 MOL", "4 C4 -1.3900 0.0000 0.0000 C 1 MOL", "5 C5 -0.6950 -1.2038 0.0000 C 1 MOL", "6 C6 0.6950 -1.2038 0.0000 C 1 MOL", "7 N7 2.7900 0.0000 0.0000 N 1 MOL", "8 H2 1.2350 2.1391 0.0000 H 1 MOL", "9 H3 -1.2350 2.1391 0.0000 H 1 MOL", "10 H4 -2.4700 0.0000 0.0000 H 1 MOL", "11 H5 -1.2350 -2.1391 0.0000 H 1 MOL", "12 H6 1.2350 -2.1391 0.0000 H 1 MOL", "13 H7a 3.2950 0.8747 0.0000 H 1 MOL", "14 H7b 3.2950 -0.8747 0.0000 H 1 MOL", "@<TRIPOS>BOND", "1 1 2 un", "2 2 3 un", "3 3 4 un", "4 4 5 un", "5 5 6 un", "6 6 1 un", "7 1 7 un", "8 2 8 un", "9 3 9 un", "10 4 10 un", "11 5 11 un", "12 6 12 un", "13 7 13 un", "14 7 14 un", ""].join("\n"));
    const n7 = buildLog(ani, 13, 10, 2, "aniline_bare");
    assert(n7.code === 0 && /# polymer type: MIXED \(HEAD other, TAIL sp2\)/.test(n7.out), n7.out.slice(-300));
    const stop = buildLog(bareCopy(PS, join(tmp, "ps_bare_pyramidal.mol2"), [[3, 13]]), 1, 4, 2, "ps_bare_pyramidal");
    assert(stop.code === 1 && /ERROR: cannot tell the hybridization of junction atom 3/.test(stop.out), stop.out.slice(-300));
  });
  check("polymer-builder-10", "cfb5, 215f: the overlapping pairs are listed closest first, each with the monomer atom and the unit of both atoms", () => {
    const pm6 = readMol2(PM6);
    const r = buildLog(PM6, 106, 1, 2, "pm6_dimer_0", "--junction-dihedral", "0", "--bond-length", "1.54");
    const lines = [...r.out.matchAll(/^ {4}(\d+)-(\d+): ([\d.]+) Å {2}monomer atom (\d+) \(\S+\) of unit (\d+), monomer atom (\d+) \(\S+\) of unit (\d+)$/gm)];
    assert(r.code === 0 && /# WARNING: \d+ atom pair/.test(r.out) && lines.length > 1, r.out.slice(-400));
    const chain = readMol2(r.prefix + ".mol2"), pos = byId(chain), maps = units(chain, pm6, 106, 1, 2);
    for (const [k, [, ia, ib, d, ma, ua, mb, ub]] of lines.entries()) {
      assert(maps[ua - 1].get(+ma).id === +ia && maps[ub - 1].get(+mb).id === +ib, `pair ${ia}-${ib} named wrong`);
      assert(Math.abs(dist(pos.get(+ia), pos.get(+ib)) - d) < 0.002, `pair ${ia}-${ib}: ${d} A listed`);
      assert(k === 0 || +d >= +lines[k - 1][3], `pair ${ia}-${ib} listed after a farther one`);
    }
  });
  check("polymer-builder-11", "7198: the grid overlap count equals a count over all pairs, and sp3 junctions default to 180 degrees", () => {
    const r = buildLog(PM6, 106, 1, 5, "pm6_5mer");
    const got = +(r.out.match(/# WARNING: (\d+) atom pair/) || [0, 0])[1];
    const at = readMol2(r.prefix + ".mol2").atoms;
    let all = 0;
    for (let i = 0; i < at.length; i++) for (let j = i + 1; j < at.length; j++) if (dist(at[i], at[j]) < 0.9) all++;
    assert(got === all && all > 0, `log counts ${got} pairs, all pairs give ${all}`);
    const ps = buildLog(PS, 1, 4, 3, "ps_default");
    assert(/^# building: 3-mer; .*dihedral=180°/m.test(ps.out), ps.out.slice(0, 600));
  });
  check("polymer-builder-12", "7a7d: the --seed help names --tacticity atac and --regio random", () => {
    const help = run("python3", [BUILD, "--help"]).out.replace(/\s+/g, " ");
    assert(/--seed SEED random seed for --tacticity atac and --regio random/.test(help), help.slice(help.lastIndexOf("--seed"), help.lastIndexOf("--seed") + 120));
  });
  check("polymer-builder-13", "0b77: the --junction-dihedral help puts syn's + 180 on the first junction and says where a junction ends", () => {
    const help = run("python3", [BUILD, "--help"]).out.replace(/\s+/g, " ");
    const at = help.lastIndexOf("--junction-dihedral JUNCTION_DIHEDRAL");
    const text = help.slice(at, at + 600);
    assert(/syn alternately this value \+ 180 and this value from the first junction/.test(text) &&
           /ends at twice its dihedral as placed plus the target/.test(text), text);
  });
  check("polymer-builder-14", "38e9: the log names the junction dihedral as a target and claims no aligned, coplanar or trans junction", () => {
    for (const [mono, head, tail, name, want] of [[PM6, 106, 1, "pm6_log", "0"], [PS, 1, 4, "ps_log", "180"]]) {
      const r = buildLog(mono, head, tail, 2, name);
      assert(r.code === 0 && new RegExp(`^# building: 2-mer; junction target dihedral=${want}°, then tacticity applied$`, "m").test(r.out), r.out.slice(0, 900));
      const claim = r.out.split("\n").find(line => /aligned|coplanar|trans\b/.test(line));
      assert(!claim, `${name}: ${claim}`);
    }
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
