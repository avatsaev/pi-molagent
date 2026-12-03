// gaussian-parse-output: one check per fixed problem of its script (the problem id is in each description).
// A made-up log of methanol is written here: two optimization steps, each with a full Hirshfeld/CM5 block and a
// 'summed into heavy atoms' block; no Charge/Multiplicity line.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-parse-output", "scripts", "parse_output.py");
const tmp = tempDir("gaussian-parse-output");
const atoms = [["C", 6, 0, 0, 0], ["O", 8, 1.43, 0, 0], ["H", 1, -0.36, 1.03, 0], ["H", 1, -0.36, -0.51, 0.89], ["H", 1, -0.36, -0.51, -0.89], ["H", 1, 1.75, 0.8, 0.4]];
const orient = ["                          Input orientation:", " ---------------------------------------------------------------------",
  " Center     Atomic      Atomic             Coordinates (Angstroms)", " Number     Number       Type             X           Y           Z",
  " ---------------------------------------------------------------------",
  ...atoms.map(([, z, x, y, w], k) => `      ${k + 1}          ${z}           0        ${x.toFixed(6)}    ${y.toFixed(6)}    ${w.toFixed(6)}`),
  " ---------------------------------------------------------------------"];
const hirsh = (q) => [" Hirshfeld charges, spin densities, dipoles, and CM5 charges using IRadAn=      4:",
  "              Q-H        S-H        Dx         Dy         Dz        Q-CM5",
  ...atoms.map(([el], k) => `     ${k + 1}  ${el.padEnd(2)}  ${(q[k] / 2).toFixed(6).padStart(10)}   0.000000   0.000000   0.000000   0.000000  ${q[k].toFixed(6).padStart(10)}`),
  "       Tot   0.000000   0.000000   0.000000   0.000000   0.000000   0.000000",
  " Hirshfeld charges with hydrogens summed into heavy atoms:", "              Q-H       Q-CM5", "     1  C    0.050000   0.100000", "     2  O   -0.100000  -0.100000", ""];
const q1 = [0.1, -0.5, 0.1, 0.1, 0.1, 0.1], q2 = [-0.05, -0.40, 0.03, 0.04, 0.05, 0.33];
const log = [" Entering Gaussian System", " #P B3LYP/6-31G(d) Opt pop=Hirshfeld", "", ...orient, " SCF Done:  E(RB3LYP) =  -115.700000000     A.U. after   10 cycles",
  ...hirsh(q1), ...orient, " SCF Done:  E(RB3LYP) =  -115.710000000     A.U. after   10 cycles", "    Optimization completed.", ...hirsh(q2),
  " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n");
writeFileSync(join(tmp, "meoh.log"), log);
const parse = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" meoh.log "$@"`, "x", ...args]);

