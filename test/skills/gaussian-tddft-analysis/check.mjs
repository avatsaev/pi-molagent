// gaussian-tddft-analysis: one check per fixed problem of its script (the problem id is in each description).
// Made-up Gaussian 16 logs are written here in the formats of real ones: the route echo cut every 70 characters,
// 'Excitation energies and oscillator strengths:' and Excited State blocks, the root's 'Total Energy, E(...)' line,
// SCF Done, the optimization table, an archive entry, Normal termination.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const S = join(skillDir("gaussian-tddft-analysis"), "scripts", "tddft_analysis.py");
const tmp = tempDir("gaussian-tddft-analysis");
const HA_EV = 27.211386245988;
const echo = (route) => {
  const dash = " " + "-".repeat(Math.min(70, route.length));
  const lines = [dash];
  for (let i = 0; i < route.length; i += 70) lines.push(" " + route.slice(i, i + 70));
  return [...lines, dash, " 1/18=20,19=15,38=1/1,3;", " 99/5=1,9=1/99;", " Charge =  0 Multiplicity = 1"];
};
const scf = (e) => ["    50 alpha electrons       50 beta electrons", ` SCF Done:  E(RwB97XD) =  ${e.toFixed(9)}     A.U. after   14 cycles`];
const td = (states, escf, total = "TD-HF/TD-DFT") => [" Excitation energies and oscillator strengths:", " ",
  ...states.flatMap(([fam, e, f, occ, virt, c], k) => [
    ` Excited State ${String(k + 1).padStart(3)}:      ${fam}-A     ${e.toFixed(4)} eV  ${(1239.8419843320026 / e).toFixed(2)} nm  f=${f.toFixed(4)}  <S**2>=${fam === "Triplet" ? "2.000" : "0.000"}`,
    `${String(occ).padStart(8)} ->${String(virt).padStart(3)}${c.toFixed(5).padStart(16)}`,
    ...(k === 0 ? [" This state for optimization and/or second-order correction.", ` Total Energy, E(${total}) =  ${(escf + e / HA_EV).toFixed(8)}    `,
      " Copying the excited state density for this state as the 1-particle RhoCI density."] : []), " "])];
const opt = (done) => ["         Item               Value     Threshold  Converged?",
  ` Maximum Force            ${done ? "0.000012     0.000450     YES" : "0.002199     0.000450     NO "}`,
  ...(done ? [" Optimization completed.", "    -- Stationary point found."] : [])];
const END = " Normal termination of Gaussian 16 at Tue Dec  1 10:00:00 2026.";
const SING = [["Singlet", 3.4521, 0.8123, 50, 51, 0.69012], ["Singlet", 3.9876, 0.0234, 49, 51, 0.65123], ["Singlet", 4.441, 0.3011, 50, 52, 0.6231]];
const TRIP = [["Triplet", 2.6012, 0, 50, 51, 0.70123], ["Triplet", 3.2101, 0, 49, 51, 0.6811]];
const write = (name, lines) => writeFileSync(join(tmp, name), [" Entering Gaussian System, Link 0=g16", " %chk=x.chk", " %mem=8GB", " %nprocshared=4", ...lines, ""].join("\n"));
write("wrap.log", [...echo("#P wB97XD/6-31G(d,p) IOP(3/107=0157300000) IOP(3/108=0157300000) TD=(Singlets,NStates=30) NoSymm"), ...scf(-1104.5), ...td(SING, -1104.5), END]);
write("arch.log", [...echo("#P wB97XD/6-31G(d,p) TD=(NStates=3)"), ...scf(-1104.5), ...td(SING, -1104.5), "",
  " 1\\1\\GINC-R1U01N1\\SP\\RwB97XD TD-FC\\6-31G(d,p)\\C10H8S1\\USER\\01-Dec-2026\\0\\\\",
  " #P wB97XD/6-31G(d,p) TD=(NStates=3)\\\\vertical states, opt later\\\\0,1\\C,0,0.,0.,0.\\\\@", "", END]);
