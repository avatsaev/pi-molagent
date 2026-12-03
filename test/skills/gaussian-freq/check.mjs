// gaussian-freq: one check per fixed problem of its script (the problem id is in each description).
// A made-up optimization log of water is written here: %Nproc=64, %Mem=10GB, an Input orientation and a Standard
// orientation that differ (the molecule turned by 90 degrees), Optimization completed, Normal termination.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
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
// Round 2: made-up .com files and logs with what a frequency input written from them may not carry over.
const W3 = ["O  0.0  0.0  0.1173", "H  0.0  0.7572  -0.4692", "H  0.0  -0.7572  -0.4692"];
const com = (name, route, charge, atoms, blocks = []) => writeFileSync(join(tmp, name), ["%chk=" + name.replace(".com", ".chk"),
  "%mem=8GB", "%nprocshared=4", route, "", "made-up", "", charge, ...atoms, "", ...blocks.flatMap((b) => [b, ""]), ""].join("\n"));
const log = (name, route, charges, atoms) => writeFileSync(join(tmp, name), [" Entering Gaussian System", ` %chk=${name.replace(".log", ".chk")}`,
  " %mem=8GB", " %nprocshared=4", " ----------------------------", ` ${route}`, " ----------------------------", ...charges,
  ...block("Input orientation", atoms), "    Optimization completed.", " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n"));
