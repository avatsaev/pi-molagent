// gaussian-scan: one check per fixed problem of its script (the problem id is in each description), and one guard of
// the user's decision on %mem/%nprocshared (the user's, else the starting file's).
// Fixture: test/skills/fixtures/dihedral-fit-pipeline/dme.mol2, written here as xyz files, Gaussian inputs and logs.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture, readMol2 } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-scan", "scripts", "scan_workflow.py");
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
      " " + "-".repeat(40), " 1\\1\\GINC-N1\\Freq\\RB3LYP\\6-31G(d)\\C2H6O\\USER\\01-Dec-2026\\0\\\\",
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
} finally {
  report();
}
