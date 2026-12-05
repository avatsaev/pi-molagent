// gaussian-scan: one check per fixed problem of its script (the problem id is in each description), and one guard of
// the user's decision on %mem/%nprocshared (the user's, else the starting file's); counterpoise and Guess=Fragment
// sources, a geom=connect route and a periodic input are made up here too.
// Fixture: test/skills/fixtures/dihedral-fit-pipeline/dme.mol2, written here as xyz files, Gaussian inputs and logs.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture, readMol2, skillDir } from "../lib.mjs";

const S = join(skillDir("gaussian-scan"), "scripts", "scan_workflow.py");
const tmp = tempDir("gaussian-scan");
const m = readMol2(join(fixture("dihedral-fit-pipeline"), "dme.mol2"));
const Z = { H: 1, C: 6, O: 8 };
const xyz = join(tmp, "dme.xyz");
writeFileSync(xyz, `${m.atoms.length}\nDME\n` + m.atoms.map((a) => `${a.type} ${a.x} ${a.y} ${a.z}`).join("\n") + "\n");
writeFileSync(join(tmp, "dimer.xyz"), `${2 * m.atoms.length}\nDME dimer\n` + [0, 5].map((dx) => m.atoms.map((a) =>
  `${a.type} ${(a.x + dx).toFixed(6)} ${a.y.toFixed(6)} ${a.z.toFixed(6)}`).join("\n")).join("\n") + "\n");
const coords = (labels) => m.atoms.map((a, k) => `${(labels[k + 1] || a.type).padEnd(10)} ${a.x.toFixed(8)} ${a.y.toFixed(8)} ${a.z.toFixed(8)}`).join("\n");
const com = (name, route, after = "", link0 = "%chk=d.chk\n%mem=8GB\n%nprocshared=8\n", labels = {}) =>
  writeFileSync(join(tmp, name), `${link0}${route}\n\ndme\n\n0 1\n${coords(labels)}\n\n${after ? after + "\n\n" : ""}`);
const orient = () => ["                          Input orientation:", " " + "-".repeat(69), " Center     Atomic      Atomic             Coordinates (Angstroms)",
  " Number     Number       Type             X           Y           Z", " " + "-".repeat(69),
  ...m.atoms.map((a, k) => `      ${k + 1}          ${Z[a.type]}           0        ${a.x.toFixed(6)}    ${a.y.toFixed(6)}    ${a.z.toFixed(6)}`), " " + "-".repeat(69)];
const log = (name, routeLines, tail = []) => writeFileSync(join(tmp, name), [" Entering Gaussian System, Link 0=g16", " %chk=w.chk", " %mem=12GB",
  " %nprocshared=6", " " + "-".repeat(40), ...routeLines.map((l) => " " + l), " " + "-".repeat(40), " Charge =  0 Multiplicity = 1", ...orient(),
  " SCF Done:  E(RB3LYP) =  -232.123456789     A.U. after   12 cycles", ...tail, " Normal termination of Gaussian 16", ""].join("\n"));
const scan = (args, input = xyz) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", "--input", input, "--scan-mode", "relaxed",
  "--coord", "D:1,2,5,6:36:10.0", ...args]);
const ext = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", "--input", "dimer.xyz", "--scan-mode", "external-rigid",
  "--fragment-fixed", "A:1-16", "--fragment-moving", "B:17-32", "--steps", "2", "--method", "B3LYP", "--basis", "6-31G(d)", ...args]);
const MB = ["--method", "B3LYP", "--basis", "6-31G(d)"];
const R = ["--mem", "8GB", "--nprocshared", "8"];
const last = (r) => (r.err.trim().split("\n").pop() || r.out.trim().split("\n").pop() || "");
const lines = (f) => readFileSync(join(tmp, f), "utf8").split("\n");
const routeOf = (f) => lines(f).find((l) => l.startsWith("#")) || "";

