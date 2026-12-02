// gaussian-fix-imag: one check per fixed problem of its script (the problem id is in each description), and one
// guard of the user's choice (2026-12-02, A) that the displacement is done in the frame of the normal modes.
// Made-up water frequency logs are written here: Input and Standard orientations that differ (turned by 90 degrees
// about z), one imaginary mode of -150 cm^-1 given in the Standard frame.
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-fix-imag", "scripts", "fix_imaginary.py");
const tmp = tempDir("gaussian-fix-imag");
const given = [[8, 0, 0, 0.1173], [1, 0, 0.7572, -0.4692], [1, 0, -0.7572, -0.4692]];
const turned = given.map(([z, x, y, w]) => [z, y, -x, w]);
const mode = [[0, 0.07, 0], [0, -0.56, 0.43], [0, -0.56, -0.43]];
const block = (head, atoms) => [`                          ${head}:`, " " + "-".repeat(69), " Center     Atomic      Atomic             Coordinates (Angstroms)",
  " Number     Number       Type             X           Y           Z", " " + "-".repeat(69),
  ...atoms.map(([z, x, y, w], k) => `      ${k + 1}          ${z}           0        ${x.toFixed(6)}    ${y.toFixed(6)}    ${w.toFixed(6)}`), " " + "-".repeat(69)];
const log = (route, link0) => [" Entering Gaussian System", " %chk=w.chk", ...(link0 ? [" %Nproc=8", " %Mem=10GB"] : []), " " + "-".repeat(34), ` ${route}`,
  " " + "-".repeat(34), " Charge =  0 Multiplicity = 1", ...block("Input orientation", given), ...block("Standard orientation", turned), "    Optimization completed.",
  "                      1", "                      A", " Frequencies --   -150.0000", " Red. masses --      1.0823", "  Atom  AN      X      Y      Z",
  ...mode.map((v, a) => `     ${a + 1}   ${given[a][0]}  ${v.map((c) => c.toFixed(2).padStart(5)).join("  ")}`),
  " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n");
writeFileSync(join(tmp, "w.log"), log("#P B3LYP/6-31G(d) Opt Freq", true));
writeFileSync(join(tmp, "wgen.log"), log("#P B3LYP/Gen Opt Freq", true));
writeFileSync(join(tmp, "wnolink.log"), log("#P B3LYP/6-31G(d) Opt Freq", false));
const fix = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", ...args]);
const rows = (file) => readFileSync(join(tmp, file), "utf8").split("\n").filter((l) => /^[A-Z][a-z]?\s+-?\d+\.\d+\s+-?\d+\.\d+\s+-?\d+\.\d+$/.test(l.trim()))
  .map((l) => l.trim().split(/\s+/).slice(1).map(Number));

try {
  check("gaussian-fix-imag-1", "3b76: a 'B3LYP/Gen' route without --template-input stops (the basis block is not in the log) instead of writing an input without it", () => {
    const r = fix(["--freq-output", "wgen.log", "--write"]);
    assert(r.code === 1 && /Gen\/GenECP/.test(r.err), `exit ${r.code} ${r.out.trim().split("\n").pop()} ${r.err.trim()}`);
    assert(!readdirSync(tmp).some((f) => f.startsWith("wgen_imag")), "an input was written");
  });
  check("gaussian-fix-imag-2", "865a: a wrong --direction gives one ERROR line, not a Python traceback", () => {
    const r = fix(["--freq-output", "w.log", "--direction", "sideways", "--write"]);
    assert(r.code === 1 && /^ERROR: direction must be/m.test(r.err) && !/Traceback/.test(r.err), `exit ${r.code} ${r.err.trim()}`);
  });
  check("gaussian-fix-imag-3", "ccd7: %mem/%nprocshared come from the user or the source (%Nproc counts); none: --write stops instead of an input without them", () => {
    const r = fix(["--freq-output", "w.log", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const c = readFileSync(join(tmp, "w_imag150p0_plus_optfreq.com"), "utf8");
    assert(/^%mem=10GB$/m.test(c) && /^%nprocshared=8$/m.test(c), `link0: ${c.split("#")[0].trim()}`);
    const n = fix(["--freq-output", "wnolink.log", "--write"]);
    assert(n.code === 1 && /give --mem and --nprocshared/.test(n.err), `no resources: exit ${n.code} ${n.err.trim()}`);
    assert(!existsSync(join(tmp, "wnolink_imag150p0_plus_optfreq.com")), "an input was written without resources");
  });
  check("gaussian-fix-imag-4", "guard of the user's choice (A): the geometry is moved in the frame of the normal modes (the Standard orientation): direction -1 gives new = old - vector", () => {
    const r = fix(["--freq-output", "w.log", "--direction", "-1", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const got = rows("w_imag150p0_minus_optfreq.com");
    const want = turned.map(([, x, y, z], a) => [x - mode[a][0], y - mode[a][1], z - mode[a][2]]);
    assert(got.length === 3 && got.every((p, a) => p.every((v, k) => Math.abs(v - want[a][k]) < 1e-6)), `rows: ${JSON.stringify(got)}`);
  });
  check("gaussian-fix-imag-5", "745d: a log route '# PBE1PBE/6-31G(d) Opt Freq' gives a displaced input '#P PBE1PBE/6-31G(d) Opt Freq' (was '#P BE1PBE')", () => {
    writeFileSync(join(tmp, "wpbe.log"), log("# PBE1PBE/6-31G(d) Opt Freq", true));
    const r = fix(["--freq-output", "wpbe.log", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const route = readFileSync(join(tmp, "wpbe_imag150p0_plus_optfreq.com"), "utf8").split("\n").find((l) => l.startsWith("#"));
    assert(route === "#P PBE1PBE/6-31G(d) Opt Freq", `route: ${route}`);
  });
} finally {
  report();
}
