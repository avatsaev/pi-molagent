// gaussian-deltae: one check per fixed problem of its script (the problem id is in each description).
// Made-up inputs of a water dimer are written here: a Gaussian 16 log with %Nproc=64 and %Mem=10GB, the route between
// dash lines followed by overlay lines, title and Symbolic Z-matrix as a real log has them, and an Input and a
// Standard orientation that differ (the dimer turned by 90 degrees about z); .com and .xyz files.
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-deltae", "scripts", "deltae_workflow.py");
const tmp = tempDir("gaussian-deltae");
const given = [["O", 8, -1.551007, -0.11452, 0.0], ["H", 1, -1.934259, 0.762503, 0.0], ["H", 1, -0.599677, 0.040712, 0.0],
  ["O", 8, 1.350625, 0.111469, 0.0], ["H", 1, 1.680398, -0.373741, -0.758561], ["H", 1, 1.680398, -0.373741, 0.758561]];
const turned = given.map(([e, z, x, y, w]) => [e, z, y, -x, w]);
const dash = " " + "-".repeat(69);
const block = (head, atoms) => [`                          ${head}:`, dash, " Center     Atomic      Atomic             Coordinates (Angstroms)",
  " Number     Number       Type             X           Y           Z", dash,
  ...atoms.map(([, z, x, y, w], k) => `      ${k + 1}          ${z}           0        ${x.toFixed(6)}    ${y.toFixed(6)}    ${w.toFixed(6)}`), dash];
const log = (routeLines) => [" Entering Gaussian System, Link 0=g16", " %chk=wd.chk", " %Nproc=64", " Will use up to   64 processors via shared memory.",
  " %Mem=10GB", " " + "-".repeat(34), ...routeLines.map((l) => " " + l), " " + "-".repeat(34), " 1/18=20,19=15,26=3,38=1/1,3;", " 99//99;",
  " ---", " wd", " ---", " Symbolic Z-matrix:", " Charge =  0 Multiplicity = 1", ...given.map(([e, , x, y, w]) => ` ${e}   ${x}   ${y}   ${w}`), " ",
  ...block("Input orientation", given), ...block("Standard orientation", turned), "    Optimization completed.",
  " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n");
const atoms = (rows) => rows.map(([e, , x, y, w]) => `${e}  ${x.toFixed(6)}  ${y.toFixed(6)}  ${w.toFixed(6)}`);
const com = (route, lines) => ["%chk=wd.chk", "%mem=8GB", "%nprocshared=4", route, "", "water dimer", "", "0 1", ...lines, "", ""].join("\n");
writeFileSync(join(tmp, "wd.log"), log(["#P B3LYP/6-31G(d) Opt"]));
writeFileSync(join(tmp, "wd.xyz"), ["6", "water dimer", ...atoms(given), ""].join("\n"));
writeFileSync(join(tmp, "trunc.xyz"), ["6", "water dimer", ...atoms(given).slice(0, 5), ""].join("\n"));
writeFileSync(join(tmp, "freeze.com"), com("#P B3LYP/6-31G(d) Opt", given.map(([e, , x, y, w], k) => `${e}  ${k < 3 ? "-1" : "0"}  ${x}  ${y}  ${w}`)));
writeFileSync(join(tmp, "mixed.com"), com("#P B3LYP/6-31G(d) Opt", [atoms(given)[0], "H 1 0.96", "H 1 0.96 2 104.5"]));
writeFileSync(join(tmp, "iop.com"), com("#p wb97xd/6-31g(d,p) IOP(3/107=0114400000) IOP (3/108=0114400000)", atoms(given)));
writeFileSync(join(tmp, "iso.com"), com("#P B3LYP/6-31G(d) Opt", given.map(([e, , x, y, w], k) => `${e === "H" && k < 3 ? "H(Iso=2)" : e}  ${x}  ${y}  ${w}`)));
const F = ["--fragment", "A:1-3", "--fragment", "B:4-6"];
const de = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", ...args]);
const text = (f) => readFileSync(join(tmp, f), "utf8");
const route = (f) => text(f).split("\n").find((l) => l.startsWith("#"));
const coords = (f) => text(f).split("\n").filter((l) => /^[A-Z][a-z]?\s+-?\d+\.\d+\s+-?\d+\.\d+\s+-?\d+\.\d+$/.test(l.trim()))
  .map((l) => l.trim().split(/\s+/).slice(1).map(Number));

