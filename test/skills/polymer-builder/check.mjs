// polymer-builder: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture, readMol2, dist, angle, volume, skillDir } from "../lib.mjs";

const BUILD = join(skillDir("polymer-builder"), "scripts", "build_polymer.py");
const PS = fixture("ps.mol2");   // polystyrene unit: HEAD 1 = H on C2, TAIL 4 = H on C3 (the stereocentre)
const PM6 = join(skillDir("polymer-builder"), "examples", "inputs", "pm6.mol2");   // HEAD 106, TAIL 1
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
const Z = { H: 1, C: 6, N: 7, O: 8, F: 9, S: 16, Cl: 17 };
const element = (atom) => atom.type.split(".")[0];
const vec = (p, q) => [q.x - p.x, q.y - p.y, q.z - p.z];
const crossv = (u, v) => [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
const dotv = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
/** Dihedral a-b-c-d in degrees, IUPAC sign (positive: clockwise looking from b to c), as RDKit measures it. */
function dihedral(a, b, c, d) {
  const b1 = vec(a, b), b2 = vec(b, c), b3 = vec(c, d);
  return Math.atan2(Math.sqrt(dotv(b2, b2)) * dotv(b1, crossv(b2, b3)), dotv(crossv(b1, b2), crossv(b2, b3))) * 180 / Math.PI;
}
const wrap = (x) => ((x % 360) + 540) % 360 - 180;
/** A or D of a junction atom: its neighbour (not skip) on a shortest path to goal; then highest Z, then lowest id. */
function backboneRef(mono, id, skip, goal) {
  const m = byId(mono), dist = new Map([[goal, 0]]), queue = [goal];
  while (queue.length) {
    const x = queue.shift();
    for (const y of neighbours(mono, x)) {
      if (!dist.has(y) && y !== id && y !== skip) { dist.set(y, dist.get(x) + 1); queue.push(y); }
    }
  }
  const near = neighbours(mono, id).filter(k => k !== skip && dist.has(k));
  near.sort((p, q) => dist.get(p) - dist.get(q) || Z[element(m.get(q))] - Z[element(m.get(p))] || p - q);
  return near[0];
}
/** The monomer with its atom ids reversed (atom k becomes atom n + 1 - k). */
function reversedCopy(src, dst) {
  const mono = readMol2(src), n = mono.atoms.length, rid = (k) => n + 1 - k;
  const atoms = [...mono.atoms].sort((p, q) => rid(p.id) - rid(q.id))
    .map(a => `${rid(a.id)} ${a.name} ${a.x} ${a.y} ${a.z} ${a.type} 1 MOL ${a.q ?? 0}`);
  const bonds = mono.bonds.map((b, k) => `${k + 1} ${rid(b.a)} ${rid(b.b)} ${b.order}`);
  writeFileSync(dst, ["@<TRIPOS>MOLECULE", "reversed", ` ${n} ${bonds.length} 0 0 0`, "SMALL", "USER_CHARGES", "",
    "@<TRIPOS>ATOM", ...atoms, "@<TRIPOS>BOND", ...bonds, ""].join("\n"));
  return dst;
}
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
  check("polymer-builder-7", "1d94: --tacticity mirrors units only where the backbone has stereocentres; elsewhere a NOTE and the same chain as iso", () => {
    const ps = buildLog(PS, 1, 4, 3, "ps_stereo", "--tacticity", "syn");
    assert(ps.code === 0 && /^# backbone stereocentres: atom 3: --tacticity applies$/m.test(ps.out) && /^# tacticity: mirrored units 2$/m.test(ps.out), ps.out.slice(0, 1500));
    // ethane, the repeat unit of polyethylene: HEAD 5 (H on C1), TAIL 6 (H on C2)
    const pe = join(tmp, "pe.mol2");
    writeFileSync(pe, ["@<TRIPOS>MOLECULE", "pe", " 8 7 0 0 0", "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
      "1 C1 0.000 0.000 0.000 C.3 1 MOL", "2 C2 1.540 0.000 0.000 C.3 1 MOL", "3 H3 -0.363 1.028 0.000 H 1 MOL",
      "4 H4 -0.363 -0.513 0.889 H 1 MOL", "5 H5 -0.363 -0.513 -0.889 H 1 MOL", "6 H6 1.903 1.028 0.000 H 1 MOL",
      "7 H7 1.903 -0.513 0.889 H 1 MOL", "8 H8 1.903 -0.513 -0.889 H 1 MOL", "@<TRIPOS>BOND", "1 1 2 1", "2 1 3 1",
      "3 1 4 1", "4 1 5 1", "5 2 6 1", "6 2 7 1", "7 2 8 1", ""].join("\n"));
    for (const [mono, head, tail, name] of [[pe, 5, 6, "pe"], [PM6, 106, 1, "pm6"]]) {
      const syn = buildLog(mono, head, tail, 3, `${name}_syn`, "--tacticity", "syn"), iso = buildLog(mono, head, tail, 3, `${name}_iso`);
      assert(syn.code === 0 && /^# backbone stereocentres: none/m.test(syn.out) && /^# NOTE: --tacticity syn has no effect/m.test(syn.out), `${name}: ${syn.out.slice(0, 1200)}`);
      assert(readFileSync(syn.prefix + ".mol2", "utf8") === readFileSync(iso.prefix + ".mol2", "utf8"), `${name}: syn and iso chains differ`);
    }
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
    assert(syn.code === 0 && /# polymer type: SATURATED/.test(syn.out), syn.out.slice(-300));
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
  check("polymer-builder-10", "cfb5, 215f, bbff: the FUSED and CLASH pairs are listed closest first, each with the monomer atom and the unit of both atoms; FUSED pairs from 0.9 A up are listed", () => {
    const pm6 = readMol2(PM6);
    const r = buildLog(PM6, 106, 1, 3, "pm6_pairs", "--print-all-overlaps");
    assert(r.code === 0 && /^# WARNING: close contacts: \d+ FUSED/m.test(r.out), r.out.slice(-400));
    const chain = readMol2(r.prefix + ".mol2"), pos = byId(chain), maps = units(chain, pm6, 106, 1, 3);
    for (const kind of ["FUSED", "CLASH"]) {
      const lines = [...r.out.matchAll(new RegExp(`^ {4}${kind} (\\d+)-(\\d+): ([\\d.]+) Å \\(.*?\\)  monomer atom (\\d+) \\(\\S+\\) of unit (\\d+), monomer atom (\\d+) \\(\\S+\\) of unit (\\d+)$`, "gm"))];
      assert(lines.length > 1, `${kind}: ${lines.length} lines`);
      for (const [k, [, ia, ib, d, ma, ua, mb, ub]] of lines.entries()) {
        assert(maps[ua - 1].get(+ma).id === +ia && maps[ub - 1].get(+mb).id === +ib, `${kind} pair ${ia}-${ib} named wrong`);
        assert(Math.abs(dist(pos.get(+ia), pos.get(+ib)) - d) < 0.002, `${kind} pair ${ia}-${ib}: ${d} A listed`);
        assert(k === 0 || +d >= +lines[k - 1][3], `${kind} pair ${ia}-${ib} listed after a farther one`);
      }
      if (kind === "FUSED") assert(lines.some(l => +l[3] >= 0.9), "no FUSED pair from 0.9 A up");
    }
  });
  check("polymer-builder-11", "7198, 6bc2: the FUSED count equals a count over all pairs with the same rule, and every junction defaults to 180 degrees", () => {
    const r = buildLog(PM6, 106, 1, 5, "pm6_5mer");
    const got = +(r.out.match(/# WARNING: close contacts: (\d+) FUSED/) || [0, 0])[1];
    const chain = readMol2(r.prefix + ".mol2"), at = chain.atoms;
    const RC = { H: 0.31, C: 0.76, N: 0.71, O: 0.66, F: 0.57, S: 1.05 };
    const near = new Set();
    const adj = new Map(at.map(a => [a.id, new Set()]));
    for (const b of chain.bonds) { adj.get(b.a).add(b.b); adj.get(b.b).add(b.a); }
    for (const [a, ns] of adj) for (const b of ns) { near.add(`${a}-${b}`); for (const c of adj.get(b)) near.add(`${a}-${c}`); }
    let all = 0;
    for (let i = 0; i < at.length; i++) for (let j = i + 1; j < at.length; j++) {
      if (near.has(`${at[i].id}-${at[j].id}`)) continue;
      if (dist(at[i], at[j]) < 1.15 * (RC[element(at[i])] + RC[element(at[j])])) all++;
    }
    assert(got === all && all > 0, `log counts ${got} FUSED pairs, all pairs give ${all}`);
    for (const [mono, head, tail, name] of [[PS, 1, 4, "ps_default"], [PM6, 106, 1, "pm6_default"]]) {
      const d = buildLog(mono, head, tail, 3, name);
      assert(/^# building: 3-mer; junction torsion=180°, pattern same/m.test(d.out), `${name}: ${d.out.slice(0, 800)}`);
    }
  });
  check("polymer-builder-12", "7a7d: the --seed help names --tacticity atac and --regio random", () => {
    const help = run("python3", [BUILD, "--help"]).out.replace(/\s+/g, " ");
    assert(/--seed SEED random seed for --torsion-pattern random, --tacticity atac and --regio random/.test(help), help.slice(help.lastIndexOf("--seed"), help.lastIndexOf("--seed") + 140));
  });
  check("polymer-builder-13", "0b77, 6bc2: the --torsion help names the ring S (0 = syn, 180 = anti) and --torsion-pattern random the + 180", () => {
    const help = run("python3", [BUILD, "--help"]).out.replace(/\s+/g, " ");
    assert(/--torsion TORSION, --junction-dihedral TORSION/.test(help) && /0 = syn, 180 = anti/.test(help) &&
           /random = each junction at --torsion or --torsion \+ 180 at random \(both junction atoms sp2 only\)/.test(help), help.slice(help.indexOf("--torsion"), help.indexOf("--torsion") + 700));
  });
  check("polymer-builder-14", "38e9: the log names the junction dihedral and claims no aligned, coplanar or trans junction", () => {
    for (const [mono, head, tail, name, want] of [[PM6, 106, 1, "pm6_log", ""], [PS, 1, 4, "ps_log", ", tacticity iso"]]) {
      const r = buildLog(mono, head, tail, 2, name);
      assert(r.code === 0 && new RegExp(`^# building: 2-mer; junction torsion=180°, pattern same${want}$`, "m").test(r.out), r.out.slice(0, 900));
      const claim = r.out.split("\n").find(line => /aligned|coplanar|trans\b/.test(line));
      assert(!claim, `${name}: ${claim}`);
    }
  });
  check("polymer-builder-15", "6648: every junction torsion A-B-C-D equals --torsion (IUPAC sign; --junction-dihedral the same), 180 by default", () => {
    const pm6 = readMol2(PM6), ps = readMol2(PS);
    const cases = [[pm6, PM6, 106, 98, 1, 2, 3, 35, ["--junction-dihedral", "35"]],
                   [pm6, PM6, 106, 98, 1, 2, 3, -60, ["--junction-dihedral", "-60"]],
                   [pm6, PM6, 106, 98, 1, 2, 3, 0, ["--torsion", "0"]],
                   [pm6, PM6, 106, 98, 1, 2, 3, 180, []],
                   [ps, PS, 1, 2, 4, 3, 4, 180, []]];
    for (const [mono, path, head, hp, tail, tp, n, want, extra] of cases) {
      const maps = units(build(path, head, tail, n, `dih_${want}_${n}`, ...extra), mono, head, tail, n);
      const a = backboneRef(mono, tp, tail, hp), d = backboneRef(mono, hp, head, tp);
      for (let u = 0; u < n - 1; u++) {
        const got = dihedral(maps[u].get(a), maps[u].get(tp), maps[u + 1].get(hp), maps[u + 1].get(d));
        assert(Math.abs(wrap(got - want)) < 0.5, `junction ${u + 1}: ${got.toFixed(1)} degrees, ${want} wanted`);
      }
    }
  });
  check("polymer-builder-16", "7004: the same monomer with other atom ids gives the same chain; the dihedral runs over the ring S of each side", () => {
    const pm6 = readMol2(PM6), n = 3, rev = reversedCopy(PM6, join(tmp, "pm6_reversed.mol2")), back = readMol2(rev);
    const r = buildLog(PM6, 106, 1, n, "pm6_ids", "--junction-dihedral", "35");
    const s = buildLog(rev, 159 - 106, 159 - 1, n, "pm6_ids_reversed", "--junction-dihedral", "35");
    assert(r.code === 0 && s.code === 0, s.out.slice(-300));
    assert(/# junction torsion A-B-C-D: A and D are atom \d+ \(S\) at the HEAD parent and atom \d+ \(S\) at the TAIL parent/.test(r.out), r.out.slice(0, 1200));
    const ma = units(readMol2(r.prefix + ".mol2"), pm6, 106, 1, n), mb = units(readMol2(s.prefix + ".mol2"), back, 53, 158, n);
    let worst = 0;
    for (let u = 0; u < n; u++) for (const [id, atom] of ma[u]) worst = Math.max(worst, dist(atom, mb[u].get(159 - id)));
    assert(worst < 0.002, `atoms differ by up to ${worst.toFixed(3)} A between the two numberings`);
  });
  check("polymer-builder-17", "6bc2: --torsion-pattern random puts each junction at --torsion or + 180, as the log lists; an sp3 junction refuses it", () => {
    const pm6 = readMol2(PM6), n = 8;
    const r = buildLog(PM6, 106, 1, n, "pm6_random", "--torsion-pattern", "random", "--seed", "3");
    const listed = ((r.out.match(/^# torsions: (.*) \(degrees, junction 1 to N-1\)$/m) || [])[1] || "").split(", ").map(Number);
    assert(r.code === 0 && listed.length === n - 1, r.out.slice(0, 1500));
    const maps = units(readMol2(r.prefix + ".mol2"), pm6, 106, 1, n), a = backboneRef(pm6, 2, 1, 98), d = backboneRef(pm6, 98, 106, 2);
    for (let u = 0; u < n - 1; u++) {
      const got = dihedral(maps[u].get(a), maps[u].get(2), maps[u + 1].get(98), maps[u + 1].get(d));
      assert(Math.abs(wrap(got - listed[u])) < 0.5 && [0, 180].includes(Math.abs(listed[u])), `junction ${u + 1}: ${got.toFixed(1)}, listed ${listed[u]}`);
    }
    assert(new Set(listed.map(Math.abs)).size === 2, `only ${listed.join(", ")}`);
    const ps = buildLog(PS, 1, 4, 3, "ps_random", "--torsion-pattern", "random");
    assert(ps.code === 1 && /ERROR: --torsion-pattern random needs both junction atoms sp2/.test(ps.out), ps.out.slice(-300));
  });
  check("polymer-builder-18", "c31d: lib/check_contacts.py takes the element from the atom name when the type is none: two H 1.0 A apart with LigParGen-style types are a CLASH, not FUSED", () => {
    const m = join(tmp, "ligtypes.mol2");
    writeFileSync(m, ["@<TRIPOS>MOLECULE", "m", " 4 2 0 0 0", "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
      "1 C1 0.000 0.000 0.000 TOL_C1 1 MOL", "2 H1 1.090 0.000 0.000 TOL_H1 1 MOL", "3 C2 5.000 0.000 0.000 TOL_C1 1 MOL",
      "4 H2 1.090 1.000 0.000 TOL_H1 1 MOL", "@<TRIPOS>BOND", "1 1 2 1", "2 3 4 1", ""].join("\n"));
    const r = run("python3", ["-B", join(PKG, "lib", "check_contacts.py"), m, "--json"]);
    const j = JSON.parse(r.out);
    assert(j.fused.length === 0 && j.clashes.some(c => c.ela === "H" && c.elb === "H"), r.out.slice(0, 400));
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
