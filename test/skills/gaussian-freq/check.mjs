// gaussian-freq: one check per fixed problem of its script (the problem id is in each description).
// A made-up optimization log of water is written here: %Nproc=64, %Mem=10GB, an Input orientation and a Standard
// orientation that differ (the molecule turned by 90 degrees), Optimization completed, Normal termination.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-freq", "scripts", "freq_workflow.py");
const tmp = tempDir("gaussian-freq");
const given = [[8, 0, 0, 0.1173], [1, 0, 0.7572, -0.4692], [1, 0, -0.7572, -0.4692]];
const turned = given.map(([z, x, y, w]) => [z, y, -x, w]);
const block = (head, atoms) => [`                          ${head}:`, " ---------------------------------------------------------------------",
  " Center     Atomic      Atomic             Coordinates (Angstroms)", " Number     Number       Type             X           Y           Z",
  " ---------------------------------------------------------------------",
  ...atoms.map(([z, x, y, w], k) => `      ${k + 1}          ${z}           0        ${x.toFixed(6)}    ${y.toFixed(6)}    ${w.toFixed(6)}`),
  " ---------------------------------------------------------------------"];
writeFileSync(join(tmp, "water_opt.log"), [" Entering Gaussian System", " %chk=water_opt.chk", " %Nproc=64",
  " Will use up to   64 processors via shared memory.", " %Mem=10GB", " ----------------------------", " #P B3LYP/6-31G(d) Opt",
  " ----------------------------", " Charge =  0 Multiplicity = 1", ...block("Input orientation", given), ...block("Standard orientation", turned),
  "    Optimization completed.", " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n"));
writeFileSync(join(tmp, "water_opt.com"), ["%chk=water_opt.chk", "%mem=10GB", "%nprocshared=8", "#P B3LYP/6-31G(d) Opt", "", "water", "", "0 1",
  ...given.map(([z, x, y, w]) => `${z === 8 ? "O" : "H"}  ${x}  ${y}  ${w}`), "", ""].join("\n"));
writeFileSync(join(tmp, "old.chk"), "");
const fq = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", ...args]);

try {
  check("gaussian-freq-1", "6128: --help prints the options (no % format error)", () => {
    const r = fq(["--help"]);
    assert(r.code === 0 && /--read-isotopes/.test(r.out), `exit ${r.code} ${r.err.trim().split("\n").pop()}`);
  });
  check("gaussian-freq-2", "3834: %mem/%nprocshared come from the user or the source (%Nproc counts); none: --write stops instead of writing 24GB and 75% of this machine's cores", () => {
    const r = fq(["--optimized-output", "water_opt.log", "--no-auto-oldchk", "--output", "a.com", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const com = readFileSync(join(tmp, "a.com"), "utf8");
    assert(/^%mem=10GB$/m.test(com) && /^%nprocshared=64$/m.test(com), `link0: ${com.split("#")[0].trim()}`);
    const n = fq(["--oldchk", "old.chk", "--method", "B3LYP", "--charge", "0", "--multiplicity", "1", "--output", "b.com", "--write"]);
    assert(n.code === 1 && /give --mem and --nprocshared/.test(n.err), `no resources: exit ${n.code} ${n.out.trim()} ${n.err.trim()}`);
  });
  check("gaussian-freq-3", "cbb7: the geometry of a log is its last as-given (Input) orientation, read by gaussian-parse-output, not the Standard orientation", () => {
    const r = fq(["--optimized-output", "water_opt.log", "--no-auto-oldchk", "--output", "c.com", "--write"]);
    assert(r.code === 0 && /last Input orientation block/.test(r.out), `exit ${r.code} ${r.out.trim()} ${r.err.trim()}`);
    const rows = readFileSync(join(tmp, "c.com"), "utf8").split("\n").filter((l) => /^[A-Z][a-z]?\s+-?\d+\.\d+\s+-?\d+\.\d+\s+-?\d+\.\d+$/.test(l.trim()));
    assert(rows.length === 3, `${rows.length} atom rows`);
    rows.forEach((l, k) => {
      const [, x, y, z] = l.trim().split(/\s+/).map(Number);
      assert(Math.abs(x - given[k][1]) < 1e-6 && Math.abs(y - given[k][2]) < 1e-6 && Math.abs(z - given[k][3]) < 1e-6, `atom ${k + 1}: ${l.trim()}`);
    });
  });
  check("gaussian-freq-4", "608e: the check of an input without Freq points to gaussian-input-builder, a skill the package has", () => {
    const r = fq(["--input-com", "water_opt.com"]);
    assert(r.code === 2 && /--job optfreq in gaussian-input-builder/.test(r.out) && !/2_prepare/.test(r.out), `exit ${r.code} ${r.out.trim().split("\n").slice(-3).join(" / ")}`);
  });
} finally {
  report();
}
