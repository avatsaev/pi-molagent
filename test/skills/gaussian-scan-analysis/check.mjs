// gaussian-scan-analysis: one check per fixed problem of its script (the problem id is in each description).
// A made-up relaxed-scan log of 3 points (4 atoms) is written here, and a copy whose later job step ends in error.
import { readFileSync, writeFileSync } from "node:fs";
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
} finally {
  report();
}
