// gaussian-deltae-analysis: one check per fixed problem of its script (the problem id is in each description).
// Made-up Gaussian 16 logs of a water dimer are written here with a gaussian-deltae manifest: an Opt Freq log of the
// complex (its Link1 Freq route '#N Geom=AllCheck ... RB3LYP/6-31G(d) Freq'), single-point logs of the fragments at
// the same level, and a Freq=HPModes log with one imaginary frequency.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-deltae-analysis", "scripts", "deltae_analysis.py");
const tmp = tempDir("gaussian-deltae-analysis");
const dash = " " + "-".repeat(70);
const head = (route) => [" Entering Gaussian System, Link 0=g16", dash, ` ${route}`, dash, " 1/18=20,19=15,26=3,38=1/1,3;", " 99//99;", " ---", " wd", " ---",
  " Symbolic Z-matrix:", " Charge =  0 Multiplicity = 1", " "];
const scf = (e) => ` SCF Done:  E(RB3LYP) =  ${e.toFixed(9)}     A.U. after   11 cycles`;
const freqs = (hp) => [...(hp ? ["                         1                         2", " Frequencies ---    -35.1234               1650.2000"] : []),
  "                      1                      2", "                      A                      A", " Frequencies --    -35.1234              1650.2000"];
const optfreq = (e, hp) => [...head("#P B3LYP/6-31G(d) Opt Freq"), scf(e), " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.",
  " Link1:  Proceeding to internal job step number  2.", dash, " #N Geom=AllCheck Guess=TCheck SCRF=Check GenChk RB3LYP/6-31G(d) Freq", dash,
  scf(e), ...freqs(hp), " Zero-point correction=                           0.043560 (Hartree/Particle)",
  " Sum of electronic and zero-point Energies=           " + (e + 0.04356).toFixed(6),
  " Sum of electronic and thermal Free Energies=         " + (e + 0.019523).toFixed(6),
  " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n");
const sp = (e) => [...head("#P B3LYP/6-31G(d) SP"), scf(e), " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n");
const job = (role, label, file, j, factor = 1) => ({ role, label, file, job: j, charge: 0, multiplicity: 1, route: "", factor, notes: [] });
const manifest = (name, mode, jobs) => writeFileSync(join(tmp, name), JSON.stringify({ workflow: "complex_fragment_deltaE",
  definition: "DeltaE = E(complex) - sum_i E(fragment_i)", complex_source: "wd.xyz", mode, thermo: "gibbs", counterpoise: false, jobs }));
writeFileSync(join(tmp, "c_deltaE_complex_opt.log"), optfreq(-152.889120934, false));
writeFileSync(join(tmp, "c_deltaE_A_sp.log"), sp(-76.408953412));
writeFileSync(join(tmp, "c_deltaE_B_sp.log"), sp(-76.408512227));
manifest("cop.json", "complex-opt-fragment-sp", [job("complex", "complex", "c_deltaE_complex_opt.com", "Opt Freq"),
  job("fragment", "A", "c_deltaE_A_sp.com", "SP"), job("fragment", "B", "c_deltaE_B_sp.com", "SP")]);
writeFileSync(join(tmp, "h_deltaE_complex_opt.log"), optfreq(-152.889120934, true));
writeFileSync(join(tmp, "h_deltaE_A_opt.log"), optfreq(-76.408953412, false).replace(/-35\.1234/g, "42.1234"));
manifest("hp.json", "optimized-fragments", [job("complex", "complex", "h_deltaE_complex_opt.com", "Opt Freq"),
  job("fragment", "A", "h_deltaE_A_opt.com", "Opt Freq", 2)]);
writeFileSync(join(tmp, "e_deltaE_complex_opt.log"), optfreq(-152.889120934, false) + " Error termination via Lnk1e in /opt/g16/l9999.exe at Mon Dec  1 00:00:01 2026.\n");
writeFileSync(join(tmp, "e_deltaE_A_opt.log"), optfreq(-76.408953412, false).replace(/-35\.1234/g, "42.1234"));
manifest("err.json", "optimized-fragments", [job("complex", "complex", "e_deltaE_complex_opt.com", "Opt Freq"),
  job("fragment", "A", "e_deltaE_A_opt.com", "Opt Freq", 2)]);
const an = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", ...args]);
const text = (f) => readFileSync(join(tmp, f), "utf8");

try {
  check("gaussian-deltae-analysis-1", "a06d: an Opt Freq log and single-point logs of one level give no 'Method/basis tokens differ' (the first route card, not the Link1 Freq route)", () => {
    const r = an(["--manifest", "cop.json", "--output-prefix", "a06"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    assert(!/Method\/basis tokens differ/.test(text("a06_deltaE_summary.txt")), "summary: " +
      (text("a06_deltaE_summary.txt").split("\n").find((l) => /Method\/basis/.test(l)) || ""));
    assert(JSON.parse(text("a06_deltaE_analysis.json")).components.every((c) => c.energy_data.method_basis_token === "B3LYP/6-31G(d)"), "tokens");
  });
  check("gaussian-deltae-analysis-2", "0716: a Freq=HPModes log counts each frequency once (one imaginary frequency, not two)", () => {
    const r = an(["--manifest", "hp.json", "--output-prefix", "h07"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const row = text("h07_deltaE_components.dat").split("\n").find((l) => l.startsWith("complex\t"));
    const col = text("h07_deltaE_components.dat").split("\n")[0].split("\t").indexOf("n_imaginary") - 1;
    assert(row && row.split("\t")[col] === "1", `complex row: ${row}`);
  });
  check("gaussian-deltae-analysis-3", "a8cf: --help and the summary name the package's skills (gaussian-deltae, gaussian-fix-imag), not 2-5_deltaE_workflow_v6.py or 2-2_fix_imaginary_frequency_v4.py", () => {
    const h = an(["--help"]);
    assert(h.code === 0 && /gaussian-deltae/.test(h.out) && !/2-5_deltaE/.test(h.out), `help: exit ${h.code}`);
    const r = an(["--manifest", "hp.json", "--output-prefix", "a8c"]);
    const s = text("a8c_deltaE_summary.txt");
    assert(r.code === 0 && /gaussian-fix-imag/.test(s) && !/2-2_fix_imaginary/.test(s), `summary: ${s.split("\n").filter((l) => /imaginary/.test(l)).join(" | ")}`);
  });
  check("gaussian-deltae-analysis-4", "the user's decision of 2026-12-02 (termination): the last termination line decides (parse_termination): an Opt Freq log whose last step ended in an Error termination after a Normal one reads normal_termination False", () => {
    const r = an(["--manifest", "err.json", "--output-prefix", "t04"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const lines = text("t04_deltaE_components.dat").split("\n");
    const col = lines[0].split("\t").indexOf("normal_termination") - 1;
    const row = (role) => lines.find((l) => l.startsWith(role + "\t")).split("\t")[col];
    assert(row("complex") === "False" && row("fragment") === "True", `normal_termination: complex ${row("complex")}, fragment ${row("fragment")}`);
    assert(/complex complex: Gaussian normal termination was not found\./.test(text("t04_deltaE_warnings.txt")), "no note for the complex");
  });
} finally {
  report();
}
