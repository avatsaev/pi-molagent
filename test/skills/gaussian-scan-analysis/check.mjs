// gaussian-scan-analysis: one check per fixed problem of its script (the problem id is in each description).
// A made-up relaxed-scan log of 3 points (4 atoms) is written here, and a copy whose later job step ends in error;
// counterpoise logs in the layout of Gaussian 16 (checks 4, 5).
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-scan-analysis", "scripts", "scan_analysis.py");
const tmp = tempDir("gaussian-scan-analysis");
const atoms = [[6, 0, 0, 0], [6, 1.5, 0, 0], [6, 2.0, 1.4, 0], [6, 3.5, 1.4, 0.2]];
const block = (dz) => ["                          Input orientation:", " ---------------------------------------------------------------------",
  " Center     Atomic      Atomic             Coordinates (Angstroms)", " Number     Number       Type             X           Y           Z",
  " ---------------------------------------------------------------------",
  ...atoms.map((a, k) => `      ${k + 1}          ${a[0]}           0        ${a[1].toFixed(6)}    ${a[2].toFixed(6)}    ${(a[3] + dz * k).toFixed(6)}`),
  " ---------------------------------------------------------------------"];
const log = [" #P B3LYP/6-31G(d) Opt=ModRedundant NoSymm", " The following ModRedundant input section has been read:",
  " D       1       2       3       4 S   2 10.000", "", "                           !    Initial Parameters    !",
  " ! D1    D(1,2,3,4)            -0.5000         Scan                            !"];
for (const [k, e] of [[0, -100.10], [1, -100.12], [2, -100.11]]) {
  log.push(...block(0.1 * k), ` SCF Done:  E(RB3LYP) =  ${e.toFixed(9)}     A.U. after   10 cycles`, "    Optimization completed.",
    "    -- Stationary point found.");
}
log.push(" Normal termination of Gaussian 16");
writeFileSync(join(tmp, "scan.log"), log.join("\n") + "\n");
writeFileSync(join(tmp, "s_scan_manifest.json"), JSON.stringify({ workflow: "t", scan_mode: "relaxed", jobs: [{ scan_index: 0,
  coordinate_value: null, input_file: "scan.com", expected_output_file: "scan.log", route: "" }], scan_lines: ["D 1 2 3 4 S 2 10.0"], notes: [] }));
const ana = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", ...args, "--force"]);
const coords = (f) => readFileSync(join(tmp, f), "utf8").split("\n").filter((l) => l && !l.startsWith("#")).map((l) => l.split(/\s+/)[1]);

