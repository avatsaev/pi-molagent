// gaussian-tuned-omega: one check per fixed problem of its script (the problem id is in each description), and one
// guard that the fix-imag stage moves the geometry in the frame of the normal modes (the Standard orientation).
// Made-up water files are written here: logs whose Input and Standard orientations differ (turned by 90 degrees
// about z), a tuned frequency log with one imaginary mode of -150 cm^-1 given in the Standard frame, one with a real
// 25 cm^-1 mode, a log without %mem/%nproc, a Z-matrix input and a tuned template.
import { existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const S = join(skillDir("gaussian-tuned-omega"), "scripts", "tuned_omega.py");
const tmp = tempDir("gaussian-tuned-omega");
const IOP = "IOP(3/107=0157300000) IOP(3/108=0157300000)";
const given = [[8, 0, 0, 0.1173], [1, 0, 0.7572, -0.4692], [1, 0, -0.7572, -0.4692]];
const turned = given.map(([z, x, y, w]) => [z, y, -x, w]);
const mode = [[0, 0.07, 0], [0, -0.56, 0.43], [0, -0.56, -0.43]];
const block = (head, atoms) => [`                          ${head}:`, " " + "-".repeat(69), " Center     Atomic      Atomic             Coordinates (Angstroms)",
  " Number     Number       Type             X           Y           Z", " " + "-".repeat(69),
  ...atoms.map(([z, x, y, w], k) => `      ${k + 1}          ${z}           0        ${x.toFixed(6)}    ${y.toFixed(6)}    ${w.toFixed(6)}`), " " + "-".repeat(69)];
const log = (route, { link0 = true, freq = null } = {}) => [" Entering Gaussian System", " %chk=w.chk", ...(link0 ? [" %Nproc=8", " %Mem=10GB"] : []),
  " " + "-".repeat(34), ` ${route}`, " " + "-".repeat(34), " Charge =  0 Multiplicity = 1", ...block("Input orientation", given),
  ...block("Standard orientation", turned), "    Optimization completed.",
  ...(freq === null ? [] : ["                      1", "                      A", ` Frequencies --   ${freq.toFixed(4)}`, " Red. masses --      1.0823",
    "  Atom  AN      X      Y      Z", ...mode.map((v, a) => `     ${a + 1}   ${given[a][0]}  ${v.map((c) => c.toFixed(2).padStart(5)).join("  ")}`)]),
  " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n");
writeFileSync(join(tmp, "w_opt.log"), log("# wB97XD/6-31G(d) Opt"));
writeFileSync(join(tmp, "w_nores.log"), log("# wB97XD/6-31G(d) Opt", { link0: false }));
writeFileSync(join(tmp, "w_freq.log"), log(`#P wB97XD/6-31G(d) ${IOP} Freq`, { freq: -150 }));
writeFileSync(join(tmp, "w_lowreal.log"), log(`#P wB97XD/6-31G(d) ${IOP} Freq`, { freq: 25 }));
const com = (name, route, atoms) => writeFileSync(join(tmp, name), ["%chk=w.chk", "%mem=8GB", "%nprocshared=4", route, "", "water", "", "0 1", ...atoms, "", ""].join("\n"));
com("wt.com", `#P wB97XD/6-31G(d) ${IOP} Opt`, ["O 0.0 0.0 0.1173", "H 0.0 0.7572 -0.4692", "H 0.0 -0.7572 -0.4692"]);
com("w_zmat.com", "# wB97XD/6-31G(d) Opt", ["O", "H 1 0.96", "H 1 0.96 2 104.5"]);
mkdirSync(join(tmp, "sub"));
writeFileSync(join(tmp, "sub", "w_freq.log"), readFileSync(join(tmp, "w_freq.log")));
writeFileSync(join(tmp, "sub", "wt.com"), readFileSync(join(tmp, "wt.com")));
const omega = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", ...args]);
const rows = (file) => readFileSync(join(tmp, file), "utf8").split("\n").filter((l) => /^[A-Z][a-z]?\s+-?\d+\.\d+\s+-?\d+\.\d+\s+-?\d+\.\d+$/.test(l.trim()))
  .map((l) => l.trim().split(/\s+/).slice(1).map(Number));
const near = (got, want) => got.length === want.length && got.every((p, a) => p.every((v, k) => Math.abs(v - want[a][k]) < 1e-6));
const command = (out) => (out.split("Commands / next-step commands:")[1] || "").split("\n")[1]?.trim() ?? "";

try {
  check("gaussian-tuned-omega-1", "29d6: the TDDFT command calls gaussian-tddft's excited_state.py of this package with python3, with options that script has", () => {
    const r = omega(["--stage", "tddft-command", "--tuned-freq-output", "w_freq.log", "--template-input", "wt.com"]);
    const cmd = command(r.out);
    const [py, script] = cmd.split(" ");
    assert(r.code === 0 && py === "python3" && existsSync(script) && realpathSync(script) === realpathSync(join(skillDir("gaussian-tddft"), "scripts", "excited_state.py")), `exit ${r.code}: ${cmd}`);
    const help = run("python3", [script, "--help"]).out;
    const missing = (cmd.match(/--[a-z-]+/g) || []).filter((o) => !help.includes(o));
    assert(missing.length === 0 && !/2-4/.test(r.out + r.err), `options gaussian-tddft lacks: ${missing.join(" ")}; ${r.out.trim()}`);
  });
  check("gaussian-tuned-omega-2", "3848: the TDDFT command names the log and the template by the paths given, so it runs from the same folder", () => {
    const r = omega(["--stage", "tddft-command", "--tuned-freq-output", "sub/w_freq.log", "--template-input", "sub/wt.com"]);
    const cmd = command(r.out);
    assert(r.code === 0 && cmd.includes("--optimized-output sub/w_freq.log") && cmd.includes("--template-input sub/wt.com"), `exit ${r.code}: ${cmd}`);
  });
  check("gaussian-tuned-omega-3", "98f6: fix-imag on a log without normal modes stops with an ERROR line instead of 'No significant imaginary frequency found'", () => {
    const r = omega(["--stage", "fix-imag", "--tuned-freq-output", "w_opt.log", "--template-input", "wt.com", "--write"]);
    assert(r.code === 2 && /^ERROR: Could not parse any Gaussian frequency normal modes/m.test(r.err) && !/No significant imaginary/.test(r.out), `exit ${r.code} ${r.out.trim()} ${r.err.trim()}`);
  });
  check("gaussian-tuned-omega-4", "40bf: an --imag-threshold above 0 takes no real mode: a log whose lowest mode is +25 cm^-1 gives no displaced input", () => {
    const r = omega(["--stage", "fix-imag", "--tuned-freq-output", "w_lowreal.log", "--template-input", "wt.com", "--imag-threshold", "50", "--write"]);
    assert(r.code === 0 && /No significant imaginary frequency found/.test(r.out), `exit ${r.code} ${r.out.trim()} ${r.err.trim()}`);
    assert(!readdirSync(tmp).some((f) => f.startsWith("w_lowreal_imag")), "an input displaced along a real mode was written");
  });
  check("gaussian-tuned-omega-5", "59dc: a Z-matrix source stops with molio's message instead of a tuning input of garbage coordinates", () => {
    const r = omega(["--stage", "prepare-tuning-input", "--source", "w_zmat.com", "--write"]);
    assert(r.code === 2 && /^ERROR: .*Z-matrix/m.test(r.err), `exit ${r.code} ${r.out.trim()} ${r.err.trim()}`);
    assert(!existsSync(join(tmp, "w_zmat_wt.com")), "a tuning input was written");
  });
  check("gaussian-tuned-omega-6", "05a5: the geometry of a log is its last as-given (Input) orientation, read by gaussian-parse-output, not the Standard one", () => {
    const r = omega(["--stage", "prepare-tuning-input", "--source", "w_opt.log", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const got = rows("w_opt_wt.com");
    assert(near(got, given.map(([, x, y, z]) => [x, y, z])), `rows: ${JSON.stringify(got)}`);
  });
  check("gaussian-tuned-omega-7", "7701: %mem/%nprocshared come from the user or the starting file (%Nproc counts); none: --write stops instead of an input without them", () => {
    const r = omega(["--stage", "prepare-tuning-input", "--source", "w_opt.log", "--write"]);
    const c = readFileSync(join(tmp, "w_opt_wt.com"), "utf8");
    assert(r.code === 0 && /^%mem=10GB$/m.test(c) && /^%nprocshared=8$/m.test(c), `link0: ${c.split("#")[0].trim()}`);
    const n = omega(["--stage", "prepare-tuning-input", "--source", "w_nores.log", "--write"]);
    assert(n.code === 2 && /give --mem and --nprocshared/.test(n.err), `no resources: exit ${n.code} ${n.err.trim()}`);
    assert(!existsSync(join(tmp, "w_nores_wt.com")), "an input was written without resources");
  });
  check("gaussian-tuned-omega-8", "guard: fix-imag moves the geometry in the frame of the normal modes (the Standard orientation): direction -1 gives new = old - vector", () => {
    const r = omega(["--stage", "fix-imag", "--tuned-freq-output", "w_freq.log", "--template-input", "wt.com", "--direction", "-1", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const got = rows("w_freq_imag150.0_minus_tuned_opt.com");
    assert(near(got, turned.map(([, x, y, z], a) => [x - mode[a][0], y - mode[a][1], z - mode[a][2]])), `rows: ${JSON.stringify(got)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
  report();
}