try {
  check("gaussian-scan-1", "b6f9: --write with no --mem/--nprocshared and none in the input (an xyz) stops and names them; with them each input carries the user's values", () => {
    const r = scan([...MB, "--write"]);
    assert(r.code === 1 && /%mem\/%nprocshared: give --mem and --nprocshared|--write needs --mem and --nprocshared/.test(r.err), `no resources: exit ${r.code} ${last(r)}`);
    const r2 = scan([...MB, "--mem", "12GB", "--nprocshared", "6", "--write"]);
    assert(r2.code === 0, `exit ${r2.code} ${last(r2)}`);
    const c = readFileSync(join(tmp, "dme_relaxed_relaxed_scan.com"), "utf8");
    assert(/^%mem=12GB$/m.test(c) && /^%nprocshared=6$/m.test(c), c.split("\n").slice(0, 3).join(" | "));
    const dry = scan(MB);
    assert(dry.code === 0 && /Dry run: no files written/.test(dry.out), `a dry run needs no resources: exit ${dry.code}`);
  });
  check("gaussian-scan-2", "26a8: a log with a Freq step route and an archive line starting with '#' gives the job's own route ('#p opt freq b3lyp/6-31g(d)'), not the Freq step's or the archive text", () => {
    log("of.log", ["#p opt freq b3lyp/6-31g(d)"], ["    Optimization completed.", " " + "-".repeat(40), " #P Geom=AllCheck Guess=TCheck SCRF=Check GenChk RB3LYP/6-31G(d) Freq",
      " " + "-".repeat(40), " 1\\1\\GINC-NODE1\\Freq\\RB3LYP\\6-31G(d)\\C2H6O\\USER\\01-Dec-2026\\0\\\\",
      " #P Geom=AllCheck Guess=TCheck SCRF=Check GenChk RB3LYP/6-31G(d) Freq\\\\dm", " e\\\\0,1\\C,0.,0.,0.\\\\@"]);
    const r = scan(["--output-prefix", "of", ...R, "--write"], "of.log");
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    assert(routeOf("of_relaxed_scan.com") === "#P b3lyp/6-31g(d) Opt=ModRedundant NoSymm", `route: ${routeOf("of_relaxed_scan.com").slice(0, 160)}`);
  });
  check("gaussian-scan-3", "53d4: a log route Gaussian cut at 70 characters inside a word ('iop(3/107=0289700000,3/108=02897' + '00000)') is joined without a space", () => {
    const route = "#p opt=modredundant wb97xd/6-31g(d,p) iop(3/107=0289700000,3/108=0289700000) nosymm int=ultrafine";
    log("wrap.log", [route.slice(0, 70), route.slice(70)]);
    const r = scan(["--output-prefix", "wrap", ...R, "--write"], "wrap.log");
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    assert(routeOf("wrap_relaxed_scan.com") === "#P wb97xd/6-31g(d,p) iop(3/107=0289700000,3/108=0289700000) nosymm int=ultrafine Opt=ModRedundant",
      `route: ${routeOf("wrap_relaxed_scan.com")}`);
  });
  check("gaussian-scan-4", "3651: an isotope label of a .com, H(Iso=2), is written as written, not as the atom 'D' Gaussian does not read", () => {
    com("iso.com", "#p opt b3lyp/6-31g(d)", "", undefined, { 3: "H(Iso=2)" });
    const r = scan(["--output-prefix", "iso", ...R, "--write"], "iso.com");
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const atomLines = lines("iso_relaxed_scan.com").filter((l) => /^\S+\s+-?\d+\.\d{8}\s/.test(l));
    assert(atomLines.length === 16 && atomLines[2].startsWith("H(Iso=2) ") && !atomLines.some((l) => l.startsWith("D ")), `atom 3: ${atomLines[2]}`);
  });
  check("gaussian-scan-5", "174a: a missing --input says the file was not found", () => {
    const r = scan(MB, "none.xyz");
    assert(r.code === 1 && /^ERROR: input file not found: none\.xyz$/m.test(r.err), `exit ${r.code} ${last(r)}`);
  });
  check("gaussian-scan-6", "fa6e: --direction-atoms 0,17 stops (atoms are 1..N) instead of taking atom 0 as the last atom", () => {
    const r = ext(["--direction", "atom-pair", "--direction-atoms", "0,17"]);
    assert(r.code === 1 && /--direction-atoms 0,17: both atoms must be within 1\.\.32/.test(r.err) && !/Traceback/.test(r.err), `exit ${r.code} ${last(r)}`);
  });
  check("gaussian-scan-7", "f5de: a route 'mp2(full)/6-31g(d)' has a method/basis word: kept without --method, replaced by --method/--basis", () => {
    com("mp2.com", "#p opt mp2(full)/6-31g(d)");
    const r = scan(["--output-prefix", "mp2", ...R, "--write"], "mp2.com");
    assert(r.code === 0 && routeOf("mp2_relaxed_scan.com") === "#P mp2(full)/6-31g(d) Opt=ModRedundant NoSymm", `exit ${r.code} ${last(r)}`);
    const r2 = scan(["--output-prefix", "mp2b", ...MB, ...R, "--write"], "mp2.com");
    assert(r2.code === 0 && routeOf("mp2b_relaxed_scan.com") === "#P B3LYP/6-31G(d) Opt=ModRedundant NoSymm", `exit ${r2.code} ${last(r2)}`);
  });
  check("gaussian-scan-8", "21aa: an external scan's Next steps name gaussian-scan-analysis, not the missing 4-4_scan_analysis.py", () => {
    const r = ext([]);
    assert(r.code === 0 && /gaussian-scan-analysis \(scan_analysis\.py --manifest\)/.test(r.out) && !/4-4_scan_analysis/.test(r.out), `exit ${r.code} ${last(r)}`);
  });
  check("gaussian-scan-9", "f667: a source's SCRF=Read block 'eps=4.0 / epsinf=1.9' goes whole after the scan line", () => {
    com("scrf.com", "#p opt b3lyp/6-31g(d) scrf=(iefpcm,read)", "eps=4.0\nepsinf=1.9");
    const r = scan(["--output-prefix", "scrf", ...R, "--write"], "scrf.com");
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const t = readFileSync(join(tmp, "scrf_relaxed_scan.com"), "utf8");
    assert(/\n\nD 1 2 5 6 S 36 10\.0\n\neps=4\.0\nepsinf=1\.9\n\n$/.test(t), `after the atoms: ${JSON.stringify(t.slice(-60))}`);
  });
  check("gaussian-scan-10", "1b42: the scan line of a Gen input comes before the basis block (Gaussian reads the ModRedundant input first)", () => {
    com("gen.com", "#p opt b3lyp/gen", "C O 0\n6-31G(d)\n****\nH 0\n6-31G\n****");
    const r = scan(["--output-prefix", "gen", ...R, "--write"], "gen.com");
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const L = lines("gen_relaxed_scan.com");
    const s = L.indexOf("D 1 2 5 6 S 36 10.0"), b = L.indexOf("C O 0");
    assert(s > 0 && b > s && L[s + 1] === "", `scan line at ${s}, basis at ${b}`);
  });
  check("gaussian-scan-11", "guard of the user's decision (%mem/%nprocshared): no --mem/--nprocshared, a .com with %mem=20GB and %nprocshared=10: the inputs carry those", () => {
    com("res.com", "#p opt b3lyp/6-31g(d)", "", "%chk=r.chk\n%mem=20GB\n%nprocshared=10\n");
    const r = scan(["--output-prefix", "res", "--write"], "res.com");
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const c = readFileSync(join(tmp, "res_relaxed_scan.com"), "utf8");
    assert(/^%mem=20GB$/m.test(c) && /^%nprocshared=10$/m.test(c), c.split("\n").slice(0, 3).join(" | "));
  });
  check("gaussian-scan-12", "2127: a .com with its own ModRedundant block ('B 1 2 F', 'D 2 5 6 9 S 36 10.0') between a connectivity block and a Gen basis gives an input without it (connectivity, the scan line, the basis) and a note naming both lines", () => {
    const conn = m.atoms.map((a, k) => `${k + 1}`).join("\n");
    com("mr.com", "#p opt=modredundant b3lyp/gen geom=connectivity", `${conn}\n\nB 1 2 F\nD 2 5 6 9 S 36 10.0\n\nC O 0\n6-31G(d)\n****\nH 0\n6-31G\n****`);
    const r = scan(["--output-prefix", "mr", ...R, "--write"], "mr.com");
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const t = readFileSync(join(tmp, "mr_relaxed_scan.com"), "utf8");
    assert(!/^B 1 2 F$/m.test(t) && !/^D 2 5 6 9 S/m.test(t), `the source's lines are still there: ${JSON.stringify(t.slice(-160))}`);
    assert(/\n15\n16\n\nD 1 2 5 6 S 36 10\.0\n\nC O 0\n6-31G\(d\)\n\*\*\*\*\nH 0\n6-31G\n\*\*\*\*\n\n$/.test(t) && routeOf("mr_relaxed_scan.com") === "#P b3lyp/gen geom=connectivity Opt=ModRedundant NoSymm",
      `after the atoms: ${JSON.stringify(t.slice(-120))}; route ${routeOf("mr_relaxed_scan.com")}`);
    assert(/mr\.com: left out its own ModRedundant lines \(Gaussian would read them, not the scan lines\): B 1 2 F; D 2 5 6 9 S 36 10\.0$/m.test(r.out), "no note naming the lines");
  });
  check("gaussian-scan-13", "3bca: a .com holding a second job after --Link1-- gives inputs of the first job only (no --Link1--, no freq route) and a note naming the line", () => {
    com("l1.com", "#p opt b3lyp/6-31g(d)", "--Link1--\n%chk=d.chk\n#p freq b3lyp/6-31g(d) geom=allcheck guess=read");
    const r = scan(["--output-prefix", "l1", ...R, "--write"], "l1.com");
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const t = readFileSync(join(tmp, "l1_relaxed_scan.com"), "utf8");
    assert(!/link1/i.test(t) && !/freq/i.test(t) && /\n\nD 1 2 5 6 S 36 10\.0\n\n$/.test(t), `after the atoms: ${JSON.stringify(t.slice(-120))}`);
    assert(/l1\.com: left out everything from line 26 \('--Link1--', a second job\) on\.$/m.test(r.out), "no note naming the --Link1-- line");
  });
  check("gaussian-scan-14", "0692: a counterpoise .com (counterpoise=2, charge line '0 1 1 2 -1 2', atoms labelled (Fragment=1) and (Fragment=2)) gives every external-rigid point counterpoise=2, the whole charge line and the labels", () => {
    const frag = [0, 5].flatMap((dx, f) => m.atoms.map((a) => `${a.type}(Fragment=${f + 1}) ${(a.x + dx).toFixed(6)} ${a.y.toFixed(6)} ${a.z.toFixed(6)}`));
    writeFileSync(join(tmp, "cp.com"), `%chk=c.chk\n%mem=8GB\n%nprocshared=8\n#p b3lyp/6-31g(d) counterpoise=2\n\ncp\n\n0 1 1 2 -1 2\n${frag.join("\n")}\n\n`);
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", "--input", "cp.com", "--scan-mode", "external-rigid", "--fragment-fixed", "A:1-16",
      "--fragment-moving", "B:17-32", "--confirm-fragments", "--steps", "2", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    for (const k of ["0000", "0001"]) {
      const f = `cp_external-rigid_scan_${k}.com`, L = lines(f), i = L.indexOf("0 1 1 2 -1 2");
      assert(routeOf(f) === "#P b3lyp/6-31g(d) counterpoise=2 SP" && i > 0 && L[i + 1].startsWith(`${m.atoms[0].type}(Fragment=1) `) &&
        L[i + 17].startsWith(`${m.atoms[0].type}(Fragment=2) `), `${f}: route ${routeOf(f)}; charge line at ${i}: ${L.slice(i - 1, i + 2).join(" | ")}`);
    }
  });
  check("gaussian-scan-15", "f39f: a counterpoise .com whose fragments are numbers after the coordinates ('C x y z 1') stops with one ERROR line naming the line and the label form C(Fragment=1), and writes no input", () => {
    const col = [0, 5].flatMap((dx, f) => m.atoms.map((a) => `${a.type} ${(a.x + dx).toFixed(6)} ${a.y.toFixed(6)} ${a.z.toFixed(6)} ${f + 1}`));
    writeFileSync(join(tmp, "col.com"), `%chk=c.chk\n%mem=8GB\n%nprocshared=8\n#p b3lyp/6-31g(d) counterpoise=2\n\ncol\n\n0 1 0 1 0 1\n${col.join("\n")}\n\n`);
    const r = scan(["--output-prefix", "col", "--write"], "col.com");
    assert(r.code === 1 && /^ERROR: col\.com: a counterpoise job with the fragment numbers after the coordinates \('\S+ \S+ \S+ \S+ 1'\): give each atom its fragment in the label, e\.g\. C\(Fragment=1\), and run again\.$/.test(r.err.trim()) &&
      !existsSync(join(tmp, "col_relaxed_scan.com")), `exit ${r.code} ${last(r)}`);
  });
  check("gaussian-scan-16", "1e61: a counterpoise log as --input, and an .xyz with a counterpoise template, stop with one ERROR line (a counterpoise job needs atoms that name their fragment, C(Fragment=1)) and write no input", () => {
    log("cp.log", ["#p b3lyp/6-31g(d) counterpoise=2"]);
    const r = scan(["--output-prefix", "cpl", ...R, "--write"], "cp.log");
    assert(r.code === 1 && r.err.trim().split("\n").length === 1 && /^ERROR: a counterpoise job \(counterpoise=2 in the route of cp\.log\) needs each atom's fragment in its label, e\.g\. C\(Fragment=1\), and the charge line of the system and each fragment; no atom of cp\.log names its fragment/.test(r.err.trim()) &&
      !existsSync(join(tmp, "cpl_relaxed_scan.com")), `log: exit ${r.code} ${last(r)}`);
    com("cptpl.com", "#p b3lyp/6-31g(d) counterpoise=2");
    const r2 = ext(["--template-input", "cptpl.com", "--output-prefix", "cpt", "--confirm-fragments", ...R, "--write"]);
    assert(r2.code === 1 && /^ERROR: a counterpoise job \(counterpoise=2 in the route of cptpl\.com\) needs each atom's fragment in its label.*no atom of dimer\.xyz names its fragment/.test(r2.err.trim()) &&
      !existsSync(join(tmp, "cpt_scan_0000.com")), `template: exit ${r2.code} ${last(r2)}`);
  });
  check("gaussian-scan-17", "f73d: a Guess=Fragment .com (guess=fragment=2, charge line '0 1 1 2 -1 2', atoms labelled (Fragment=k)) gives every external-rigid point guess=fragment=2, the whole charge line and the labels, with a note", () => {
    const frag = [0, 5].flatMap((dx, f) => m.atoms.map((a) => `${a.type}(Fragment=${f + 1}) ${(a.x + dx).toFixed(6)} ${a.y.toFixed(6)} ${a.z.toFixed(6)}`));
    writeFileSync(join(tmp, "gf.com"), `%chk=g.chk\n%mem=8GB\n%nprocshared=8\n#p b3lyp/6-31g(d) guess=fragment=2\n\ngf\n\n0 1 1 2 -1 2\n${frag.join("\n")}\n\n`);
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", "--input", "gf.com", "--scan-mode", "external-rigid", "--fragment-fixed", "A:1-16",
      "--fragment-moving", "B:17-32", "--confirm-fragments", "--steps", "2", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    assert(/^- Guess=Fragment kept: every input has the whole charge line of gf\.com, '0 1 1 2 -1 2' \(the system, then each fragment\), and its atom labels as written\.$/m.test(r.out), "no note naming the charge line");
    for (const k of ["0000", "0001"]) {
      const f = `gf_external-rigid_scan_${k}.com`, L = lines(f), i = L.indexOf("0 1 1 2 -1 2");
      assert(routeOf(f) === "#P b3lyp/6-31g(d) guess=fragment=2 SP" && i > 0 && L[i + 1].startsWith(`${m.atoms[0].type}(Fragment=1) `) &&
        L[i + 17].startsWith(`${m.atoms[0].type}(Fragment=2) `), `${f}: route ${routeOf(f)}; charge line at ${i}: ${L.slice(i - 1, i + 2).join(" | ")}`);
    }
  });
  check("gaussian-scan-18", "b901: a .com whose route has geom=connect (Gaussian's short form of Geom=Connectivity) and the connectivity table keeps both: geom=connect in the route, the table after the atoms, then the scan line", () => {
    const conn = m.atoms.map((a, k) => `${k + 1}`).join("\n");
    com("gc.com", "#p opt b3lyp/6-31g(d) geom=connect", conn);
    const r = scan(["--output-prefix", "gc", ...R, "--write"], "gc.com");
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const t = readFileSync(join(tmp, "gc_relaxed_scan.com"), "utf8");
    assert(routeOf("gc_relaxed_scan.com") === "#P b3lyp/6-31g(d) geom=connect Opt=ModRedundant NoSymm" && t.endsWith(`\n\n${conn}\n\nD 1 2 5 6 S 36 10.0\n\n`),
      `route ${routeOf("gc_relaxed_scan.com")}; after the atoms: ${JSON.stringify(t.slice(-80))}`);
  });
  check("gaussian-scan-19", "8c43: a .com with translation vectors (Tv lines, a periodic system) stops with one ERROR line naming them and writes no input", () => {
    writeFileSync(join(tmp, "tv.com"), `%chk=t.chk\n%mem=8GB\n%nprocshared=8\n#p pbepbe/3-21g opt\n\ntv\n\n0 1\n${coords({})}\nTv 10.0 0.0 0.0\n\n`);
    const r = scan(["--output-prefix", "tv", ...R, "--write"], "tv.com");
    assert(r.code === 1 && /^ERROR: tv\.com has translation vectors \(Tv lines, a periodic system\): the scan inputs would leave them out; gaussian-scan writes the inputs of a molecule\.$/.test(r.err.trim()) &&
      !existsSync(join(tmp, "tv_relaxed_scan.com")), `exit ${r.code} ${last(r)}`);
  });
} finally {
  report();
}
