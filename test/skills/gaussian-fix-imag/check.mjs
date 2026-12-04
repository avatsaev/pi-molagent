// gaussian-fix-imag: one check per fixed problem of its script (the problem id is in each description), and one
// guard of the user's choice (2026-12-02, A) that the displacement is done in the frame of the normal modes.
// Made-up water frequency logs are written here: Input and Standard orientations that differ (turned by 90 degrees
// about z), one imaginary mode of -150 cm^-1 given in the Standard frame.
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const S = join(skillDir("gaussian-fix-imag"), "scripts", "fix_imaginary.py");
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
  // Round 2: templates of any route and blocks (water, the atoms are not used), the log's route of a counterpoise job.
  const WAT = ["O    0.000000    0.000000    0.117300", "H    0.000000    0.757200   -0.469200", "H    0.000000   -0.757200   -0.469200"];
  const GEN = "O 0\n6-31G(d)\n****\nH 0\n6-31G\n****";
  const IOPS = "IOp(3/107=0150400000) IOp(3/108=0150400000)";
  const tpl = (name, link0, route, blocks = [], tail = "") => writeFileSync(join(tmp, name), [...link0, route, "", "template", "", "0 1", ...WAT, "",
    ...blocks.flatMap((b) => [b, ""]), tail].join("\n"));
  const text = (file) => readFileSync(join(tmp, file), "utf8");
  check("gaussian-fix-imag-6", "4f11: a route with IOp words gives the Opt step, then --Link1-- and a Freq step on the same %chk (Geom=AllCheck Guess=Read) that repeats them; a template's %NoSave (written %nosave or %nosave=) only in that last step; no IOp words: one Opt Freq route", () => {
    writeFileSync(join(tmp, "wiop.log"), log(`#P wB97XD/6-31G(d) ${IOPS} Opt Freq`, true));
    const r = fix(["--freq-output", "wiop.log", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const steps = text("wiop_imag150p0_plus_optfreq.com").split("--Link1--\n");
    assert(steps.length === 2, `steps: ${steps.length}`);
    const [r1, r2] = steps.map((s) => s.split("\n").find((l) => l.startsWith("#")));
    assert(r1 === `#P wB97XD/6-31G(d) ${IOPS} Opt` && r2 === `#P wB97XD/6-31G(d) ${IOPS} Freq Geom=AllCheck Guess=Read`, `routes: ${r1} / ${r2}`);
    assert(steps.every((s) => /^%chk=wiop_imag150p0_plus_optfreq\.chk$/m.test(s)) && rows("wiop_imag150p0_plus_optfreq.com").length === 3, "Link 0 or atoms");
    tpl("wns.com", ["%chk=x.chk", "%NoSave", "%mem=8GB", "%nprocshared=4"], `#P wB97XD/Gen ${IOPS} Opt`, [GEN]);
    const n = fix(["--freq-output", "wgen.log", "--template-input", "wns.com", "--output", "ns.com", "--write"]);
    assert(n.code === 0, `nosave: exit ${n.code} ${n.err.trim()}`);
    const [s1, s2] = text("ns.com").split("--Link1--\n");
    assert(!/^%nosave=?$/im.test(s1) && /^%nosave=?$/im.test(s2 || "") && (s2 || "").includes("****"), `nosave: ${text("ns.com")}`);
    const p = fix(["--freq-output", "w.log", "--output", "plain.com", "--write"]);
    assert(p.code === 0 && !text("plain.com").includes("--Link1--") && /Opt Freq$/m.test(text("plain.com")), "no IOp words: not one Opt Freq");
  });
  check("gaussian-fix-imag-7", "d717: a template's connectivity table is left out (the route written has no Geom=Connectivity), so the Gen basis is the first block after the atoms", () => {
    tpl("wcg.com", ["%chk=x.chk", "%mem=8GB", "%nprocshared=4"], "#P B3LYP/Gen Opt Geom=Connectivity", [" 1 2 1.0 3 1.0\n 2\n 3", GEN]);
    const r = fix(["--freq-output", "wgen.log", "--template-input", "wcg.com", "--output", "cg.com", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const c = text("cg.com");
    assert(!/^ ?1 2 1\.0 3 1\.0$/m.test(c) && /\d\n\nO 0\n6-31G\(d\)/.test(c) && /Left out the connectivity table of wcg\.com/.test(r.out), c);
  });
  check("gaussian-fix-imag-8", "18d8: a template's second job after --Link1-- is left out with a note naming its line", () => {
    tpl("wl.com", ["%chk=x.chk", "%mem=8GB", "%nprocshared=4"], "#P B3LYP/6-31G(d) Opt", [], "--Link1--\n%chk=x.chk\n#P B3LYP/6-31G(d) Freq Geom=AllCheck Guess=Read\n\n");
    const r = fix(["--freq-output", "w.log", "--template-input", "wl.com", "--output", "l1.com", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    assert(/wl\.com: left out everything from line \d+ \('--Link1--', a second job\) on/.test(r.out), r.out.trim().split("\n").slice(-3).join(" / "));
  });
  check("gaussian-fix-imag-9", "c57b: a Counterpoise= or Guess=Fragment route stops (the log's atoms carry no Fragment= numbers) instead of writing an input Gaussian cannot run", () => {
    writeFileSync(join(tmp, "wcp.log"), log("#P B3LYP/6-31G(d) Counterpoise=2 Opt Freq", true));
    const r = fix(["--freq-output", "wcp.log", "--write"]);
    assert(r.code === 1 && /needs each atom's Fragment= number/.test(r.err), `exit ${r.code} ${r.err.trim()}`);
    assert(!readdirSync(tmp).some((f) => f.startsWith("wcp_imag")), "an input was written");
  });
} finally {
  report();
}