const tdOpt = (route, total, done) => [...echo(route), ...scf(-1104.5), ...td(SING, -1104.5, total), ...opt(false),
  ...scf(-1104.49), ...td(SING.map(([a, e, ...r]) => [a, e - 0.3, ...r]), -1104.49, total), ...opt(done), ...(done ? [END] : [])];
write("tda_opt.log", tdOpt("#P wB97XD/6-31G(d,p) TDA=(Singlets,NStates=3,Root=1) Opt NoSymm", "CIS/TDA", true));
write("cut_opt.log", tdOpt("#P wB97XD/6-31G(d,p) TD=(Singlets,NStates=3,Root=1) Opt NoSymm", "TD-HF/TD-DFT", false));
write("gs.log", [...echo("#P wB97XD/6-31G(d,p) Opt NoSymm"), ...scf(-1104.61), ...opt(false), ...scf(-1104.62), ...opt(true), END]);
write("gs_cut.log", [...echo("#P wB97XD/6-31G(d,p) Opt NoSymm"), ...scf(-1104.61), ...opt(false)]);
write("two.log", [...echo("#P wB97XD/6-31G(d,p) TD=(Singlets,NStates=3)"), ...scf(-1104.5), ...td(SING, -1104.5), END,
  ...echo("#P wB97XD/6-31G(d,p) TD=(Triplets,NStates=2) Geom=Check Guess=Read"), ...scf(-1104.5), ...td(TRIP, -1104.5), END]);
const tda = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", ...args]);
const text = (file) => readFileSync(join(tmp, file), "utf8");
const rows = (file) => text(file).split("\n").filter((l) => l.trim() && !l.startsWith("#")).map((l) => l.trim().split(/\s+/));

