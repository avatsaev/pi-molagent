// gaussian-tddft: one check per fixed problem of its script (the problem id is in each description).
// Made-up inputs of water are written here: an optimization log (Input and Standard orientations differ, %Nproc and
// %Mem, a frequency job with one imaginary mode), a .com with freeze flags, a Z-matrix .com, a .com without resources.
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const S = join(skillDir("gaussian-tddft"), "scripts", "excited_state.py");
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
// Round 2: a log of any route (its atoms: water, or the water dimer), a .com of any route, charge line, atoms and blocks.
const dimer = [...given, ...given.map(([z, x, y, w]) => [z, x, y, w + 3])];
const logR = (name, route, atoms = given) => writeFileSync(join(tmp, name), [" Entering Gaussian System", ` %chk=${name.replace(/\.log$/, ".chk")}`,
  " %nprocshared=4", " %mem=8GB", " " + "-".repeat(40), ` ${route}`, " " + "-".repeat(40), " Charge =  0 Multiplicity = 1",
  ...block("Input orientation", atoms), "    Optimization completed.", " Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", ""].join("\n"));
const WAT = ["O    0.000000    0.000000    0.117300", "H    0.000000    0.757200   -0.469200", "H    0.000000   -0.757200   -0.469200"];
const GEN = "O 0\n6-31G(d)\n****\nH 0\n6-31G\n****";
const IOPS = "IOp(3/107=0150400000) IOp(3/108=0150400000)";
const comR = (name, route, cm, atoms, blocks = [], tail = "") => writeFileSync(join(tmp, name), [`%chk=${name.replace(/\.com$/, ".chk")}`,
  "%mem=8GB", "%nprocshared=4", route, "", "test input", "", cm, ...atoms, "", ...blocks.flatMap((b) => [b, ""]), tail].join("\n"));