try {
  check("gaussian-deltae-1", "87ac: the route of a log is its route card, not the card with the dash line, the overlay lines, the title and the Z-matrix rows", () => {
    const r = de(["--complex-output", "wd.log", ...F, "--output-prefix", "r87", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    for (const f of ["r87_deltaE_complex_sp.com", "r87_deltaE_A_sp.com", "r87_deltaE_B_sp.com"]) {
      assert(route(f) === "#P B3LYP/6-31G(d) SP", `${f}: ${(route(f) || "").slice(0, 120)}`);
    }
  });
  check("gaussian-deltae-2", "c1ec: %mem/%nprocshared come from the user or the source (%Nproc counts); none: --write stops instead of writing 24GB and this machine's cores", () => {
    const r = de(["--complex-output", "wd.log", ...F, "--output-prefix", "rc1", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const c = text("rc1_deltaE_A_sp.com");
    assert(/^%mem=10GB$/m.test(c) && /^%nprocshared=64$/m.test(c), `link0: ${c.split("#")[0].trim()}`);
    const n = de(["--complex-input", "wd.xyz", "--method", "B3LYP", "--basis", "6-31G(d)", ...F, "--output-prefix", "rc2", "--confirm-fragments", "--write"]);
    assert(n.code === 1 && /give --mem and --nprocshared/.test(n.err), `no resources: exit ${n.code} ${n.err.trim()}`);
    assert(!readdirSync(tmp).some((f) => f.startsWith("rc2_")), "files were written without resources");
  });
  check("gaussian-deltae-3", "71a7: the geometry of a log is its last as-given (Input) orientation, read by gaussian-parse-output, not the Standard orientation", () => {
    const r = de(["--complex-output", "wd.log", ...F, "--output-prefix", "r71", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const got = coords("r71_deltaE_complex_sp.com");
    assert(got.length === 6 && got.every((p, a) => p.every((v, k) => Math.abs(v - given[a][2 + k]) < 1e-6)), `rows: ${JSON.stringify(got)}`);
  });
  check("gaussian-deltae-4", "908b: a .com's atoms are read by molio: freeze flags are no coordinate, and a Z-matrix line stops instead of a one-atom complex", () => {
    const r = de(["--complex-input", "freeze.com", ...F, "--output-prefix", "r90", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const got = coords("r90_deltaE_complex_sp.com");
    assert(got.length === 6 && got.every((p, a) => p.every((v, k) => Math.abs(v - given[a][2 + k]) < 1e-6)), `rows: ${JSON.stringify(got)}`);
    const m = de(["--complex-input", "mixed.com", "--fragment", "A:1", "--output-prefix", "r91", "--confirm-fragments", "--write"]);
    assert(m.code === 1 && /^ERROR: a Z-matrix/m.test(m.err), `mixed: exit ${m.code} ${m.err.trim()}`);
    assert(!existsSync(join(tmp, "r91_deltaE_complex_sp.com")), "an input was written from a Z-matrix .com");
  });
  check("gaussian-deltae-5", "d744: an .xyz with fewer atom lines than its count stops instead of a smaller complex", () => {
    const r = de(["--complex-input", "trunc.xyz", "--method", "B3LYP", "--basis", "6-31G(d)", "--fragment", "A:1-3", "--fragment", "B:4-5",
      "--mem", "8GB", "--nprocshared", "4", "--output-prefix", "rd7", "--confirm-fragments", "--write"]);
    assert(r.code === 1 && /lists 6 atoms but the file ends first/.test(r.err), `exit ${r.code} ${r.err.trim()}`);
    assert(!existsSync(join(tmp, "rd7_deltaE_complex_sp.com")), "an input was written");
  });
  check("gaussian-deltae-6", "464c: a missing file is named with what is wrong, not only its name", () => {
    const r = de(["--complex-input", "nope.xyz", ...F]);
    assert(r.code === 1 && /^ERROR: \[Errno 2\] No such file or directory: 'nope\.xyz'$/m.test(r.err), `exit ${r.code} ${r.err.trim()}`);
  });
  check("gaussian-deltae-7", "f457: --method/--basis replace the method/basis word only, not every route word with a slash (an IOp value stays)", () => {
    const r = de(["--complex-input", "iop.com", ...F, "--method", "wB97XD", "--basis", "6-31G(d,p)", "--output-prefix", "rf4", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const rt = route("rf4_deltaE_complex_sp.com");
    assert(rt === "#P wB97XD/6-31G(d,p) IOP(3/107=0114400000) IOP (3/108=0114400000) SP", `route: ${rt}`);
  });
  check("gaussian-deltae-8", "the user's decision of 2026-12-02 (atom options): the options of a .com atom (H(Iso=2)) are written back, Fragment=n after them in a counterpoise input, and optimized fragments that differ in them are no longer one job", () => {
    const labels = (f) => text(f).split("\n").filter((l) => /^\S+\s+-?\d+\.\d+\s+-?\d+\.\d+\s+-?\d+\.\d+$/.test(l.trim())).map((l) => l.trim().split(/\s+/)[0]);
    const r = de(["--complex-input", "iso.com", ...F, "--output-prefix", "ri1", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    assert(labels("ri1_deltaE_complex_sp.com").join(" ") === "O H(Iso=2) H(Iso=2) O H H", `complex: ${labels("ri1_deltaE_complex_sp.com").join(" ")}`);
    assert(labels("ri1_deltaE_A_sp.com").join(" ") === "O H(Iso=2) H(Iso=2)", `fragment A: ${labels("ri1_deltaE_A_sp.com").join(" ")}`);
    const c = de(["--complex-input", "iso.com", ...F, "--mode", "counterpoise", "--output-prefix", "ri2", "--confirm-fragments", "--write"]);
    assert(c.code === 0, `counterpoise: exit ${c.code} ${c.err.trim()}`);
    const cl = labels("ri2_counterpoise.com").join(" ");
    assert(cl === "O(Fragment=1) H(Iso=2,Fragment=1) H(Iso=2,Fragment=1) O(Fragment=2) H(Fragment=2) H(Fragment=2)", `counterpoise: ${cl}`);
    const o = de(["--complex-input", "iso.com", ...F, "--mode", "optimized-fragments", "--output-prefix", "ri3", "--confirm-fragments", "--write"]);
    assert(o.code === 0 && existsSync(join(tmp, "ri3_deltaE_A_opt.com")) && existsSync(join(tmp, "ri3_deltaE_B_opt.com")),
      `optimized fragments: exit ${o.code}, files ${readdirSync(tmp).filter((f) => f.startsWith("ri3_")).join(" ")}`);
  });
} finally {
  report();
}
