// gaussian-deltae: one check per fixed problem of its script (the problem id is in each description).
// Made-up inputs of a water dimer are written here: a Gaussian 16 log with %Nproc=64 and %Mem=10GB, the route between
// dash lines followed by overlay lines, title and Symbolic Z-matrix as a real log has them, and an Input and a
// Standard orientation that differ (the dimer turned by 90 degrees about z); .com files (with IOp words, a Gen block,
// an SCRF Read block, counterpoise charge lines and atom options) and .xyz files.
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const S = join(skillDir("gaussian-deltae"), "scripts", "deltae_workflow.py");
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
const IOPS = "IOp(3/107=0150400000) IOp(3/108=0150400000)";
writeFileSync(join(tmp, "iopo.com"), com(`#P wB97XD/6-31G(d) ${IOPS} Opt`, atoms(given)));
writeFileSync(join(tmp, "gen.com"), com("#P B3LYP/Gen Opt", atoms(given)) + "O H 0\n6-31G(d)\n****\n\n");
writeFileSync(join(tmp, "scrf.com"), com("#P B3LYP/6-31G(d) Opt SCRF=(IEFPCM,Read)", atoms(given)) + "Eps=4.5\nEpsInf=1.8\n\n");
const cpcom = (charge, labels) => ["%chk=wd.chk", "%mem=8GB", "%nprocshared=4", "#P B3LYP/6-31G(d) Counterpoise=2", "", "water dimer", "", charge,
  ...given.map(([, , x, y, w], k) => `${labels[k]}  ${x}  ${y}  ${w}`), "", ""].join("\n");
