// gaussian-restart: one check per fixed problem (the problem id is in each description), on made-up water logs.
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";
import { gaussLog, moved, WATER } from "../gaussian-diagnose/fixtures.mjs";

const S = join(skillDir("gaussian-restart"), "scripts", "restart.py");
const tmp = tempDir("gaussian-restart");
const restart = (name, text, ...args) => {
  writeFileSync(join(tmp, name), text);
  const r = run("python3", ["-B", S, join(tmp, name), "--nprocshared", "4", "--mem-gb", "8", ...args]);
  return { code: r.code, out: r.out + r.err, route: (r.out.match(/^ROUTE (.*)$/m) || [])[1] };
};
const SCF = ["    SCF has not converged.  Gradients and post-SCF results would be GARBAGE!!"];
const TORS = ["Tors failed for dihedral     1 -     2 -     3 -     4", "FormBX had a problem."];
// three steps: RMS force 0.003, 0.0004, 0.002; the second geometry has its third atom moved by 0.05 A
const steps = [[WATER, 0.003], [moved(0.05), 0.0004], [moved(0.1), 0.002], [moved(0.12), null]];

try {
  check("gaussian-restart-1", "5334: an SCF failure restarts from the geometry of lowest RMS force (step 2 of 3) with SCF=XQC; with SCF=XQC already, SCF=QC", () => {
    const a = restart("scf.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt", steps, completed: false, tail: SCF, ending: "error", link: "l502" }));
    assert(a.code === 0 && /SCF=XQC/.test(a.route) && /step 2 of 3, RMS force 0\.000400/.test(a.out), `exit ${a.code}\n${a.out}`);
    assert(/^H\s+0\.00000000\s+-0\.75720000\s+-0\.51920000$/m.test(a.out), `not step 2's geometry:\n${a.out}`);
    const b = restart("scf2.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt SCF=XQC", steps, completed: false, tail: SCF, ending: "error", link: "l502" }));
    assert(b.code === 0 && /SCF=QC\b/.test(b.route) && !/XQC/.test(b.route), `route ${b.route}\n${b.out}`);
  });
  check("gaussian-restart-2", "5334: a coordinate failure restarts from the last geometry with Opt=Cartesian; with ModRedundant it stops with NEED (exit 10)", () => {
    const a = restart("tors.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt Freq", steps, completed: false, tail: TORS, ending: "error" }));
    assert(a.code === 0 && /Opt=Cartesian Freq/i.test(a.route) && /the last geometry/.test(a.out), `exit ${a.code}\n${a.out}`);
    assert(/^H\s+0\.00000000\s+-0\.75720000\s+-0\.58920000$/m.test(a.out), `not the last geometry:\n${a.out}`);
    writeFileSync(join(tmp, "mr.com"), "%chk=mr.chk\n#P B3LYP/6-31G(d) Opt=ModRedundant\n\nt\n\n0 1\nO 0 0 0.1173\nH 0 0.7572 -0.4692\nH 0 -0.7572 -0.4692\n\nB 1 2 F\n\n");
    const b = restart("mr.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt=ModRedundant", steps, completed: false, tail: TORS, ending: "error" }));
    assert(b.code === 10 && /NEED: coordinates/.test(b.out), `exit ${b.code}\n${b.out}`);
  });
  check("gaussian-restart-3", "5334: a killed optimization whose checkpoint exists gets Opt=(<its options>,Restart) alone under the job's %chk; without the checkpoint the last geometry", () => {
    writeFileSync(join(tmp, "k.chk"), "");
    const a = restart("k.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt=(CalcFC) Freq", steps, completed: false, ending: "none", chk: "k.chk" }));
    assert(a.code === 0 && /MODE=opt_restart/.test(a.out) && a.route === "# Opt=(CalcFC,Restart)" && /^%chk=k\.chk$/m.test(a.out), `exit ${a.code}\n${a.out}`);
    const b = restart("k2.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt Freq", steps, completed: false, ending: "none", chk: "none.chk" }));
    assert(b.code === 0 && /MODE=from_geometry/.test(b.out) && /none\.chk not found/.test(b.out), `exit ${b.code}\n${b.out}`);
  });
  check("gaussian-restart-4", "5334: a log no restart fixes (an imaginary frequency, an impossible multiplicity) writes nothing: STATE=NO_RESTART with the skill to use, exit 3", () => {
    const a = restart("im.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt Freq", freq: { route: "#P Geom=AllCheck B3LYP/6-31G(d) Freq", freqs: [-150, 1600, 3800] } }), "--write");
    assert(a.code === 3 && /STATE=NO_RESTART/.test(a.out) && /NEXT=gaussian-fix-imag/.test(a.out), `exit ${a.code}\n${a.out}`);
  });
  check("gaussian-restart-5", "8ef3: a Link1 log whose later job failed asks for that job's input (ERROR give --com, exit 1); a job killed before its first geometry is NO_RESTART, exit 3, no traceback; with --output in another folder %chk names the job's checkpoint from there", () => {
    const two = restart("l2.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt", freq: { route: "#P TD B3LYP/6-31G(d) Geom=Check Guess=Read", freqs: [1600] },
      tail: SCF, ending: "error", link: "l502" }));
    assert(two.code === 1 && /2 jobs \(Link1\).*give --com/.test(two.out), `Link1: exit ${two.code}\n${two.out}`);
    const none = restart("ng.log", [" Entering Gaussian System", " %chk=ng.chk", " #P B3LYP/6-31G(d) Opt", "", " Charge =  0 Multiplicity = 1"].join("\n") + "\n");
    assert(none.code === 3 && /STATE=NO_RESTART/.test(none.out) && !/Traceback/.test(none.out), `no geometry: exit ${none.code}\n${none.out}`);
    writeFileSync(join(tmp, "o.chk"), "");
    mkdirSync(join(tmp, "sub"), { recursive: true });
    const o = restart("o.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt", steps, completed: false, ending: "none", chk: "o.chk" }), "--output", join(tmp, "sub", "o_r.com"));
    assert(o.code === 0 && /MODE=opt_restart/.test(o.out) && /^%chk=\.\.\/o\.chk$/m.test(o.out), `--output elsewhere: exit ${o.code}\n${o.out}`);
  });
} finally {
  report();
}