try {
  check("gaussian-tddft-analysis-1", "db0b: a route echo cut by Gaussian every 70 characters is joined without a space: 'TD=(S' + 'inglets' gives TD=(Singlets,...) and Route manifold singlets", () => {
    const r = tda(["wrap.log", "--uvvis", "--output-prefix", "c1"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const s = text("c1_tddft_summary.txt");
    assert(/^Route manifold  : singlets$/m.test(s), `summary: ${s.split("\n").filter((l) => l.startsWith("Route")).join(" / ")}`);
    assert(s.includes("TD=(Singlets,NStates=30) NoSymm") && !s.includes("S inglets"), "the route keeps the cut word");
  });
  check("gaussian-tddft-analysis-2", "bfa2: an archive line that starts with the route ends at its backslash: the title words are not read as route words (no 'opt' from the title)", () => {
    const r = tda(["arch.log", "--output-prefix", "c2"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const s = text("c2_tddft_summary.txt");
    assert(/^Job type        : vertical_tddft$/m.test(s), `job type: ${s.split("\n").find((l) => l.startsWith("Job type"))}`);
    assert(/^Route           : # wB97XD\/6-31G\(d,p\) TD=\(NStates=3\)$/m.test(s), `route: ${s.split("\n").find((l) => l.startsWith("Route  "))}`);
  });
  check("gaussian-tddft-analysis-3", "2360: a TDA Opt log's 'Total Energy, E(CIS/TDA)' is the excited-state energy: status OK and E_ad = E(TDA, last step) - E(GS, last SCF)", () => {
    const r = tda(["--excited-opt", "S1=tda_opt.log", "--gs-reference", "gs.log", "--adiabatic", "--output-prefix", "c3"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const e = rows("c3_excited_opt_energy_summary.dat")[0];
    assert(e[e.length - 1] === "OK", `status ${e[e.length - 1]}`);
    const a = rows("c3_adiabatic_energy_summary.dat")[0];
    const want = Number((-1104.49 + (3.4521 - 0.3) / HA_EV).toFixed(8)) - -1104.62;
    assert(Math.abs(Number(a[4]) - want) < 1e-9, `E_ad_Ha ${a[4]}, want ${want.toFixed(10)}`);
  });
  check("gaussian-tddft-analysis-4", "b437: the states are those of the last TD step: a singlet job then a triplet job gives T1, T2 only, not the first job's state 3 as S1", () => {
    const r = tda(["two.log", "--output-prefix", "c4"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const st = rows("c4_tddft_states.dat").map((x) => `${x[0]}:${x[2]}`);
    assert(st.join(" ") === "T1:2.60120000 T2:3.21010000", `states ${st.join(" ")}`);
  });
  check("gaussian-tddft-analysis-5", "d36a: a TD Opt log without 'Optimization completed' gets status optimization_not_completed and a warning; an unfinished GS Opt reference a warning", () => {
    const r = tda(["--excited-opt", "S1=cut_opt.log", "--gs-reference", "gs_cut.log", "--output-prefix", "c5"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const e = rows("c5_excited_opt_energy_summary.dat")[0];
    assert(e[e.length - 1] === "optimization_not_completed", `status ${e[e.length - 1]}`);
    const s = text("c5_excited_opt_summary.txt");
    assert(s.includes("warning: The optimization did not complete") && s.includes("warning: The ground-state optimization did not complete"), "no warning lines");
  });
  check("gaussian-tddft-analysis-6", "851f: a missing --excited-opt, --gs-reference or --compare file says 'ERROR: file not found: <path>'", () => {
    for (const args of [["--excited-opt", "S1=nope.log"], ["--excited-opt", "S1=gs.log", "--gs-reference", "nope.log"], ["--compare", "A=gs.log", "--compare", "B=nope.log"]]) {
      const r = tda([...args, "--output-prefix", "c6"]);
      assert(r.code === 2 && /^ERROR: file not found: nope\.log$/m.test(r.err), `${args.join(" ")}: exit ${r.code} ${r.err.trim()}`);
    }
  });
  check("gaussian-tddft-analysis-7", "65ef: --hwhm-ev 0 or negative stops with a message naming --hwhm-ev, not 'float division by zero' or a silent absolute value", () => {
    for (const w of ["0", "-0.333"]) {
      const r = tda(["wrap.log", "--uvvis", "--hwhm-ev", w, "--output-prefix", `c7${w}`]);
      assert(r.code === 2 && /^ERROR: .*--hwhm-ev must be positive/m.test(r.err), `--hwhm-ev ${w}: exit ${r.code} ${r.err.trim()}`);
    }
  });
  check("gaussian-tddft-analysis-8", "6e5b: an open-shell (UTD) log warns that its alpha and beta transitions (50A -> 51A) are not read, not of HOMO/LUMO labels; its states are U1, U2", () => {
    write("uhf.log", [...echo("#P UwB97XD/6-31G(d,p) TD=(NStates=2)"), "    50 alpha electrons       49 beta electrons",
      " SCF Done:  E(UwB97XD) =  -1104.512345678     A.U. after   14 cycles", " Excitation energies and oscillator strengths:", " ",
      " Excited State   1:  2.012-A       1.2345 eV 1004.33 nm  f=0.0123  <S**2>=0.761", "     50A -> 51A        0.98234", " ",
      " Excited State   2:  2.034-A       2.1101 eV  587.57 nm  f=0.1502  <S**2>=0.761", "     49B -> 50B        0.95012", " ", END]);
    const r = tda(["uhf.log", "--output-prefix", "c8"]);
    const s = r.code === 0 ? text("c8_tddft_summary.txt") : "";
    const states = r.code === 0 ? rows("c8_tddft_states.dat").map((x) => x[0]).join(" ") : "";
    assert(r.code === 0 && s.includes("Open-shell output detected (alpha electrons != beta electrons); its alpha and beta transitions (50A -> 51A) are not read.")
           && !/HOMO\/LUMO labels/.test(s) && states === "U1 U2", `exit ${r.code} ${r.err.trim()}; states ${states}; ${s.split("\n").filter((l) => /Open-shell/.test(l)).join(" / ")}`);
  });
} finally {
  report();
}