writeFileSync(join(tmp, "cpcomma.com"), cpcom("0,1,0,1,0,1", given.map(([e], k) => `${e}(Fragment=${k < 3 ? 1 : 2})`)));
writeFileSync(join(tmp, "cm00.com"), com("#P B3LYP/6-31G(d) Opt", atoms(given)).replace("\n0 1\n", "\n0 0\n"));
writeFileSync(join(tmp, "isocp.com"), cpcom("0 1 0 1 0 1", ["O(Fragment=1)", "H(Iso=2,Fragment=1)", "H(Fragment=1,Iso=2)", "O(Fragment=2)", "H(Fragment=2)", "H(Fragment=2)"]));
writeFileSync(join(tmp, "modred.com"), com("#P B3LYP/6-31G(d) Opt=ModRedundant", atoms(given)) + "B 1 4 S 10 0.1\n\n");
writeFileSync(join(tmp, "gennum.com"), com("#P B3LYP/Gen Opt", atoms(given)) + "1 2 3 4 5 6 0\n6-31G(d)\n****\n\n");
writeFileSync(join(tmp, "guess.com"), com(`#P wB97XD/6-31G(d) Guess=Read ${IOPS} Opt`, atoms(given)));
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
  check("gaussian-deltae-9", "67ec: with --thermo and IOp words in the route the Opt Freq job is the Opt step and, after --Link1--, a Freq step on its checkpoint (Geom=AllCheck Guess=Read) with the same Link 0 and IOps, not one Opt Freq route whose Freq step Gaussian runs without them", () => {
    const r = de(["--complex-input", "iopo.com", ...F, "--thermo", "gibbs", "--output-prefix", "r67", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const steps = text("r67_deltaE_complex_opt.com").split("\n--Link1--\n");
    const routes = steps.map((s) => s.split("\n").find((l) => l.startsWith("#")));
    assert(steps.length === 2, `${steps.length} job step(s): ${routes.join(" | ")}`);
    assert(routes[0] === `#P wB97XD/6-31G(d) ${IOPS} Opt` && routes[1] === `#P wB97XD/6-31G(d) ${IOPS} Freq Geom=AllCheck Guess=Read`, `routes: ${routes.join(" | ")}`);
    const link0 = (s) => s.split("\n").filter((l) => l.startsWith("%")).join(" ");
    assert(link0(steps[1]) === "%chk=r67_complex_opt.chk %mem=8GB %nprocshared=4" && link0(steps[0]) === link0(steps[1]), `Link 0: ${link0(steps[0])} / ${link0(steps[1])}`);
    assert(route("r67_deltaE_A_sp.com") === `#P wB97XD/6-31G(d) ${IOPS} SP`, `fragment A: ${route("r67_deltaE_A_sp.com")}`);
  });
  check("gaussian-deltae-10", "3fce: every job's blocks are the template's, else the complex .com's: the fragments of a Gen complex .com carry its basis block, and with a template only the template's blocks are written (the complex's Gen block no longer read as the PCM input)", () => {
    const r = de(["--complex-input", "gen.com", ...F, "--output-prefix", "r3f", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    for (const f of ["r3f_deltaE_complex_sp.com", "r3f_deltaE_A_sp.com", "r3f_deltaE_B_sp.com"]) {
      assert(/\n\nO H 0\n6-31G\(d\)\n\*\*\*\*\n\n$/.test(text(f)), `${f}: no basis block under ${route(f)}`);
    }
    const t = de(["--complex-input", "gen.com", "--template-input", "scrf.com", ...F, "--output-prefix", "r3g", "--confirm-fragments", "--write"]);
    assert(t.code === 0, `with a template: exit ${t.code} ${t.err.trim()}`);
    for (const f of ["r3g_deltaE_complex_sp.com", "r3g_deltaE_A_sp.com"]) {
      assert(!/O H 0/.test(text(f)) && /\n\nEps=4\.5\nEpsInf=1\.8\n\n$/.test(text(f)), `${f}: ${text(f).split("\n").slice(-9).join(" | ")}`);
    }
  });
  check("gaussian-deltae-11", "4a1a: --eps replaces the template's SCRF Read block by Eps=<e>: one PCM block, the one asked for, not a second one after it that Gaussian never reads", () => {
    const r = de(["--complex-input", "wd.xyz", "--template-input", "scrf.com", "--eps", "3.0", ...F, "--output-prefix", "r4a", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    for (const f of ["r4a_deltaE_complex_sp.com", "r4a_deltaE_A_sp.com", "r4a_deltaE_B_sp.com"]) {
      assert(/\n\nEps=3\n\n$/.test(text(f)) && !/Eps=4\.5|EpsInf/.test(text(f)), `${f}: ${text(f).split("\n").slice(-6).join(" | ")}`);
    }
    assert(/--eps 3 replaces the SCRF Read block of the template \(Eps=4\.5 EpsInf=1\.8\)/.test(r.out), "no note of the replaced block");
  });
  check("gaussian-deltae-12", "b91b: the charge line is read by read_gaussian_input(fragments=True): a counterpoise line with commas (0,1,0,1,0,1) is read, and a line it does not read (0 0) stops instead of an input with multiplicity 0", () => {
    const r = de(["--complex-input", "cpcomma.com", ...F, "--mode", "counterpoise", "--output-prefix", "rb9", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `commas: exit ${r.code} ${r.err.trim()}`);
    assert(text("rb9_counterpoise.com").split("\n").includes("0 1 0 1 0 1"), "no charge line 0 1 0 1 0 1");
    const z = de(["--complex-input", "cm00.com", ...F, "--output-prefix", "rb8", "--confirm-fragments", "--write"]);
    assert(z.code === 1 && /^ERROR: Could not find charge\/multiplicity line in cm00\.com\.$/m.test(z.err), `0 0: exit ${z.code} ${z.err.trim()}`);
    assert(!existsSync(join(tmp, "rb8_deltaE_complex_sp.com")), "an input with multiplicity 0 was written");
  });
  check("gaussian-deltae-13", "d6bc: a .com atom with two options (H(Iso=2,Fragment=1)) is read and its options written back, and SKILL.md and references/workflow.md no longer say it stops", () => {
    const r = de(["--complex-input", "isocp.com", ...F, "--mode", "counterpoise", "--output-prefix", "rd6", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const labels = text("rd6_counterpoise.com").split("\n").filter((l) => /^\S+\s+-?\d+\.\d+\s+-?\d+\.\d+\s+-?\d+\.\d+$/.test(l.trim())).map((l) => l.trim().split(/\s+/)[0]);
    assert(labels.join(" ") === "O(Fragment=1) H(Iso=2,Fragment=1) H(Iso=2,Fragment=1) O(Fragment=2) H(Fragment=2) H(Fragment=2)", `labels: ${labels.join(" ")}`);
    const doc = ["SKILL.md", join("references", "workflow.md")].map((f) => readFileSync(join(skillDir("gaussian-deltae"), f), "utf8")).join("\n");
    assert(!/two options separated by a comma/.test(doc), "the docs still say an atom with two options separated by a comma cannot be read");
  });
  check("gaussian-deltae-14", "fe39: the ModRedundant lines of a source whose route has ModRedundant are left out of every job with a note, not written where Gaussian reads them as the PCM section of --eps", () => {
    const r = de(["--complex-input", "modred.com", ...F, "--eps", "4.0", "--output-prefix", "rfe", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    for (const f of ["rfe_deltaE_complex_sp.com", "rfe_deltaE_A_sp.com", "rfe_deltaE_B_sp.com"]) {
      assert(/\n\nEps=4\n\n$/.test(text(f)) && !/B 1 4 S/.test(text(f)), `${f}: ${text(f).split("\n").slice(-6).join(" | ")}`);
    }
    assert(/modred\.com: left out its ModRedundant lines, which no job here reads: B 1 4 S 10 0\.1/.test(r.out), "no note of the lines left out");
  });
  check("gaussian-deltae-15", "6de5: a basis set section by center numbers (1 2 3 4 5 6 0) stops at once with a message, instead of inputs whose basis lost that line as a dangling connectivity block", () => {
    const r = de(["--complex-input", "gennum.com", ...F, "--output-prefix", "r6d", "--confirm-fragments", "--write"]);
    assert(r.code === 1 && /^ERROR: the basis set section of gennum\.com gives its atoms by center number \('1 2 3 4 5 6 0'\)/m.test(r.err),
      `exit ${r.code} ${r.err.trim() || r.out.split("\n").filter((l) => /dangling/.test(l)).join(" ")}`);
    assert(!readdirSync(tmp).some((f) => f.startsWith("r6d_")), "files were written");
  });
  check("gaussian-deltae-16", "1024: a Guess=Read of the source route is left out of every job that writes a new checkpoint (Gaussian stops on it: No data on chk file.), with a note; the Freq step after --Link1-- keeps its Guess=Read on the Opt step's checkpoint", () => {
    const r = de(["--complex-input", "guess.com", ...F, "--thermo", "gibbs", "--output-prefix", "r10", "--confirm-fragments", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const steps = text("r10_deltaE_complex_opt.com").split("\n--Link1--\n").map((s) => s.split("\n").find((l) => l.startsWith("#")));
    assert(steps[0] === `#P wB97XD/6-31G(d) ${IOPS} Opt`, `Opt step: ${steps[0]}`);
    assert(steps[1] === `#P wB97XD/6-31G(d) ${IOPS} Freq Geom=AllCheck Guess=Read`, `Freq step: ${steps[1]}`);
    for (const f of ["r10_deltaE_A_sp.com", "r10_deltaE_B_sp.com"]) {
      assert(route(f) === `#P wB97XD/6-31G(d) ${IOPS} SP`, `${f}: ${route(f)}`);
    }
    assert(/Guess=Read of the source route is left out of every job that writes a new checkpoint/.test(r.out), "no note");
  });
} finally {
  report();
}
