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
} finally {
  report();
}