const text = (file) => readFileSync(join(tmp, file), "utf8");
const routes = (file) => text(file).split("\n").filter((l) => l.startsWith("#"));
const UV = ["--request", "UV", "--write"];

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
  check("gaussian-tddft-5", "599c: --job optfreq with IOp words writes the Opt step, then --Link1-- and a Freq step on the same %chk (Geom=AllCheck Guess=Read) that repeats the IOps; without IOp words one Opt Freq route", () => {
    comR("wt.com", `#P wB97XD/6-31G(d) ${IOPS} Opt`, "0 1", WAT);
    const r = td(["--input-com", "wt.com", "--no-related-output", "--job", "optfreq", "--roots", "1", "--write"]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const steps = text("wt_td_S1_optfreq.com").split("--Link1--\n");
    assert(steps.length === 2, `steps: ${steps.length}`);
    const [r1, r2] = steps.map((s) => s.split("\n").find((l) => l.startsWith("#")));
    assert(r1.includes(IOPS) && /\bOpt\b/.test(r1) && !/\bFreq\b/.test(r1), `Opt step: ${r1}`);
    assert(r2.includes(IOPS) && /TD=\(Singlets,NStates=4,Root=1\)/.test(r2) && /\bFreq\b/.test(r2) && !/\bOpt\b/.test(r2)
      && / Geom=AllCheck Guess=Read$/.test(r2) && /Grid=UltraFine/.test(r2), `Freq step: ${r2}`);
    assert(/^%chk=wt_td_S1_optfreq\.chk$/m.test(steps[1]) && !/oldchk/i.test(steps[1]) && !/^O\s/m.test(steps[1]), `Freq step: ${steps[1]}`);
    comR("wn.com", "#P wB97XD/6-31G(d) Opt", "0 1", WAT);
    const n = td(["--input-com", "wn.com", "--no-related-output", "--job", "optfreq", "--roots", "1", "--write"]);
    assert(n.code === 0 && !text("wn_td_S1_optfreq.com").includes("--Link1--") && /\bOpt Freq\b/.test(routes("wn_td_S1_optfreq.com")[0]), `no IOp: ${routes("wn_td_S1_optfreq.com")}`);
  });
  check("gaussian-tddft-6", "433b: a log's Geom=Connectivity is left out when no connectivity table is written (Gaussian stops: 'End of file reading connectivity')", () => {
    logR("wc.log", "#P B3LYP/6-31G(d) Opt geom=connectivity");
    const r = td(["--optimized-output", "wc.log", ...UV]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const route = routes("wc_td_singlets_n30_vertical.com")[0];
    assert(!/connect/i.test(route) && /Left out geom=connectivity/.test(r.out), `route: ${route}`);
  });
  check("gaussian-tddft-7", "27c8: with explicit coordinates the source's Geom=Check and Guess=Read are left out (a new %chk holds nothing to read); checkpoint mode keeps Geom=Check Guess=Read", () => {
    logR("wg.log", "#P B3LYP/6-31G(d) Opt scf=xqc guess=read geom=check");
    const r = td(["--optimized-output", "wg.log", ...UV]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const route = routes("wg_td_singlets_n30_vertical.com")[0];
    assert(!/guess|geom/i.test(route) && atomRows("wg_td_singlets_n30_vertical.com").length === 3, `route: ${route}`);
    writeFileSync(join(tmp, "wg.chk"), "");
    const c = td(["--optimized-output", "wg.log", "--use-checkpoint-if-available", "--output-prefix", "wgc", ...UV]);
    const croute = c.code === 0 ? routes("wgc_td_singlets_n30_vertical.com")[0] : c.err;
    assert(/Geom=Check Guess=Read$/.test(croute) && atomRows("wgc_td_singlets_n30_vertical.com").length === 0, `checkpoint: ${croute}`);
  });
  check("gaussian-tddft-8", "9509: a counterpoise .com with each fragment's pair ('0 1 1 1 -1 1') is read, and the whole charge line is written for its Counterpoise=2", () => {
    comR("wcp.com", "#P B3LYP/6-31G(d) Counterpoise=2", "0 1 1 1 -1 1", ["Li(Fragment=1)  0.000000  0.000000  0.000000", "F(Fragment=2)   0.000000  0.000000  1.600000"]);
    const r = td(["--input-com", "wcp.com", "--no-related-output", ...UV]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const c = text("wcp_td_singlets_n30_vertical.com");
    assert(/^0 1 1 1 -1 1$/m.test(c) && /^Li\(Fragment=1\)/m.test(c) && /Counterpoise=2/.test(routes("wcp_td_singlets_n30_vertical.com")[0]), c);
  });
  check("gaussian-tddft-9", "4a84: a counterpoise route on a log's atoms (no Fragment= numbers, the log's pair only) stops instead of writing an input Gaussian cannot run", () => {
    logR("wcpl.log", "#P B3LYP/6-31G(d) Counterpoise=2 Opt", dimer);
    const r = td(["--optimized-output", "wcpl.log", ...UV]);
    assert(r.code === 2 && /needs each atom's Fragment= number/.test(r.err), `exit ${r.code} ${r.err.trim()}`);
    assert(!readdirSync(tmp).some((f) => f.startsWith("wcpl_td")), "an input was written");
  });
  check("gaussian-tddft-10", "bfdd: in checkpoint mode a template's connectivity table is left out with its Geom=Connectivity, so the Gen basis is the first block Gaussian reads", () => {
    comR("wcg.com", "#P B3LYP/Gen Opt Geom=Connectivity", "0 1", WAT, [" 1 2 1.0 3 1.0\n 2\n 3", GEN]);
    writeFileSync(join(tmp, "w.chk"), "");
    const r = td(["--oldchk", "w.chk", "--template-input", "wcg.com", ...UV]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const c = text("wcg_td_singlets_n30_vertical.com");
    assert(!/^ 1 2 1\.0 3 1\.0$/m.test(c) && /\n0 1\n\nO 0\n6-31G\(d\)/.test(c), c);
  });
  check("gaussian-tddft-11", "6990: --eps replaces the source's SCRF Read block (Gaussian reads only the first PCM block), so Eps=7 is the one written, and a note says EpsInf is then Gaussian's default for the route's solvent and how to give it", () => {
    comR("ws.com", "#P B3LYP/6-31G(d) Opt SCRF=(PCM,Read)", "0 1", WAT, ["Eps=5.62\nEpsInf=2.32"]);
    const r = td(["--input-com", "ws.com", "--no-related-output", "--eps", "7.0", ...UV]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const c = text("ws_td_singlets_n30_vertical.com");
    assert(/^Eps=7$/m.test(c) && !/Eps=5\.62|EpsInf/.test(c), c);
    const note = /EpsInf: --eps writes only Eps=7, so EpsInf, the optical dielectric that affects excitation energies, is Gaussian's default for the route's solvent .*a template or source with its own EpsInf line/;
    assert(note.test(r.out) && note.test(text("ws_excited_state_summary.txt")), `EpsInf note: ${r.out.split("\n").filter((l) => /EpsInf/.test(l)).join(" / ")}`);
  });
  check("gaussian-tddft-12", "844b: a source's ModRedundant lines are left out of a TD input (its Opt is plain), so Gaussian does not read 'B 1 2 F' as the PCM input of --eps", () => {
    comR("wm.com", "#P B3LYP/6-31G(d) Opt=ModRedundant", "0 1", WAT, ["B 1 2 F"]);
    const r = td(["--input-com", "wm.com", "--no-related-output", "--eps", "4.0", ...UV]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    const c = text("wm_td_singlets_n30_vertical.com");
    assert(!/^B 1 2 F$/m.test(c) && /^Eps=4$/m.test(c), c);
  });
  check("gaussian-tddft-13", "b776: a .com's second job after --Link1-- is left out with a note naming its line", () => {
    comR("wl.com", "#P B3LYP/6-31G(d) Opt", "0 1", WAT, [], "--Link1--\n%chk=wl.chk\n#P B3LYP/6-31G(d) Freq Geom=AllCheck Guess=Read\n\n");
    const r = td(["--input-com", "wl.com", "--no-related-output", ...UV]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    assert(/wl\.com: left out everything from line \d+ \('--Link1--', a second job\) on/.test(r.out), r.out.split("\n").filter((l) => /note|- /.test(l)).join(" / "));
    assert(!text("wl_td_singlets_n30_vertical.com").includes("--Link1--"), "the second job was written");
  });
} finally {
  report();
}