try {
  check("gaussian-parse-output-1", "12d8: the Hirshfeld and CM5 charges are the rows of the last full block only, one per atom (not the summed-into-heavy-atoms block, not earlier steps)", () => {
    const r = parse(["--json-output", "a.json", "--write-charges", "--no-summary-file", "--quiet"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const rows = JSON.parse(readFileSync(join(tmp, "a.json"), "utf8")).charges.hirshfeld_cm5_rows_guess;
    assert(rows.length === 6, `${rows.length} rows for 6 atoms`);
    assert(rows.every((row, k) => row.cm5_charge_guess === q2[k] && row.hirshfeld_charge_guess === q2[k] / 2), `CM5 ${rows.map((x) => x.cm5_charge_guess)}`);
    const cm5 = readFileSync(join(tmp, "meoh_Charges.txt"), "utf8").split("[CM5 charges]")[1].split("[Mulliken")[0];
    assert(cm5.split("\n").filter((l) => /^\s*\d+\s/.test(l)).length === 6, "the charges file's CM5 section has not 6 rows");
  });
  check("gaussian-parse-output-2", "0bde: when the .com cannot be written (no charge/multiplicity line), the summary's Saved Files lists only the files written", () => {
    const r = parse(["--write-geometry", "--write-scf-energies", "--summary-output", "s.txt", "--quiet"]);
    assert(r.code === 1 && /Charge\/multiplicity was not found/.test(r.err), `exit ${r.code} ${r.err.trim()}`);
    const saved = readFileSync(join(tmp, "s.txt"), "utf8").split("Saved Files")[1] || "";
    assert(/summary: s\.txt/.test(saved), "the summary is not listed");
    assert(!/final geometry|SCF\/optimization energies/.test(saved) && !existsSync(join(tmp, "meoh_final_geometry.com")), `listed: ${saved.trim()}`);
  });
  check("gaussian-parse-output-3", "40d7: a Hirshfeld/CM5 block of more than 118 atoms is read to its Tot row (a 130-atom log gives 130 rows)", () => {
    const n = 130, q = (k) => ((k % 7) - 3) / 100;
    const block = [" Entering Gaussian System", " #P B3LYP/6-31G(d) pop=Hirshfeld", "", " Hirshfeld charges, spin densities, dipoles, and CM5 charges using IRadAn=      4:",
      "              Q-H        S-H        Dx         Dy         Dz        Q-CM5",
      ...Array.from({ length: n }, (_, k) => `   ${String(k + 1).padStart(3)}  C   ${q(k).toFixed(6).padStart(10)}   0.000000   0.000000   0.000000   0.000000  ${(2 * q(k)).toFixed(6).padStart(10)}`),
      "       Tot   0.000000   0.000000   0.000000   0.000000   0.000000   0.000000", "",
      " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n");
    writeFileSync(join(tmp, "big.log"), block);
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" big.log --json-output big.json --no-summary-file --quiet`]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const rows = JSON.parse(readFileSync(join(tmp, "big.json"), "utf8")).charges.hirshfeld_cm5_rows_guess;
    assert(rows.length === n && rows[n - 1].atom_index === n, `${rows.length} rows for ${n} atoms`);
    assert(rows.every((row, k) => row.cm5_charge_guess === 2 * q(k)), "CM5 values differ from the log");
  });
  check("gaussian-parse-output-4", "9c91: the method of a route '# PBE1PBE/6-31G(d) SP' is PBE1PBE (P/N/T is the print flag only as a word of its own; was 'BE1PBE')", () => {
    writeFileSync(join(tmp, "pbe.log"), [" Entering Gaussian System", " ----------------------------", " # PBE1PBE/6-31G(d) SP", " ----------------------------",
      " Charge =  0 Multiplicity = 1", " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n"));
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" pbe.log --json-output pbe.json --no-summary-file --quiet`]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const d = JSON.parse(readFileSync(join(tmp, "pbe.json"), "utf8"));
    assert(d.method === "PBE1PBE" && d.basis === "6-31G(d)", `method ${d.method} basis ${d.basis}`);
  });
  check("gaussian-parse-output-5", "7be8: a route Gaussian wraps at 70 characters, cutting a word, reads back whole (was 'NoSym m'); a route found in the archive block ends at its backslash", () => {
    const route = "#P wB97XD/6-31G(d,p) IOP(3/107=0149900000) IOP(3/108=0149900000) NoSymm SCF=XQC Integral(Grid=UltraFine) Freq";
    const wrapped = [" " + route.slice(0, 70), " " + route.slice(70)];
    writeFileSync(join(tmp, "wrap.log"), [" Entering Gaussian System", " " + "-".repeat(70), ...wrapped, " " + "-".repeat(70),
      " Charge =  0 Multiplicity = 1", " 1\\1\\GINC-R1\\Freq\\RwB97XD\\6-31G(d,p)\\H2O1\\USER\\02-Dec-2026\\0\\",
      " #P wB97XD/6-31G(d,p) Freq\\\\title\\\\0,1\\O,0.,0.,0.\\@", " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n"));
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" wrap.log --json-output wrap.json --no-summary-file --quiet`]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const d = JSON.parse(readFileSync(join(tmp, "wrap.json"), "utf8"));
    assert(d.route === route, `route: ${d.route}`);
    assert(d.all_route_cards.every((c) => !c.includes("\\")), `cards: ${JSON.stringify(d.all_route_cards)}`);
  });
  check("gaussian-parse-output-6", "e7a8: an SCF line printed 'a.u. after' (open-shell UM062X) is read: the final SCF energy is the log's last, not N/A", () => {
    writeFileSync(join(tmp, "ua.log"), [" Entering Gaussian System", " " + "-".repeat(30), " #P UM062X/6-31G(d) Opt", " " + "-".repeat(30),
      " Charge =  1 Multiplicity = 2", " SCF Done:  E(UM062X) =  -76.0100000000     A.U. after   12 cycles",
      " SCF Done:  E(UM062X) =  -76.0200000000     a.u. after    9 cycles", " SCF Done:  E(UM062X) =  -76.0300000000     a.u. after    2 cycles",
      " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n"));
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" ua.log --json-output ua.json --no-summary-file --quiet`]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const d = JSON.parse(readFileSync(join(tmp, "ua.json"), "utf8"));
    assert(d.scf_energies.length === 3 && d.final_scf_energy_hartree === -76.03, `SCF energies ${d.scf_energies.length}, final ${d.final_scf_energy_hartree}`);
  });
  check("gaussian-parse-output-7", "326a: a route without a method/basis word takes the basis from 'Standard basis: 6-31G(d,p) (6D, 7F)' as 6-31G(d,p) (was '6-31G')", () => {
    writeFileSync(join(tmp, "nb.log"), [" Entering Gaussian System", " " + "-".repeat(30), " #P B3LYP Opt", " " + "-".repeat(30),
      " Charge =  0 Multiplicity = 1", " Standard basis: 6-31G(d,p) (6D, 7F)", " SCF Done:  E(RB3LYP) =  -76.4000000000     A.U. after   10 cycles",
      " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n"));
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" nb.log --json-output nb.json --no-summary-file --quiet`]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const d = JSON.parse(readFileSync(join(tmp, "nb.json"), "utf8"));
    assert(d.basis === "6-31G(d,p)", `basis ${d.basis}`);
  });
  check("gaussian-parse-output-8", "113d: a counterpoise log gives the whole system's charge and multiplicity ('in supermolecule'), not the last fragment's", () => {
    writeFileSync(join(tmp, "cp.log"), [" Entering Gaussian System", " " + "-".repeat(30), " #P B3LYP/6-31G(d) Counterpoise=2", " " + "-".repeat(30),
      " Charge =  0 Multiplicity = 1 in supermolecule", " Charge =  1 Multiplicity = 2 in fragment      1.",
      " Charge = -1 Multiplicity = 2 in fragment      2.", " SCF Done:  E(RB3LYP) =  -152.8000000000     A.U. after   12 cycles",
      " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n"));
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" cp.log --json-output cp.json --no-summary-file --quiet`]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const d = JSON.parse(readFileSync(join(tmp, "cp.json"), "utf8"));
    assert(d.charge === 0 && d.multiplicity === 1, `charge ${d.charge}, multiplicity ${d.multiplicity}`);
  });
  check("gaussian-parse-output-9", "1f72: the final SCF energy of a counterpoise log is the whole system's, not the last fragment calculation's, and a later job's SCF energy counts again; the counterpoise corrected energy and BSSE are in the summary", () => {
    const scf = (e) => ` SCF Done:  E(RHF) =  ${e}     A.U. after   10 cycles`;
    writeFileSync(join(tmp, "cpe.log"), [" Entering Gaussian System", " " + "-".repeat(30), " #P HF/6-31G Counterpoise=2", " " + "-".repeat(30),
      " Charge =  0 Multiplicity = 1 in supermolecule", " Charge =  0 Multiplicity = 1 in fragment      1.", " Charge =  0 Multiplicity = 1 in fragment      2.",
      " Counterpoise: doing full-system calculation.", scf("-199.978619894"),
      " Counterpoise: doing calculation for fragment   1 using the basis set of the full-system, NewBq=T", scf("-99.9839089337"),
      " Counterpoise: doing calculation for fragment   2 using the basis set of the full-system, NewBq=T", scf("-99.9847154740"),
      " Counterpoise: doing calculation for fragment   1 using the basis set of the fragment.", scf("-99.9833983054"),
      " Counterpoise: doing calculation for fragment   2 using the basis set of the fragment.", scf("-99.9834225453"),
      " Counterpoise corrected energy =    -199.966229178", "                  BSSE energy =       0.002720759639",
      " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n"));
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" cpe.log --json-output cpe.json --no-summary-file --quiet`]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const d = JSON.parse(readFileSync(join(tmp, "cpe.json"), "utf8"));
    assert(d.final_scf_energy_hartree === -199.978619894, `final SCF ${d.final_scf_energy_hartree}`);
    assert(d.counterpoise_corrected_energy_hartree === -199.966229178 && d.bsse_hartree === 0.002720759639,
      `counterpoise ${d.counterpoise_corrected_energy_hartree}, BSSE ${d.bsse_hartree}`);
    const two = readFileSync(join(tmp, "cpe.log"), "utf8").replace(/ Normal termination[^\n]*\n$/, "")
      + [" Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", " Initial command:", " #P HF/6-31G SP", scf("-200.123456789"),
         " Normal termination of Gaussian 16 at Mon Dec  1 00:01:00 2026.", ""].join("\n");
    writeFileSync(join(tmp, "cpe2.log"), two);
    const r2 = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" cpe2.log --json-output cpe2.json --no-summary-file --quiet`]);
    const d2 = JSON.parse(readFileSync(join(tmp, "cpe2.json"), "utf8"));
    assert(r2.code === 0 && d2.final_scf_energy_hartree === -200.123456789, `a job after the counterpoise job: final SCF ${d2.final_scf_energy_hartree}`);
  });
  // Made-up logs of water: an orientation block of the given kind and positions (a row of atomic number -2 is a
  // translation vector), a route echo between dashed lines, jobs started by 'Initial command:' or 'Link1:'.
  const DASH = " " + "-".repeat(70);
  const W = [["O", 8, 0.0, 0.0, 0.1173], ["H", 1, 0.0, 0.7572, -0.4692], ["H", 1, 0.0, -0.7572, -0.4692]];
  const shifted = (d) => W.map(([el, z, x, y, w]) => [el, z, x + d, y, w]);
  const block = (head, rows) => [`                          ${head}`, DASH, " Center     Atomic      Atomic             Coordinates (Angstroms)",
    " Number     Number       Type             X           Y           Z", DASH,
    ...rows.map(([, z, x, y, w], k) => `  ${String(k + 1).padStart(5)}  ${String(z).padStart(10)}           0     ${x.toFixed(6).padStart(10)}  ${y.toFixed(6).padStart(10)}  ${w.toFixed(6).padStart(10)}`), DASH];
  const echo = (...routeLines) => [DASH, ...routeLines.map((l) => " " + l), DASH];
  const NORMAL = " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.";
  const SCF = " SCF Done:  E(RB3LYP) =  -76.4000000000     A.U. after   10 cycles";
  const put = (name, lines) => { writeFileSync(join(tmp, name), [...lines, ""].join("\n")); return join(tmp, name); };
  const parseJson = (name, extra = "") => {
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" ${name} --json-output ${name}.json --no-summary-file --quiet ${extra}`]);
    return [r, r.code === 0 ? JSON.parse(readFileSync(join(tmp, `${name}.json`), "utf8")) : null];
  };
  const PO = ["import sys", `sys.path.insert(0, ${JSON.stringify(join(PKG, "skills", "gaussian-parse-output", "scripts"))})`,
    "import parse_output as po", "from pathlib import Path"];
  const py = (lines, args) => run("python3", ["-B", "-c", [...PO, ...lines].join("\n"), ...args]);
  const conn = put("conn.log", [" Entering Gaussian System", " Initial command:", ...echo("#P M062X/6-31g** opt=modredundant geom=connectivity"),
    " Charge =  0 Multiplicity = 1", ...block("Input orientation:", W), SCF, "    Optimization completed.", NORMAL]);
  check("gaussian-parse-output-10", "3e0d: the .com of --write-geometry leaves out the log's Geom=Connectivity (a log carries no connectivity table) and the summary says so under Final Geometry .com", () => {
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" conn.log --write-geometry --summary-output conn_s.txt --quiet`]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const com = readFileSync(join(tmp, "conn_final_geometry.com"), "utf8").split("\n");
    const route = com.find((l) => l.startsWith("#"));
    assert(!/connectivity/i.test(route), `route ${route}`);
    assert(/Final Geometry \.com\n-+\n(- .*\n)*- Geom=Connectivity left out of the route/.test(readFileSync(join(tmp, "conn_s.txt"), "utf8")), "no summary note");
  });
  check("gaussian-parse-output-11", "b263: the .com of --write-geometry leaves out the log's Opt=ModRedundant option (a log carries no ModRedundant lines; a clean-up: Gaussian runs it as a plain Opt) and the summary says so", () => {
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" conn.log --write-geometry --geometry-output mr.com --summary-output mr_s.txt --quiet`]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const route = readFileSync(join(tmp, "mr.com"), "utf8").split("\n").find((l) => l.startsWith("#"));
    assert(/^#P M062X\/6-31g\*\* opt$/.test(route), `route ${route}`);
    assert(/- ModRedundant left out of the route: the log carries no ModRedundant lines/.test(readFileSync(join(tmp, "mr_s.txt"), "utf8")), "no summary note");
  });
  check("gaussian-parse-output-12", "c1dd: the termination is the last job's: an Opt Freq killed in its Freq step is incomplete, a last job that ended in error is error_termination; log_source's normal_termination is False for both", () => {
    const killed = put("killed.log", [" Entering Gaussian System", " Initial command:", ...echo("#P B3LYP/6-31G(d) Opt Freq"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", W), SCF, "    Optimization completed.", NORMAL, " Link1:  Proceeding to internal job step number  2.",
      ...echo("#P Geom=AllCheck Guess=TCheck SCRF=Check GenChk RB3LYP/6-31G(d) Freq"), ...block("Input orientation:", W), SCF]);
    const error = put("error.log", [" Entering Gaussian System", " Initial command:", ...echo("#P B3LYP/6-31G(d) Opt"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", W), SCF, NORMAL, " Initial command:", ...echo("#P B3LYP/6-31G(d) Freq Geom=AllCheck"), ...block("Input orientation:", W),
      " Error termination via Lnk1e in /opt/g16/l1002.exe at Mon Dec  1 00:00:00 2026."]);
    const r = py(["for p in sys.argv[1:]:", "    print(po.parse_termination(po.read_text(Path(p))), po.log_source(Path(p)).normal_termination)"], [killed, error]);
    assert(r.code === 0 && r.out.trim() === "incomplete_or_still_running False\nerror_termination False", `exit ${r.code} ${r.out}${r.err}`);
  });
  check("gaussian-parse-output-13", "7dfa: an ONIOM log gives the real system's charge and multiplicity, not the last model-system line", () => {
    put("oniom.log", [" Entering Gaussian System", " Initial command:", ...echo("#P oniom(b3lyp/6-31g(d):uff) opt"),
      " Charge = -1 Multiplicity = 1 for low   level calculation on real  system.", " Charge =  0 Multiplicity = 1 for high  level calculation on model system.",
      " Charge =  0 Multiplicity = 1 for low   level calculation on model system.", ...block("Input orientation:", W), SCF, NORMAL]);
    const [r, d] = parseJson("oniom.log");
    assert(r.code === 0 && d.charge === -1 && d.multiplicity === 1, `exit ${r.code} charge ${d && d.charge}, multiplicity ${d && d.multiplicity}`);
  });
  check("gaussian-parse-output-14", "dc6a: a route echo is read whole between its dashed lines (a continuation line '2/2=-1)' of an IOp, a backslash); '##' output lines are no route cards", () => {
    const first = "#p uhf/6-31G(df,p) 5d 7f freq test geom=modela mdv=4000000 iop(1/2=-1,";
    put("iop.log", [" Entering Gaussian System", " Initial command:", ...echo(first, "2/2=-1) ext=\"a\\b\""), " 1/2=-1,10=4/1,3;",
      " Charge =  0 Multiplicity = 1", ...block("Input orientation:", W), SCF, "   ## LOW CHANGES WITH RESPECT TO THE DEPERTURBED STATES (<=50%) ##", NORMAL]);
    const [r, d] = parseJson("iop.log");
    assert(r.code === 0, `exit ${r.code} ${r.err}`);
    assert(d.route === first + "2/2=-1) ext=\"a\\b\"" && d.all_route_cards.length === 1, `route ${d.route} cards ${JSON.stringify(d.all_route_cards)}`);
  });
  check("gaussian-parse-output-15", "3d29: the final geometry is the last job's when its job prints another kind of block (as given: the last job's Z-Matrix block, not job 1's Input block; standard: the last job's Input block, not job 1's Standard block)", () => {
    const p = put("twojobs.log", [" Entering Gaussian System", " Initial command:", ...echo("#P B3LYP/6-31G(d) Opt"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", W), ...block("Standard orientation:", W), SCF, NORMAL, " Initial command:", ...echo("#P B3LYP/6-31G(d) SP NoSymm"),
      ...block("Z-Matrix orientation:", shifted(0.5)), ...block("Input orientation:", shifted(1.0)), SCF, NORMAL]);
    const p2 = put("twojobs_z.log", [" Entering Gaussian System", " Initial command:", ...echo("#P B3LYP/6-31G(d) Opt"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", W), SCF, NORMAL, " Initial command:", ...echo("#P B3LYP/6-31G(d) SP"), ...block("Z-Matrix orientation:", shifted(0.5)), SCF, NORMAL]);
    const r = py(["for p, o in (sys.argv[1], 'standard'), (sys.argv[2], 'as given'):", "    s = po.log_source(Path(p), o)", "    print(s.orientation, s.atoms[0][1])"], [p, p2]);
    assert(r.code === 0 && r.out.trim() === "Input orientation 1.0\nZ-Matrix orientation 0.5", `exit ${r.code} ${r.out}${r.err}`);
  });
  check("gaussian-parse-output-16", "99d1: the frequencies are the log's last complete table, not every table added up (an anharmonic job that prints its table again, Opt=CalcAll, a second Freq job)", () => {
    const table = (fs) => [" Harmonic frequencies (cm**-1), IR intensities (KM/Mole), Raman scattering", `                      1                      2                      3`,
      ` Frequencies -- ${fs.map((f) => f.toFixed(4).padStart(10)).join("             ")}`, "", " -------------------", " - Thermochemistry -", " -------------------"];
    put("tables.log", [" Entering Gaussian System", " Initial command:", ...echo("#P B3LYP/6-31G(d) Freq=Anharmonic"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", W), SCF, ...table([-500.0, 1600.0, 3700.0]), ...table([-50.0, 1650.0, 3750.0]), NORMAL]);
    const [r, d] = parseJson("tables.log");
    assert(r.code === 0, `exit ${r.code} ${r.err}`);
    const f = d.frequencies;
    assert(f.number_of_frequencies === 3 && f.number_of_imaginary_frequencies === 1 && f["most_negative_frequency_cm-1"] === -50,
      `frequencies ${JSON.stringify(f["frequencies_cm-1"])}`);
  });
  check("gaussian-parse-output-17", "7bea: an ONIOM(...) or ONIOM=(...) route gives its ONIOM word and Mixed (not split at its first '/'); a '/' between other words (td=(...)/6-31+g*) is no method/basis word: the SCF label and Standard basis of the first job, the route's", () => {
    put("l7a.log", [" Entering Gaussian System", " Initial command:", ...echo("#P oniom(b3lyp/6-31g*:hf/3-21g) freq"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", W), " Standard basis: 3-21G (6D, 7F)", " SCF Done:  E(RHF) =  -75.0000000000     A.U. after   10 cycles", NORMAL]);
    put("l7b.log", [" Entering Gaussian System", " Initial command:", ...echo("#P b3lyp td=(nstates=6,incore)/6-31+g* 5d test"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", W), " Standard basis: 6-31+G(d) (5D, 7F)", SCF, NORMAL]);
    put("l7c.log", [" Entering Gaussian System", " Initial command:", ...echo("#P oniom=(hf/3-21g:amber) opt"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", W), " SCF Done:  E(RHF) =  -75.0000000000     A.U. after   10 cycles", NORMAL]);
    put("l7d.log", [" Entering Gaussian System", " Initial command:", ...echo("#p td(full,sos,direct)/sto-5g test"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", W), " Standard basis: STO-5G (5D, 7F)", " SCF Done:  E(RHF) =  -75.1000000000     A.U. after   10 cycles", NORMAL,
      " Initial command:", ...echo("#p pbe1pbe/sto-3g test geom=check"), " Standard basis: STO-3G (5D, 7F)",
      " SCF Done:  E(RPBE1PBE) =  -75.2000000000     A.U. after   10 cycles", NORMAL]);
    const [ra, a] = parseJson("l7a.log"), [rb, b] = parseJson("l7b.log"), [rc, c] = parseJson("l7c.log"), [rd, d] = parseJson("l7d.log");
    assert(ra.code === 0 && rb.code === 0 && rc.code === 0 && rd.code === 0, `exit ${ra.code} ${rb.code} ${rc.code} ${rd.code}`);
    assert(a.method === "oniom(b3lyp/6-31g*:hf/3-21g)" && a.basis === "Mixed", `ONIOM: ${a.method} ${a.basis}`);
    assert(c.method === "oniom=(hf/3-21g:amber)" && c.basis === "Mixed", `ONIOM=: ${c.method} ${c.basis}`);
    assert(b.method === "RB3LYP" && b.basis === "6-31+G(d)", `td=(...)/basis: ${b.method} ${b.basis}`);
    assert(d.method === "RHF" && d.basis === "STO-5G", `the first job's: ${d.method} ${d.basis}`);
  });
  check("gaussian-parse-output-18", "8b55: values.md and Limits say what E(electronic) is for numerical-derivative, ONIOM, CASSCF and post-HF jobs and where the job's own energy is", () => {
    const v = readFileSync(join(PKG, "skills", "gaussian-parse-output", "references", "values.md"), "utf8");
    const s = readFileSync(join(PKG, "skills", "gaussian-parse-output", "SKILL.md"), "utf8");
    for (const row of ["| a numerical-derivative job", "| ONIOM | the SCF energy of the last sub-calculation", "| CASSCF |", "| post-HF (MP2"]) {
      assert(v.includes(row), `values.md lacks the row ${row}`);
    }
    assert(/\| the job's own energy of a numerical-derivative, ONIOM, CASSCF, post-HF or TD job/.test(s), "Limits lack the row");
  });
  check("gaussian-parse-output-19", "173d: a periodic log's translation vectors are no atoms; log_source stops on it and --write-geometry writes no .com (no Gaussian skill writes translation vectors)", () => {
    const tv = [...W, ["Tv", -2, 3.85, 0.0, 0.0], ["Tv", -2, 0.0, 3.85, 0.0], ["Tv", -2, 0.0, 0.0, 3.85]];
    const p = put("pbc.log", [" Entering Gaussian System", " Initial command:", ...echo("#P PBEPBE/6-31G(d) SP"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", tv), SCF, NORMAL]);
    const [r, d] = parseJson("pbc.log");
    assert(r.code === 0 && d.natoms === 3 && d.final_geometry.every((a) => a.symbol !== "X") && d.final_geometry_block_counts.translation_vectors === 3,
      `exit ${r.code} natoms ${d && d.natoms}`);
    const s = py(["try:", "    po.log_source(Path(sys.argv[1]))", "except ValueError as e:", "    print('ValueError', 'periodic' in str(e))"], [p]);
    assert(s.code === 0 && s.out.trim() === "ValueError True", `log_source: ${s.out}${s.err}`);
    const w = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" pbc.log --write-geometry --no-summary-file --quiet`]);
    assert(w.code === 1 && /The log is periodic \(PBC\)/.test(w.err) && !existsSync(join(tmp, "pbc_final_geometry.com")), `write: exit ${w.code} ${w.err}`);
  });
  check("gaussian-parse-output-20", "8c5d: an IRC step's lines '# OF POINTS ALONG THE PATH =  1' and '# OF STEPS =   3' are no route cards", () => {
    put("irc.log", [" Entering Gaussian System", " Initial command:", ...echo("#P HF/STO-3G IRC=(CalcFC,MaxPoints=2)"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", W), SCF, "   NET REACTION COORDINATE UP TO THIS POINT =    0.09918", "  # OF POINTS ALONG THE PATH =  1",
      "  # OF STEPS =   3", " Calculating another point on the path", ...block("Input orientation:", shifted(0.1)), SCF,
      "  # OF POINTS ALONG THE PATH =  2", "  # OF STEPS =   1", "", NORMAL]);
    const [r, d] = parseJson("irc.log");
    assert(r.code === 0 && d.all_route_cards.length === 1 && d.route === "#P HF/STO-3G IRC=(CalcFC,MaxPoints=2)", `exit ${r.code} cards ${d && JSON.stringify(d.all_route_cards)}`);
  });
  check("gaussian-parse-output-22", "3b7a: the .com of --write-geometry leaves out the log's Geom=Check and Guess=Read (it carries the coordinates and a new %chk) and the summary says so", () => {
    put("chk.log", [" Entering Gaussian System", " Initial command:", ...echo("# M062X/6-31g** opt(maxcycles=200) scf=xqc guess=read geom=check"),
      " Charge =  0 Multiplicity = 1", ...block("Input orientation:", W), SCF, "    Optimization completed.", NORMAL]);
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" chk.log --write-geometry --summary-output chk_s.txt --quiet`]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const route = readFileSync(join(tmp, "chk_final_geometry.com"), "utf8").split("\n").find((l) => l.startsWith("#"));
    assert(route === "# M062X/6-31g** opt(maxcycles=200) scf=xqc", `route ${route}`);
    const summary = readFileSync(join(tmp, "chk_s.txt"), "utf8");
    assert(/- Guess=Read left out of the route: /.test(summary) && /- Geom=Check left out of the route: the \.com carries the coordinates/.test(summary), "no summary notes");
  });
  check("gaussian-parse-output-21", "4192: system_scf_energies gives each SCF energy with the offset where its SCF Done line starts (its line index by counting newlines); the energies are unchanged", () => {
    const p = put("offsets.log", [" Entering Gaussian System", " Initial command:", ...echo("#P B3LYP/6-31G(d) Opt"), " Charge =  0 Multiplicity = 1",
      ...block("Input orientation:", W), " SCF Done:  E(RB3LYP) =  -76.4000000000     A.U. after   10 cycles",
      ...block("Input orientation:", shifted(0.1)), " SCF Done:  E(RB3LYP) =  -76.4100000000     A.U. after    8 cycles", NORMAL]);
    const r = py(["text = po.read_text(Path(sys.argv[1]))", "for e in po.system_scf_energies(text):",
      "    print(e['energy_hartree'], e['scf_cycles'], text.count(chr(10), 0, e['offset']), text[e['offset']:].startswith(' SCF Done:'))"], [p]);
    const lines = readFileSync(p, "utf8").split("\n");
    const at = lines.map((l, k) => (l.startsWith(" SCF Done:") ? k : -1)).filter((k) => k >= 0);
    assert(r.code === 0 && r.out.trim() === `-76.4 10 ${at[0]} True\n-76.41 8 ${at[1]} True`, `exit ${r.code} ${r.out}${r.err}`);
  });
} finally {
  report();
}
