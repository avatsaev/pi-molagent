// gaussian-ir-raman: one check per fixed problem of its script (the problem id is in each description).
// Made-up Gaussian 16 frequency logs of water are written here, one frequency block of three modes, the values in
// Gaussian's F12.4 fields (asterisks when a value does not fit), Raman activities with their Depolar lines.
import { existsSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-ir-raman", "scripts", "ir_spectrum.py");
const tmp = tempDir("gaussian-ir-raman");
const field = (v) => { const s = v.toFixed(4).padStart(12); return s.length > 12 ? "*".repeat(12) : s; };
const vline = (label, vals) => ` ${label.padEnd(11)} --` + vals.map(field).join(" ".repeat(11));
const log = (route, ir, raman) => [" Entering Gaussian System", " " + "-".repeat(route.length), " " + route, " " + "-".repeat(route.length),
  " Charge =  0 Multiplicity = 1", " Harmonic frequencies (cm**-1), IR intensities (KM/Mole), Raman scattering",
  [1, 2, 3].map((k) => String(k).padStart(23)).join(""), ["A1", "A1", "B2"].map((k) => k.padStart(23)).join(""),
  vline("Frequencies", [1713.0756, 3727.5226, 3849.2591]), vline("Red. masses", [1.0829, 1.0457, 1.0816]),
  vline("Frc consts", [1.8724, 8.5604, 9.4419]), vline("IR Inten", ir),
  ...(raman ? [vline("Raman Activ", raman), vline("Depolar (P)", [0.3339, 0.331, 0.3336]), vline("Depolar (U)", [0.5006, 0.4974, 0.5003])] : []),
  "  Atom  AN      X      Y      Z        X      Y      Z        X      Y      Z",
  "     1   8     0.00   0.00   0.07     0.00   0.00  -0.05     0.00   0.07   0.00",
  "     2   1     0.00   0.43  -0.56     0.00   0.58   0.40     0.00  -0.56  -0.42",
  "     3   1     0.00  -0.43  -0.56     0.00  -0.58   0.40     0.00  -0.56   0.42",
  " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n");
const IR = [75.7349, 1.772, 15.3815];
writeFileSync(join(tmp, "raman.log"), log("#P B3LYP/6-31G(d) Freq=Raman", IR, [12345678.9, 107768.8074, 8190118.4246]));
writeFileSync(join(tmp, "irover.log"), log("#P B3LYP/6-31G(d) Freq", [12345678.9, 1.772, 15.3815], null));
writeFileSync(join(tmp, "w.log"), log("#P B3LYP/6-31G(d) Freq", IR, null));
writeFileSync(join(tmp, "rhf.log"), log("#P RHF/6-31G(d) Freq", IR, null));
writeFileSync(join(tmp, "uhf.log"), log("#P UHF/6-31G(d) Freq", IR, null));
writeFileSync(join(tmp, "nosection_db.txt"), "# factors without the section line\nB3LYP | 6-31G* | 0.9550 | 6-31G(d) | my_fit\n");
const ir = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", ...args]);
const rows = (file) => readFileSync(join(tmp, file), "utf8").split("\n").filter((l) => /^\s+\d+\s/.test(l)).map((l) => l.trim().split(/\s+/));
const scale = (r) => (r.out.split("\n").find((l) => l.startsWith("Scale factor :")) || "").trim();

try {
  check("gaussian-ir-raman-1", "86ad: a Raman activity Gaussian printed as ************ stays on its own mode (no later value moves); an IR intensity so printed stops with one ERROR line", () => {
    const r = ir(["raman.log", "--write-activity-table"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const raman = rows("raman_ir_sticks.dat").map((t) => t[6]);
    assert(JSON.stringify(raman) === JSON.stringify(["************", "107768.80740000", "8190118.42460000"]), `Raman column ${JSON.stringify(raman)}`);
    const act = rows("raman_ir_raman_activity.txt")[0];
    assert(act[4] === "************" && act[6] === "yes", `activity row 1: ${act.join(" ")}`);
    const o = ir(["irover.log"]);
    assert(o.code === 1 && /^ERROR: Gaussian printed \*{12} for the frequency or IR intensity of mode 1/m.test(o.err) && !/Traceback/.test(o.err),
      `IR overflow: exit ${o.code} ${o.err.trim()}`);
    assert(!existsSync(join(tmp, "irover_ir_sticks.dat")), "IR overflow: a sticks file was written");
  });
  check("gaussian-ir-raman-2", "fd1f: the R/U prefix is stripped from HF too: RHF/6-31G(d) and UHF/6-31G(d) get HF/6-31G* 0.899 from the database", () => {
    for (const name of ["rhf.log", "uhf.log"]) {
      const r = ir([name, "--use-scaling-factor"]);
      assert(r.code === 0 && scale(r) === "Scale factor : 0.899 (vibrational_scaling.txt: NIST_CCCBDB_vibscalejustx)", `${name}: exit ${r.code} '${scale(r)}' ${r.err.trim()}`);
    }
  });
  check("gaussian-ir-raman-3", "200d: a --scaling-db file that does not exist is the only database tried: not found, no scaling (not the bundled factor)", () => {
    const r = ir(["w.log", "--use-scaling-factor", "--scaling-db", "missing_db.txt"]);
    assert(r.code === 0 && scale(r) === "Scale factor : 1.0 (scaling database not found (missing_db.txt); no scaling applied)", `exit ${r.code} '${scale(r)}' ${r.err.trim()}`);
  });
  check("gaussian-ir-raman-4", "1932: a scaling database that exists without [vibrational_scaling_factors] entries is reported as having no entries, not as not found", () => {
    const r = ir(["w.log", "--use-scaling-factor", "--scaling-db", "nosection_db.txt"]);
    assert(r.code === 0 && scale(r) === "Scale factor : 1.0 (scaling database has no entries (nosection_db.txt); no scaling applied)", `exit ${r.code} '${scale(r)}'`);
  });
  check("gaussian-ir-raman-5", "e414: a user mistake gives one ERROR line and exit 1, not a Python traceback or nan numbers (--step 0, --x-max inf, --scale-factor nan, a missing log)", () => {
    for (const [args, msg] of [[["w.log", "--step", "0"], "ERROR: step must be positive"], [["w.log", "--x-max", "inf"], "ERROR: x-max must be a finite number"],
      [["w.log", "--scale-factor", "nan"], "ERROR: scale factor must be a finite number"], [["nope.log"], "ERROR: Input file not found: nope.log"]]) {
      const r = ir(args);
      assert(r.code === 1 && r.err.trim() === msg, `${args.join(" ")}: exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    }
  });
  check("gaussian-ir-raman-6", "9b5a: --help names the database the script reads (data/vibrational_scaling.txt), not vibrational_scaling_factors.txt", () => {
    const r = ir(["--help"]);
    const text = r.out.replace(/\s+/g, " ");
    assert(r.code === 0 && text.includes("data/vibrational_scaling.txt") && !text.includes("vibrational_scaling_factors"), `exit ${r.code}: ${text.slice(0, 200)}`);
  });
} finally {
  report();
  rmSync(tmp, { recursive: true, force: true });
}