const dimer = [...given, ...given.map(([z, x, y, w]) => [z, x, y, w + 3])];
const blocksAfter = (file) => readFileSync(join(tmp, file), "utf8").trim().split(/\n\s*\n/).slice(3);
const routeOf = (file) => readFileSync(join(tmp, file), "utf8").split("\n").find((l) => l.startsWith("#"));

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
  check("gaussian-freq-5", "a298: a counterpoise .com's whole charge line is written (Li+ F-: '0 1 1 1 -1 1', not one pair); --charge/--multiplicity with it stop", () => {
    com("cpion.com", "#P B3LYP/6-31G(d) Counterpoise=2", "0 1 1 1 -1 1", ["Li(Fragment=1)  0.0  0.0  0.0", "F(Fragment=2)  0.0  0.0  1.6"]);
    const r = fq(["--optimized-input", "cpion.com", "--output", "cpion_freq.com", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const lines = readFileSync(join(tmp, "cpion_freq.com"), "utf8").split("\n");
    assert(lines.includes("0 1 1 1 -1 1") && routeOf("cpion_freq.com").includes("Counterpoise=2"), `charge line: ${lines[7]}`);
    const c = fq(["--optimized-input", "cpion.com", "--charge", "0", "--multiplicity", "1", "--output", "cpion_cm.com", "--write"]);
    assert(c.code === 1 && /only it knows them/.test(c.err) && !existsSync(join(tmp, "cpion_cm.com")), `--charge: exit ${c.code} ${c.err.trim()}`);
  });
  check("gaussian-freq-6", "2db5: a counterpoise log (atoms without Fragment=, one charge pair) stops instead of writing a Counterpoise=2 input it cannot carry", () => {
    log("cp_opt.log", "#P B3LYP/6-31G(d) Opt Counterpoise=2", [" Charge =  0 Multiplicity = 1 in supermolecule",
      " Charge =  0 Multiplicity = 1 in fragment      1.", " Charge =  0 Multiplicity = 1 in fragment      2."], dimer);
    const r = fq(["--optimized-output", "cp_opt.log", "--output", "cp_freq.com", "--write"]);
    assert(r.code === 1 && /Fragment= number/.test(r.err) && !existsSync(join(tmp, "cp_freq.com")), `exit ${r.code} ${r.err.trim()}`);
  });
  check("gaussian-freq-7", "5973: from a log with geom=connectivity (a log carries no connectivity table) the Freq route leaves it out, with a note", () => {
    log("conn_opt.log", "#P B3LYP/6-31G(d) Opt geom=connectivity", [" Charge =  0 Multiplicity = 1"], given);
    const r = fq(["--optimized-output", "conn_opt.log", "--output", "conn_freq.com", "--write"]);
    assert(r.code === 0 && /Left out geom=connectivity/.test(r.out), `exit ${r.code} ${r.out.trim()} ${r.err.trim()}`);
    assert(routeOf("conn_freq.com") === "#P B3LYP/6-31G(d) Freq", `route: ${routeOf("conn_freq.com")}`);
  });
  check("gaussian-freq-8", "5672: from a log in coordinate mode, guess=read geom=check are left out (the input carries the geometry and a new %chk), with a note", () => {
    log("gg_opt.log", "#P B3LYP/6-31G(d) Opt guess=read geom=check", [" Charge =  0 Multiplicity = 1"], given);
    const r = fq(["--optimized-output", "gg_opt.log", "--output", "gg_freq.com", "--write"]);
    assert(r.code === 0 && /Left out guess=read geom=check/.test(r.out), `exit ${r.code} ${r.out.trim()} ${r.err.trim()}`);
    assert(routeOf("gg_freq.com") === "#P B3LYP/6-31G(d) Freq", `route: ${routeOf("gg_freq.com")}`);
  });
  check("gaussian-freq-9", "2633: the ReadIsotopes block comes before the PCM block (Gaussian reads them in that order; after it, Gaussian stops on 'Eps=')", () => {
    com("scrf.com", "#P B3LYP/6-31G(d) Opt SCRF=(PCM,Read)", "0 1", W3, ["Eps=5.62\nEpsInf=2.32"]);
    const r = fq(["--optimized-input", "scrf.com", "--read-isotopes", "--output", "scrf_freq.com", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const b = blocksAfter("scrf_freq.com").map((x) => x.trim());
    assert(b.length === 2 && b[0] === "298.15 1.0" && b[1] === "Eps=5.62\nEpsInf=2.32", `blocks: ${JSON.stringify(b)}`);
  });
  check("gaussian-freq-10", "c7fd: the checkpoint route's Gen/GenECP test is gaussian_input.has_gen_basis (a route word it calls Gen becomes ChkBasis), not the script's own '/gen' test", () => {
    // The building blocks' word-based test (wave 5) is put in place here, so the check shows the script asks them.
    writeFileSync(join(tmp, "gen_driver.py"), ["import sys", `sys.path.insert(0, ${JSON.stringify(join(PKG, "skills", "gaussian-input-builder", "scripts"))})`,
      "import gaussian_input as gi", "w = lambda t: t.lower() in ('gen', 'genecp') or t.lower().endswith(('/gen', '/genecp'))",
      "gi.has_gen_basis = lambda route: any(w(t) for t in gi.split_route_tokens(route))",
      "gi.replace_basis_with_chkbasis = lambda toks: [('ChkBasis' if '/' not in t else t.split('/')[0] + '/ChkBasis') if w(t) else t for t in toks]",
      `sys.path.insert(0, ${JSON.stringify(join(PKG, "skills", "gaussian-freq", "scripts"))})`, "import freq_workflow", "sys.exit(freq_workflow.main(sys.argv[1:]))", ""].join("\n"));
    com("genword.com", "#P B3LYP Gen Opt", "0 1", W3, ["O 0\n6-31G(d)\n****\nH 0\n6-31G\n****"]);
    const r = run("bash", ["-c", `cd "${tmp}" && python3 -B gen_driver.py "$@"`, "x", "--oldchk", "old.chk", "--template-input", "genword.com", "--output", "genword_freq.com", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    assert(routeOf("genword_freq.com") === "#P B3LYP ChkBasis Freq Geom=Check Guess=Read", `route: ${routeOf("genword_freq.com")}`);
  });
  check("gaussian-freq-11", "2785: a source's block of ModRedundant lines only (B 1 2 F) is left out, with a note, so it does not land where Gaussian reads the PCM input", () => {
    com("modred_scrf.com", "#P B3LYP/6-31G(d) Opt=ModRedundant SCRF=(PCM,Read)", "0 1", W3, ["B 1 2 F", "Eps=5.62\nEpsInf=2.32"]);
    const r = fq(["--optimized-input", "modred_scrf.com", "--output", "modred_freq.com", "--write"]);
    assert(r.code === 0 && /Left out the ModRedundant lines/.test(r.out), `exit ${r.code} ${r.out.trim()} ${r.err.trim()}`);
    const b = blocksAfter("modred_freq.com").map((x) => x.trim());
    assert(b.length === 1 && b[0] === "Eps=5.62\nEpsInf=2.32", `blocks: ${JSON.stringify(b)}`);
  });
  check("gaussian-freq-12", "db67: --eps with a template whose route has no SCRF=(...,Read) stops, naming the options, instead of writing Eps= lines Gaussian never reads (a gas-phase job)", () => {
    const r = fq(["--oldchk", "old.chk", "--template-input", "water_opt.com", "--eps", "7.0", "--output", "eps_freq.com", "--write"]);
    assert(r.code === 1 && /SCRF=\(<model>,Read\)/.test(r.err) && /--scrf-model/.test(r.err) && !existsSync(join(tmp, "eps_freq.com")),
      `exit ${r.code} ${r.out.trim()} ${r.err.trim()}`);
  });
  check("gaussian-freq-13", "aa38: --eps with an input written with coordinates (which keeps its source's solvent) stops, saying it takes a checkpoint input, instead of being ignored", () => {
    com("scrf_q2.com", "#P B3LYP/6-31G(d) Opt SCRF=(PCM,Read)", "0 1", W3, ["Eps=5.62\nEpsInf=2.32"]);
    const r = fq(["--optimized-input", "scrf_q2.com", "--eps", "7.0", "--output", "scrf_q2_freq.com", "--write"]);
    assert(r.code === 1 && /would change nothing/.test(r.err) && /--oldchk/.test(r.err) && !existsSync(join(tmp, "scrf_q2_freq.com")),
      `exit ${r.code} ${r.out.trim()} ${r.err.trim()}`);
  });
  check("gaussian-freq-14", "8b04: a connectivity table in a .com whose route has no Geom=Connectivity is left out, with a note, so Gaussian does not read it as the ReadIsotopes input or the Gen basis", () => {
    com("dangle.com", "#P B3LYP/Gen Opt", "0 1", W3, ["1 2 1.0 3 1.0\n2\n3", "O 0\n6-31G(d)\n****\nH 0\n6-31G\n****"]);
    const r = fq(["--optimized-input", "dangle.com", "--read-isotopes", "--output", "dangle_freq.com", "--write"]);
    assert(r.code === 0 && /Left out the connectivity table of dangle\.com/.test(r.out), `exit ${r.code} ${r.out.trim()} ${r.err.trim()}`);
    const b = blocksAfter("dangle_freq.com").map((x) => x.trim());
    assert(b.length === 2 && b[0] === "298.15 1.0" && b[1].startsWith("O 0\n6-31G(d)"), `blocks: ${JSON.stringify(b)}`);
  });
  check("gaussian-freq-15", "808f: an Opt Freq log whose optimization completed and whose Freq step failed gives the input with a NOTE naming the unfinished step, not the termination WARNING the steps stop on", () => {
    const ffLog = (name, route) => writeFileSync(join(tmp, name), [" Entering Gaussian System", ` %chk=${name.replace(".log", ".chk")}`,
      " %mem=8GB", " %nprocshared=4", " ----------------------------", ` ${route}`, " ----------------------------", " Charge =  0 Multiplicity = 1",
      ...block("Input orientation", given), "    Optimization completed.", " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.",
      " Link1:  Proceeding to internal job step number  2.", " ----------------------------", ` ${route.replace("Opt Freq", "Freq Geom=AllCheck")}`,
      " ----------------------------", " Error termination via Lnk1e in /g16/l716.exe at Mon Dec  1 00:00:01 2026.", ""].join("\n"));
    ffLog("ff_opt.log", "#P B3LYP/6-31G(d) Opt Freq");
    const r = fq(["--optimized-output", "ff_opt.log", "--no-auto-oldchk", "--output", "ff.com", "--write"]);
    assert(r.code === 0 && existsSync(join(tmp, "ff.com")), `exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    assert(/NOTE: output: the optimization completed, but the log's last step or job did not end normally/.test(r.out), `no NOTE: ${r.out}`);
    assert(!/'Normal termination of Gaussian' was not found/.test(r.out + r.err), "the termination WARNING is printed");
  });
} finally {
  report();
}
