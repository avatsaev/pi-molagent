// gaussian-diagnose: one check per fixed problem (the problem id is in each description), on made-up water logs.
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";
import { gaussLog, moved, WATER } from "./fixtures.mjs";

const S = join(skillDir("gaussian-diagnose"), "scripts", "diagnose.py");
const tmp = tempDir("gaussian-diagnose");
const diag = (name, text, ...args) => {
  writeFileSync(join(tmp, name), text);
  const r = run("python3", ["-B", S, join(tmp, name), ...args]);
  const get = (k) => (r.out.match(new RegExp(`^${k}=(.*)$`, "m")) || [])[1];
  return { code: r.code, verdict: get("VERDICT"), cause: get("CAUSE"), next: get("NEXT"), out: r.out + r.err };
};
const OPTFREQ = "#P B3LYP/6-31G(d) Opt Freq";
const FREQ2 = "#P Geom=AllCheck Guess=TCheck B3LYP/6-31G(d) Freq";

try {
  check("gaussian-diagnose-1", "c593: each failure gets its cause and the skill of its next step: Tors failed/FormBX -> coordinates (gaussian-restart), SCF has not converged -> scf, an impossible multiplicity -> charge_multiplicity, no ending -> cut_off, Number of steps exceeded -> step_limit; exit 1", () => {
    const cases = [
      [["Tors failed for dihedral     1 -     2 -     3 -     4", "FormBX had a problem."], "error", "coordinates", /gaussian-restart/],
      [["    SCF has not converged.  Gradients and post-SCF results would be GARBAGE!!"], "error", "scf", /gaussian-restart/],
      [[" The combination of multiplicity 1 and     3 electrons is impossible."], "error", "charge_multiplicity", /gaussian-input-builder/],
      [[], "none", "cut_off", /gaussian-restart/],
      [[" Optimization stopped.", "    -- Number of steps exceeded,  NStep= 100"], "error", "step_limit", /gaussian-restart/],
    ];
    cases.forEach(([tail, ending, cause, next], k) => {
      const d = diag(`f${k}.log`, gaussLog({ route: OPTFREQ, completed: false, tail, ending }));
      assert(d.code === 1 && d.verdict === "FAIL" && d.cause === cause && next.test(d.next), `${cause}: exit ${d.code} ${d.verdict} ${d.cause} ${d.next}\n${d.out}`);
    });
  });
  check("gaussian-diagnose-2", "c593: a normal ending is judged against the job: a minimum with -150 cm-1 FAIL extra_imaginary, with -15 cm-1 DOUBT small_imaginary, with none PASS; Opt=TS without Freq DOUBT no_frequencies; Opt=TS Freq with one imaginary PASS, with none FAIL", () => {
    const f = (freqs, route = OPTFREQ) => gaussLog({ route, freq: { route: FREQ2, freqs } });
    const cases = [
      [f([-150, 1600, 3800]), 1, "FAIL", "extra_imaginary"],
      [f([-15, 1600, 3800]), 3, "DOUBT", "small_imaginary"],
      [f([1600, 3700, 3800]), 0, "PASS", "none"],
      [gaussLog({ route: "#P B3LYP/6-31G(d) Opt=(TS,CalcFC)" }), 3, "DOUBT", "no_frequencies"],
      [f([-900, 1600, 3800], "#P B3LYP/6-31G(d) Opt=(TS,CalcFC) Freq"), 0, "PASS", "none"],
      [f([1600, 3700, 3800], "#P B3LYP/6-31G(d) Opt=(TS,CalcFC) Freq"), 1, "FAIL", "ts_no_imaginary"],
    ];
    cases.forEach(([text, code, verdict, cause], k) => {
      const d = diag(`n${k}.log`, text);
      assert(d.code === code && d.verdict === verdict && d.cause === cause, `case ${k}: exit ${d.code} ${d.verdict} ${d.cause}\n${d.out}`);
    });
  });
  check("gaussian-diagnose-3", "c593: the frequency step's table with a force NO is DOUBT freq_not_stationary; with both forces YES and a displacement NO (a flat mode) it passes", () => {
    const a = diag("fs1.log", gaussLog({ route: OPTFREQ, freq: { route: FREQ2, freqs: [1600, 3700, 3800], rms: 0.002 } }));
    const b = diag("fs2.log", gaussLog({ route: OPTFREQ, freq: { route: FREQ2, freqs: [1600, 3700, 3800], disp: 0.05 } }));
    assert(a.verdict === "DOUBT" && a.cause === "freq_not_stationary", `forces NO: ${a.verdict} ${a.cause}`);
    assert(b.verdict === "PASS", `displacement NO: ${b.verdict} ${b.cause}\n${b.out}`);
  });
  check("gaussian-diagnose-4", "c593: <S**2> of a doublet at 0.7500 passes, at 0.9000 is DOUBT spin_contaminated; a hydrogen that left its oxygen is DOUBT connectivity_changed", () => {
    const ok = diag("s1.log", gaussLog({ route: "#P UB3LYP/6-31G(d) Opt", cm: "1 2", s2: [0.7612, 0.7500] }));
    const bad = diag("s2.log", gaussLog({ route: "#P UB3LYP/6-31G(d) Opt", cm: "1 2", s2: [1.1, 0.9] }));
    const cc = diag("c1.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt", steps: [[WATER, 0.001], [moved(2.0), 0.0001]] }));
    assert(ok.verdict === "PASS" && bad.verdict === "DOUBT" && bad.cause === "spin_contaminated", `spin: ${ok.verdict} ${bad.verdict} ${bad.cause}`);
    assert(cc.verdict === "DOUBT" && cc.cause === "connectivity_changed" && /broken O1-H3/.test(cc.out), `bonds: ${cc.verdict} ${cc.cause}\n${cc.out}`);
  });
  check("gaussian-diagnose-5", "23ae: the curvature test of a TS optimization (Wrong number of Negative eigenvalues) is wrong_curvature, never step_limit; a Link1 log is judged on all its jobs (Opt, then a Freq job with -150 cm-1: FAIL extra_imaginary); a log without a route card is DOUBT no_route", () => {
    const eig = diag("e1.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt=(TS,CalcFC) Freq", completed: false, ending: "error",
      tail: [" Optimization stopped.", "    -- Wrong number of Negative eigenvalues: Desired= 1 Actual= 0"] }));
    assert(eig.code === 1 && eig.cause === "wrong_curvature" && /transition-state guess/.test(eig.next), `curvature: ${eig.cause}\n${eig.out}`);
    const two = diag("l1.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt", freq: { route: "#P B3LYP/6-31G(d) Freq Geom=Check Guess=Read", freqs: [-150, 1600, 3800] } }));
    assert(two.verdict === "FAIL" && two.cause === "extra_imaginary" && /^JOBS 2 \(Link1\)/m.test(two.out), `Link1: ${two.verdict} ${two.cause}\n${two.out}`);
    const bare = diag("nr.log", " Entering Gaussian System\n Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.\n");
    assert(bare.code === 3 && bare.verdict === "DOUBT" && bare.cause === "no_route", `no route: ${bare.verdict} ${bare.cause}\n${bare.out}`);
  });
} finally {
  report();
}
