// gaussian-adiabatic-ip-ea: one check per fixed problem of its script (the problem id is in each description).
// Made-up water logs are written here: Input and Standard orientations that differ (turned by 90 degrees about z), an
// Opt Freq log with Gaussian's Link1 Freq step and an archive line that starts with the route, a route echo cut by
// Gaussian at 70 characters inside a word, %Nproc/%Mem, no Link 0 values, a crashed optimization; routes with
// geom=connectivity, guess=read geom=check and Gen, a template with a connectivity table and a basis block; ions at
// another method or with a U before the method.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-adiabatic-ip-ea", "scripts", "adiabatic_ip_ea.py");
const tmp = tempDir("gaussian-adiabatic-ip-ea");
const given = [[8, 0, 0, 0.1173], [1, 0, 0.7572, -0.4692], [1, 0, -0.7572, -0.4692]];
const turned = given.map(([z, x, y, w]) => [z, y, -x, w]);
const dash = " " + "-".repeat(69);
const block = (head, atoms) => [`                          ${head}:`, dash, " Center     Atomic      Atomic             Coordinates (Angstroms)",
  " Number     Number       Type             X           Y           Z", dash,
  ...atoms.map(([z, x, y, w], k) => `      ${k + 1}          ${z}           0        ${x.toFixed(6)}    ${y.toFixed(6)}    ${w.toFixed(6)}`), dash];
const echo = (route) => route.match(/.{1,70}/g).map((l) => " " + l);
const scf = (label, e) => ` SCF Done:  E(${label}) =  ${e.toFixed(10)}     A.U. after   12 cycles`;
const job = (route, { link0 = [" %Nproc=6", " %Mem=12GB"], cm = "0 1", label = "RB3LYP", e = -76.4089616012, done = true } = {}) => [
  " Entering Gaussian System, Link 0=g16", " %chk=w.chk", ...link0, " " + "-".repeat(70), ...echo(route), " " + "-".repeat(70),
  ` Charge = ${cm.split(" ")[0].padStart(2)} Multiplicity = ${cm.split(" ")[1]}`, ...block("Input orientation", given),
  ...block("Standard orientation", turned), scf(label, e),
  ...(done ? ["    Optimization completed.", " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026."]
    : [" Error termination via Lnk1e in /g16/l103.exe at Mon Dec  1 00:00:00 2026."])];
const link1 = [" Link1:  Proceeding to internal job step number  2.", " " + "-".repeat(70),
  " #P Geom=AllCheck Guess=TCheck SCRF=Check GenChk RB3LYP/6-31G(d) Freq", " " + "-".repeat(70), " Charge =  0 Multiplicity = 1",
  ...block("Input orientation", given), scf("RB3LYP", -76.4089616012),
  " 1\\1\\GINC-R1U01N1\\Freq\\RB3LYP\\6-31G(d)\\H2O1\\USER\\01-Dec-2026\\0\\\\",
  " #P Geom=AllCheck Guess=TCheck SCRF=Check GenChk RB3LYP/6-31G(d) Freq\\\\water\\\\0,1\\O,0.,0.,0.1173\\H,0.,0.757",
  "2,-0.4692\\H,0.,-0.7572,-0.4692\\\\@", " Normal termination of Gaussian 16 at Mon Dec  1 00:00:01 2026."];
const write = (name, lines) => writeFileSync(join(tmp, name), lines.join("\n") + "\n");
write("w_optfreq.log", [...job("#P B3LYP/6-31G(d) Opt Freq"), ...link1]);
write("w_wrap.log", job("#P B3LYP/6-31G(d) Opt=(MaxCycles=200) SCF=(XQC,MaxCycle=512) Pop=Hirshfeld EmpiricalDispersion=GD3BJ"));
write("w.log", job("#P B3LYP/6-31G(d) Opt"));
write("w_nores.log", job("#P B3LYP/6-31G(d) Opt", { link0: [] }));
write("w_crash.log", job("#P B3LYP/6-31G(d) Opt", { done: false }));
write("w_cation.log", job("#P B3LYP/6-31G(d) Opt", { cm: "1 2", label: "UB3LYP", e: -75.9459623456 }));
write("w_cation_crash.log", job("#P B3LYP/6-31G(d) Opt", { cm: "1 2", label: "UB3LYP", e: -75.9402, done: false }));
write("w_anion.log", job("#P B3LYP/6-31G(d) Opt", { cm: "-1 2", label: "UB3LYP", e: -76.3812345678 }));
const ipea = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", ...args]);
const route = (file) => readFileSync(join(tmp, file), "utf8").split("\n").find((l) => l.startsWith("#"));
const rows = (file) => readFileSync(join(tmp, file), "utf8").split("\n").filter((l) => /^[A-Z][a-z]?\s+-?\d+\.\d+\s+-?\d+\.\d+\s+-?\d+\.\d+$/.test(l.trim()))
  .map((l) => l.trim().split(/\s+/).slice(1).map(Number));

