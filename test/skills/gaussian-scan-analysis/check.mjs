// gaussian-scan-analysis: one check per fixed problem of its script (the problem id is in each description).
// A made-up relaxed-scan log of 3 points (4 atoms) is written here, and a copy whose later job step ends in error;
// counterpoise logs in the layout of Gaussian 16 (checks 4 to 7).
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const S = join(skillDir("gaussian-scan-analysis"), "scripts", "scan_analysis.py");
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
  // A one-log counterpoise relaxed scan whose BSSE moves its minimum: the full system lowest at point 1, the corrected
  // energy (full + BSSE) lowest at point 2; each fragment's own-basis energy is its full-basis one + BSSE/2.
  const fullsM = [-100.2, -100.21, -100.205], bsseM = [0.001, 0.02, 0.002];
  const corrM = fullsM.map((f, k) => f + bsseM[k]);
  const ownM = (k) => [-50.11 + bsseM[k] / 2, -50.11 + bsseM[k] / 2];
  const cpmin = () => {
    const out = [" #P B3LYP/6-31G(d) counterpoise=2 Opt=ModRedundant NoSymm", " The following ModRedundant input section has been read:",
      " B       1       3 S   2 0.100", "", "                           !    Initial Parameters    !",
      " ! R1    R(1,3)                 2.2361         Scan                            !"];
    for (const [k, full] of fullsM.entries()) {
      out.push(...block(0.1 * k), ...cpStep(full, -50.11, -50.11, ...ownM(k)), "    Optimization completed.", "    -- Stationary point found.");
    }
    writeFileSync(join(tmp, "cpmin.log"), out.concat([" Normal termination of Gaussian 16"]).join("\n") + "\n");
  };
  const table = (f) => readFileSync(join(tmp, f), "utf8").split("\n").filter((l) => l && !l.startsWith("#")).map((l) => l.split(/\s+/));
  check("gaussian-scan-analysis-6", "6b76: a one-log counterpoise relaxed scan whose corrected minimum (point 2) is not its uncorrected one (point 1) reports point 2 as the minimum, relative energies from the corrected energy, E_Ha the full system's SCF energy, and the energy table names the corrected energy", () => {
    cpmin();
    const r = ana(["--log", "cpmin.log", "--output-prefix", "g"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const t = table("g_scan_energy_table.dat");
    assert(t.map((x) => x[3]).join(" ") === fullsM.map((f) => f.toFixed(12)).join(" "), `E_Ha: ${t.map((x) => x[3])}`);
    const rel = t.map((x) => parseFloat(x[5])), want = corrM.map((c) => (c - Math.min(...corrM)) * 627.5094740631);
    assert(t.length === 3 && rel.every((v, k) => Math.abs(v - want[k]) < 1e-6), `relE_kcalmol: ${rel}; want ${want}`);
    assert(/^- Best\/minimum point: index 2, /m.test(readFileSync(join(tmp, "g_scan_summary.txt"), "utf8")), "the summary's minimum is not point 2");
    assert(readFileSync(join(tmp, "g_scan_energy_table.dat"), "utf8").split("\n")[1].startsWith("# relE_eV relE_kcalmol relE_kJmol: from the counterpoise-corrected energy"),
      "the energy table does not name the corrected energy");
  });
  check("gaussian-scan-analysis-7", "f904: raw_interaction_Ha of each point of a counterpoise scan (Gaussian 16 layout) is the full system's SCF energy minus the fragments' SCF energies in their own basis", () => {
    cpmin();
    const r = ana(["--log", "cpmin.log", "--output-prefix", "h"]);
    assert(r.code === 0 && existsSync(join(tmp, "h_counterpoise_scan_summary.dat")), `exit ${r.code} ${r.err.trim()}`);
    const raw = table("h_counterpoise_scan_summary.dat").map((x) => x[2]);
    const want = fullsM.map((f, k) => f - ownM(k)[0] - ownM(k)[1]);
    assert(raw.length === 3 && raw.every((v, k) => v !== "NA" && Math.abs(parseFloat(v) - want[k]) < 1e-9), `raw_interaction_Ha: ${raw}; want ${want}`);
  });
} finally {
  report();
}