try {
  check("gaussian-scan-analysis-1", "1434: the coordinate column of a one-log relaxed scan holds the scanned values (start + i x step), from the log and from gaussian-scan's manifest", () => {
    const r = ana(["--log", "scan.log", "--output-prefix", "a"]);
    assert(r.code === 0, `--log: exit ${r.code} ${r.err.trim()}`);
    assert(coords("a_scan_energy_table.dat").join(" ") === "-0.50000000 9.50000000 19.50000000", `--log: ${coords("a_scan_energy_table.dat")}`);
    const r2 = ana(["--manifest", "s_scan_manifest.json", "--output-prefix", "b"]);
    assert(r2.code === 0, `--manifest: exit ${r2.code} ${r2.err.trim()}`);
    assert(coords("b_scan_energy_table.dat").join(" ") === "-0.50000000 9.50000000 19.50000000", `--manifest: ${coords("b_scan_energy_table.dat")}`);
  });
  check("gaussian-scan-analysis-2", "de10: a log whose first job step ended normally and a later step in error is not normal_termination 1", () => {
    const steps = readFileSync(join(tmp, "scan.log"), "utf8").replace(" Normal termination of Gaussian 16\n", "") +
      [" Normal termination of Gaussian 16", " #P Geom=AllCheck Guess=TCheck B3LYP/6-31G(d) Freq", " Error termination via Lnk1e in /g16/l1.exe", ""].join("\n");
    writeFileSync(join(tmp, "steps.log"), steps);
    const r = ana(["--log", "steps.log", "--output-prefix", "c"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const flags = readFileSync(join(tmp, "c_scan_energy_table.dat"), "utf8").split("\n").filter((l) => l && !l.startsWith("#")).map((l) => l.split(/\s+/)[8]);
    assert(flags.length === 3 && flags.every((f) => f === "0"), `normal_termination: ${flags}`);
  });
  check("gaussian-scan-analysis-3", "299a: --help names gaussian-scan, not the missing 2-6_scan_workflow_v3.py", () => {
    const r = run("python3", ["-B", S, "--help"]);
    const help = r.out.replace(/\s+/g, " ");
    assert(r.code === 0 && /gaussian-scan \(scan_workflow\.py\)/.test(help) && !/2-6_scan_workflow/.test(help), `exit ${r.code} ${help.slice(0, 300)}`);
  });
  // A counterpoise step as Gaussian 16 prints it (its test logs 559-856): the full system, the two fragments in the
  // full basis, the two in their own basis, then the corrected energy = full + BSSE, BSSE = sum of own - full-basis.
  const scf = (e) => ` SCF Done:  E(RB3LYP) =  ${e.toFixed(9)}     A.U. after   10 cycles`;
  const cpStep = (full, d1, d2, o1, o2) => [" Counterpoise: doing full-system calculation.", scf(full),
    " Counterpoise: doing calculation for fragment   1 using the basis set of the full-system, NewBq=T", scf(d1),
    " Counterpoise: doing calculation for fragment   2 using the basis set of the full-system, NewBq=T", scf(d2),
    " Counterpoise: doing calculation for fragment   1 using the basis set of the fragment.", scf(o1),
    " Counterpoise: doing calculation for fragment   2 using the basis set of the fragment.", scf(o2),
    ` Counterpoise corrected energy = ${(full + o1 - d1 + o2 - d2).toFixed(12).padStart(20)}`,
    `                   BSSE energy = ${(o1 - d1 + o2 - d2).toFixed(12).padStart(20)}`, `              sum of fragments = ${(o1 + o2).toFixed(12).padStart(20)}`];
  const fulls = [-100.2, -100.21, -100.205];
  check("gaussian-scan-analysis-4", "38af: the energy of a counterpoise point log is the full system's SCF energy, not the last one (fragment 2 in its own basis): a made-up external-rigid counterpoise scan of 2 points gives E_Ha -100.2 and -100.21", () => {
    for (const k of [0, 1]) {
      writeFileSync(join(tmp, `cp${k}.log`), [" #P B3LYP/6-31G(d) counterpoise=2 SP", ...block(0.1 * k), ...cpStep(fulls[k], -50.101, -50.102 + 0.001 * k, -50.1, -50.1),
        " Normal termination of Gaussian 16", ""].join("\n"));
    }
    writeFileSync(join(tmp, "cpx_scan_manifest.json"), JSON.stringify({ workflow: "t", scan_mode: "external-rigid", jobs: [0, 1].map((k) => ({ scan_index: k,
      coordinate_value: 3 + 0.5 * k, input_file: `cp${k}.com`, expected_output_file: `cp${k}.log`, route: "" })), scan_lines: [], notes: [] }));
    const r = ana(["--manifest", "cpx_scan_manifest.json", "--output-prefix", "d"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const e = readFileSync(join(tmp, "d_scan_energy_table.dat"), "utf8").split("\n").filter((l) => l && !l.startsWith("#")).map((l) => l.split(/\s+/)[3]);
    assert(e.join(" ") === "-100.200000000000 -100.210000000000", `E_Ha: ${e}`);
  });
  check("gaussian-scan-analysis-5", "fe68: a one-log relaxed counterpoise scan of 3 points (made-up, Gaussian 16's layout) writes the counterpoise table with each point's corrected energy and BSSE, and E_Ha of the full system", () => {
    const rel = [" #P B3LYP/6-31G(d) counterpoise=2 Opt=ModRedundant NoSymm", " The following ModRedundant input section has been read:",
      " B       1       3 S   2 0.100", "", "                           !    Initial Parameters    !",
      " ! R1    R(1,3)                 2.2361         Scan                            !"];
    for (const [k, full] of fulls.entries()) {
      rel.push(...block(0.1 * k), ...cpStep(full + 0.001, -50.101, -50.102, -50.1, -50.1), ...block(0.1 * k), ...cpStep(full, -50.101 - 0.001 * k, -50.102, -50.1, -50.1),
        "    Optimization completed.", "    -- Stationary point found.");
    }
    rel.push(" Normal termination of Gaussian 16");
    writeFileSync(join(tmp, "cprel.log"), rel.join("\n") + "\n");
    const r = ana(["--log", "cprel.log", "--output-prefix", "f"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const rows = (f) => readFileSync(join(tmp, f), "utf8").split("\n").filter((l) => l && !l.startsWith("#")).map((l) => l.split(/\s+/));
    assert(rows("f_scan_energy_table.dat").map((x) => x[3]).join(" ") === "-100.200000000000 -100.210000000000 -100.205000000000", `E_Ha: ${rows("f_scan_energy_table.dat").map((x) => x[3])}`);
    assert(existsSync(join(tmp, "f_counterpoise_scan_summary.dat")), "no counterpoise table");
    const cp = rows("f_counterpoise_scan_summary.dat");
    const want = fulls.map((full, k) => [(full + 0.003 + 0.001 * k).toFixed(12), (0.003 + 0.001 * k).toFixed(12)]);
    assert(cp.length === 3 && cp.every((x, k) => x[3] === want[k][0] && x[4] === want[k][1]), `cp_corrected, bsse: ${cp.map((x) => x.slice(3).join(","))}; want ${want}`);
  });
} finally {
  report();
}