try {
  check("gaussian-adiabatic-ip-ea-1", "9179: an Opt Freq log gives the user's route as an Opt, not Gaussian's Link1 Freq-step route or an archive line", () => {
    const r = ipea(["prepare", "--neutral-log", "w_optfreq.log"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    const got = [route("w_optfreq_cation_opt.com"), route("w_optfreq_anion_opt.com")];
    assert(got.every((x) => x === "#P B3LYP/6-31G(d) Opt"), `routes: ${got.join(" | ")}`);
  });
  check("gaussian-adiabatic-ip-ea-2", "454e: a route word cut by Gaussian's 70-character echo ('Pop=Hirsh' / 'feld') is joined as Gaussian cut it", () => {
    const r = ipea(["prepare", "--neutral-log", "w_wrap.log"]);
    const got = r.code === 0 ? route("w_wrap_cation_opt.com") : "";
    assert(got === "#P B3LYP/6-31G(d) SCF=(XQC,MaxCycle=512) Pop=Hirshfeld EmpiricalDispersion=GD3BJ Opt", `exit ${r.code}: ${got}`);
  });
  check("gaussian-adiabatic-ip-ea-3", "4cfe: an existing input without --force and a missing log give one ERROR line, exit 1, no Python traceback", () => {
    ipea(["prepare", "--neutral-log", "w.log", "--prefix", "again"]);
    const r = ipea(["prepare", "--neutral-log", "w.log", "--prefix", "again"]);
    assert(r.code === 1 && /^ERROR: Refusing to overwrite again_cation_opt\.com; use --force$/m.test(r.err) && !/Traceback/.test(r.err), `exit ${r.code} ${r.err.trim()}`);
    const a = ipea(["analyze", "--neutral-log", "w.log", "--cation-log", "nope.log", "--anion-log", "w_anion.log"]);
    assert(a.code === 1 && /^ERROR: .*nope\.log/m.test(a.err) && !/Traceback/.test(a.err), `analyze: exit ${a.code} ${a.err.trim()}`);
  });
  check("gaussian-adiabatic-ip-ea-4", "42f5: %mem/%nprocshared come from the user or the log (%Nproc counts), not 24GB and 8; none: the run stops and writes nothing", () => {
    const r = ipea(["prepare", "--neutral-log", "w.log"]);
    const c = r.code === 0 ? readFileSync(join(tmp, "w_cation_opt.com"), "utf8") : "";
    assert(/^%mem=12GB$/m.test(c) && /^%nprocshared=6$/m.test(c), `exit ${r.code} link0: ${c.split("#")[0].trim()}`);
    const n = ipea(["prepare", "--neutral-log", "w_nores.log"]);
    assert(n.code === 1 && /give --mem and --nprocshared/.test(n.err), `no resources: exit ${n.code} ${n.err.trim()}`);
    assert(!existsSync(join(tmp, "w_nores_cation_opt.com")), "an input was written without resources");
  });
  check("gaussian-adiabatic-ip-ea-5", "d46e: the ions start from the log's last geometry as given (the Input orientation), not the Standard orientation", () => {
    const r = ipea(["prepare", "--neutral-log", "w.log", "--prefix", "frame"]);
    const got = r.code === 0 ? rows("frame_cation_opt.com") : [];
    const want = given.map(([, x, y, z]) => [x, y, z]);
    assert(got.length === 3 && got.every((p, a) => p.every((v, k) => Math.abs(v - want[a][k]) < 1e-6)), `exit ${r.code} rows: ${JSON.stringify(got)}`);
  });
  check("gaussian-adiabatic-ip-ea-6", "fbd1: a crashed log gets a WARNING (prepare: the neutral; analyze: the cation, also in the .md), not silent numbers", () => {
    const p = ipea(["prepare", "--neutral-log", "w_crash.log"]);
    assert(p.code === 0 && /^WARNING: w_crash\.log does not contain 'Optimization completed'/m.test(p.out), `prepare: exit ${p.code} ${p.out.trim()}`);
    const a = ipea(["analyze", "--neutral-log", "w.log", "--cation-log", "w_cation_crash.log", "--anion-log", "w_anion.log", "--output-prefix", "crash"]);
    assert(a.code === 0 && /^WARNING: the cation log w_cation_crash\.log does not contain 'Optimization completed'/m.test(a.out)
      && /^WARNING: the cation log w_cation_crash\.log does not contain normal Gaussian termination\.$/m.test(a.out), `analyze: exit ${a.code} ${a.out.trim()}`);
    const md = readFileSync(join(tmp, "crash_adiabatic_ip_ea_summary.md"), "utf8");
    assert(/## Warnings/.test(md) && /w_cation_crash\.log/.test(md), `md: ${md}`);
    const ok = ipea(["analyze", "--neutral-log", "w.log", "--cation-log", "w_cation.log", "--anion-log", "w_anion.log", "--output-prefix", "fine"]);
    assert(ok.code === 0 && !/WARNING/.test(ok.out) && /^IP_ad = 12\.598852 eV$/m.test(ok.out) && /^EA_ad = -0\.754491 eV$/m.test(ok.out), `finished logs: ${ok.out.trim()}`);
  });
  check("gaussian-adiabatic-ip-ea-7", "f82a: route words that need more input: geom=connectivity, geom=check and guess=read taken out with a NOTE, Gen without a template stops with one ERROR line, a template's connectivity table and basis block written", () => {
    write("w_conn.log", job("#p opt B3LYP/6-31G(d) geom=connectivity"));
    write("w_chk.log", job("# B3LYP/6-31G(d) opt(maxcycles=200) scf=xqc guess=read geom=check"));
    write("w_gen.log", job("#P B3LYP/Gen Opt"));
    writeFileSync(join(tmp, "w_gen.com"), ["%chk=w.chk", "#P B3LYP/Gen Opt geom=connectivity", "", "water", "", "0 1", "O 0.0 0.0 0.1173",
      "H 0.0 0.7572 -0.4692", "H 0.0 -0.7572 -0.4692", "", "1 2 1.0 3 1.0", "2", "3", "", "O H 0", "6-31G(d)", "****", "", ""].join("\n"));
    const c = ipea(["prepare", "--neutral-log", "w_conn.log"]);
    const rc = c.code === 0 ? route("w_conn_cation_opt.com") : "";
    assert(rc === "#P B3LYP/6-31G(d) Opt" && /^NOTE: removed geom=connectivity from the route: /m.test(c.out), `connectivity: exit ${c.code} ${rc} ${c.out.trim()}`);
    const k = ipea(["prepare", "--neutral-log", "w_chk.log"]);
    const rk = k.code === 0 ? route("w_chk_cation_opt.com") : "";
    assert(rk === "#P B3LYP/6-31G(d) scf=xqc Opt" && /^NOTE: removed guess=read from the route: /m.test(k.out) && /^NOTE: removed geom=check from the route: /m.test(k.out),
      `checkpoint words: exit ${k.code} ${rk} ${k.out.trim()}`);
    const g = ipea(["prepare", "--neutral-log", "w_gen.log"]);
    assert(g.code === 1 && /^ERROR: B3LYP\/Gen needs a basis\/ECP block, which a log does not hold/m.test(g.err) && g.err.trim().split("\n").length === 1
      && !existsSync(join(tmp, "w_gen_cation_opt.com")), `Gen without a template: exit ${g.code} ${g.err.trim()}`);
    const t = ipea(["prepare", "--neutral-log", "w_gen.log", "--template-input", "w_gen.com", "--prefix", "gen_tpl"]);
    const text = t.code === 0 ? readFileSync(join(tmp, "gen_tpl_cation_opt.com"), "utf8") : "";
    assert(/^#P B3LYP\/Gen geom=connectivity Opt$/m.test(text) && text.endsWith("\n\n1 2 1.0 3 1.0\n2\n3\n\nO H 0\n6-31G(d)\n****\n\n"),
      `with the template: exit ${t.code} ${t.err.trim()} ${text}`);
  });
  check("gaussian-adiabatic-ip-ea-8", "9cd2: an --extra-keyword of a name the route has replaces the route's word with a NOTE (Opt=Tight replaces Opt, SCF=Tight replaces SCF=(XQC,MaxCycle=512)) instead of being dropped", () => {
    const r = ipea(["prepare", "--neutral-log", "w_wrap.log", "--prefix", "kw", "--extra-keyword", "Opt=Tight", "--extra-keyword", "SCF=Tight"]);
    const got = r.code === 0 ? route("kw_cation_opt.com") : "";
    assert(got === "#P B3LYP/6-31G(d) SCF=Tight Pop=Hirshfeld EmpiricalDispersion=GD3BJ Opt=Tight", `exit ${r.code}: ${got}`);
    assert(/^NOTE: --extra-keyword Opt=Tight replaces the route's Opt$/m.test(r.out)
      && /^NOTE: --extra-keyword SCF=Tight replaces the route's SCF=\(XQC,MaxCycle=512\)$/m.test(r.out), `notes: ${r.out.trim()}`);
  });
  check("gaussian-adiabatic-ip-ea-9", "f595: analyze warns when the three logs differ in method/basis or IOp values (a U before the method aside), also in the .md", () => {
    write("w_cation_m06.log", job("#P M062X/6-31G(d) Opt", { cm: "1 2", label: "UM062X", e: -75.9123456789 }));
    write("w_cation_iop.log", job("#P B3LYP/6-31G(d) IOp(3/107=0157300000) Opt", { cm: "1 2", label: "UB3LYP", e: -75.9459623456 }));
    write("w_anion_u.log", job("#P UB3LYP/6-31G(d) Opt", { cm: "-1 2", label: "UB3LYP", e: -76.3812345678 }));
    const a = ipea(["analyze", "--neutral-log", "w.log", "--cation-log", "w_cation_m06.log", "--anion-log", "w_anion_u.log", "--output-prefix", "lvl"]);
    const want = "the logs differ in method/basis (neutral B3LYP/6-31G(d), cation M062X/6-31G(d), anion UB3LYP/6-31G(d)): IP_ad and EA_ad need one level of theory.";
    assert(a.code === 0 && a.out.split("\n").includes("WARNING: " + want), `method/basis: exit ${a.code} ${a.out.trim()}`);
    const md = existsSync(join(tmp, "lvl_adiabatic_ip_ea_summary.md")) ? readFileSync(join(tmp, "lvl_adiabatic_ip_ea_summary.md"), "utf8") : "";
    assert(md.includes("- " + want), `md: ${md}`);
    const i = ipea(["analyze", "--neutral-log", "w.log", "--cation-log", "w_cation_iop.log", "--anion-log", "w_anion_u.log", "--output-prefix", "lvl_iop"]);
    assert(i.code === 0 && /^WARNING: the logs differ in IOp values \(neutral none, cation IOp\(3\/107=0157300000\), anion none\)/m.test(i.out)
      && !/differ in method\/basis/.test(i.out), `IOp: exit ${i.code} ${i.out.trim()}`);
    const ok = ipea(["analyze", "--neutral-log", "w.log", "--cation-log", "w_cation.log", "--anion-log", "w_anion_u.log", "--output-prefix", "lvl_ok"]);
    assert(ok.code === 0 && !/WARNING/.test(ok.out), `one level, a U before the method: ${ok.out.trim()}`);
  });
  check("gaussian-adiabatic-ip-ea-10", "be38: an IOp --extra-keyword is named by its settings: a new IOp setting is written after Opt, not dropped as a method/basis word; one that sets both tuned IOps replaces them with a NOTE", () => {
    write("w_tuned.log", job("#P wB97XD/6-31G(d,p) IOp(3/107=0157300000) IOp(3/108=0157300000) Opt", { label: "RwB97XD" }));
    const n = ipea(["prepare", "--neutral-log", "w_tuned.log", "--prefix", "iop_new", "--extra-keyword", "IOp(5/33=1)"]);
    const rn = n.code === 0 ? route("iop_new_cation_opt.com") : "";
    assert(rn === "#P wB97XD/6-31G(d,p) IOp(3/107=0157300000) IOp(3/108=0157300000) Opt IOp(5/33=1)", `new setting: exit ${n.code} ${rn}`);
    const b = ipea(["prepare", "--neutral-log", "w_tuned.log", "--prefix", "iop_both", "--extra-keyword", "IOp(3/107=0200000000,3/108=0200000000)"]);
    const rb = b.code === 0 ? route("iop_both_cation_opt.com") : "";
    assert(rb === "#P wB97XD/6-31G(d,p) IOp(3/107=0200000000,3/108=0200000000) Opt"
      && /^NOTE: --extra-keyword IOp\(3\/107=0200000000,3\/108=0200000000\) replaces the route's IOp\(3\/107=0157300000\) and IOp\(3\/108=0157300000\)$/m.test(b.out),
      `both settings: exit ${b.code} ${rb} ${b.out.trim()}`);
  });
} finally {
  report();
}
