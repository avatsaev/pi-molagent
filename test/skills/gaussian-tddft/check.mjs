// gaussian-tddft: one check per fixed problem of its script (the problem id is in each description).
// Made-up inputs of water are written here: an optimization log (Input and Standard orientations differ, %Nproc and
// %Mem, a frequency job with one imaginary mode), a .com with freeze flags, a Z-matrix .com, a .com without resources.
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-tddft", "scripts", "excited_state.py");
const tmp = tempDir("gaussian-tddft");
const given = [[8, 0, 0, 0.1173], [1, 0, 0.7572, -0.4692], [1, 0, -0.7572, -0.4692]];
const turned = given.map(([z, x, y, w]) => [z, y, -x, w]);
const block = (head, atoms) => [`                          ${head}:`, " ---------------------------------------------------------------------",
  " Center     Atomic      Atomic             Coordinates (Angstroms)", " Number     Number       Type             X           Y           Z",
  " ---------------------------------------------------------------------",
  ...atoms.map(([z, x, y, w], k) => `      ${k + 1}          ${z}           0        ${x.toFixed(6)}    ${y.toFixed(6)}    ${w.toFixed(6)}`),
  " ---------------------------------------------------------------------"];
const log = (freq) => [" Entering Gaussian System", " %chk=water_opt.chk", " %Nproc=64", " %Mem=10GB", " ----------------------------",
  " #P wB97XD/6-31G(d) Opt Freq", " ----------------------------", " Charge =  0 Multiplicity = 1", ...block("Input orientation", given),
  ...block("Standard orientation", turned), "    Optimization completed.", ...(freq ? [` Frequencies --   ${freq}   1650.0000   3800.0000`] : []),
  " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n");
writeFileSync(join(tmp, "w_opt.log"), log(null));
writeFileSync(join(tmp, "wi_opt.log"), log("-50.0000"));
const com = (name, res, lines) => writeFileSync(join(tmp, name), [...(res ? ["%mem=8GB", "%nprocshared=4"] : []), "#P wB97XD/6-31G(d) Opt", "", "water", "", "0 1", ...lines, "", ""].join("\n"));
com("wflag.com", true, ["O1  -1   0.000000    0.000000    0.117300", "H2   0   0.000000    0.757200   -0.469200", "H3   0   0.000000   -0.757200   -0.469200"]);
com("wzmat.com", true, ["O", "H 1 0.96", "H 1 0.96 2 104.5"]);
com("wnores.com", false, ["O 0.0 0.0 0.1173", "H 0.0 0.7572 -0.4692", "H 0.0 -0.7572 -0.4692"]);
const td = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", ...args]);
const atomRows = (file) => readFileSync(join(tmp, file), "utf8").split("\n").filter((l) => /^\S+\s+-?\d+\.\d+\s+-?\d+\.\d+\s+-?\d+\.\d+$/.test(l.trim()));
const near = (rows, ref) => rows.length === ref.length && rows.every((l, k) => l.trim().split(/\s+/).slice(1).map(Number).every((v, i) => Math.abs(v - ref[k][i + 1]) < 1e-6));

try {
  check("gaussian-tddft-1", "a78b: a .com's atoms are read by molio: freeze flags leave the coordinates as written, a Z-matrix stops instead of becoming garbage", () => {
    const r = td(["--input-com", "wflag.com", "--request", "UV", "--no-related-output", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const rows = atomRows("wflag_td_singlets_n30_vertical.com");
    assert(near(rows, given), `rows: ${rows.join(" / ")}`);
    const z = td(["--input-com", "wzmat.com", "--request", "UV", "--no-related-output", "--write"]);
    assert(z.code === 2 && /Z-matrix/.test(z.err), `Z-matrix: exit ${z.code} ${z.out.trim().slice(0, 120)} ${z.err.trim()}`);
  });
  check("gaussian-tddft-2", "6bae: %mem/%nprocshared come from the user or the source (%Nproc counts); none: --write stops instead of writing 32GB and 8 cores", () => {
    const r = td(["--optimized-output", "w_opt.log", "--request", "UV", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const c = readFileSync(join(tmp, "w_opt_td_singlets_n30_vertical.com"), "utf8");
    assert(/^%mem=10GB$/m.test(c) && /^%nprocshared=64$/m.test(c), `link0: ${c.split("#")[0].trim()}`);
    const n = td(["--input-com", "wnores.com", "--request", "UV", "--no-related-output", "--write"]);
    assert(n.code === 2 && /give --mem and --nprocshared/.test(n.err), `no resources: exit ${n.code} ${n.err.trim()}`);
    assert(!readdirSync(tmp).some((f) => f.startsWith("wnores_td")), "an input was written without resources");
  });
  check("gaussian-tddft-3", "61de: the geometry of a log is its last as-given (Input) orientation, read by gaussian-parse-output, not the Standard orientation", () => {
    const r = td(["--optimized-output", "w_opt.log", "--request", "optimize S1", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const rows = atomRows("w_opt_td_S1_opt.com");
    assert(near(rows, given), `rows: ${rows.join(" / ")}`);
  });
  check("gaussian-tddft-4", "56da: the imaginary-frequency stop names gaussian-fix-imag, a skill the package has", () => {
    const r = td(["--optimized-output", "wi_opt.log", "--request", "UV", "--write"]);
    assert(r.code === 2 && /gaussian-fix-imag/.test(r.err) && !/2-2_fix/.test(r.err), `exit ${r.code} ${r.err.trim()}`);
  });
} finally {
  report();
}
