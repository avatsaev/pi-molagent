// lammps-run: one check per fixed problem of its scripts (the problem id is in each description).
import { join } from "node:path";
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync, chmodSync } from "node:fs";
import { PKG, check, assert, run, report, tempDir, skillDir } from "../lib.mjs";

const S = join(skillDir("lammps-run"), "scripts");
const WATER = join(skillDir("forcefield-opls"), "data", "water");
// A folder with a molagent config (slurm, a partition), the shipped TIP4P water copied in as <name>, its settings beside.
const setup = (tag, name, cfgExtra = {}) => {
  const dir = tempDir(`lr-${tag}`);
  const cfg = join(dir, "molagent.json");
  writeFileSync(cfg, JSON.stringify({ runner: { mode: "slurm", slurm: { default_partition: "p" } }, ...cfgExtra }));
  copyFileSync(join(WATER, "tip4p.data"), join(dir, name));
  copyFileSync(join(WATER, "settings.lammps"), join(dir, "settings.lammps"));
  return { dir, env: { MOLAGENT_PKG_ROOT: PKG, MOLAGENT_EFFECTIVE_CONFIG: cfg, PYTHONDONTWRITEBYTECODE: "1" } };
};
const plan = (env, ...args) => run("bash", [join(S, "lammps.sh"), "plan", ...args], env);
// A finished run folder for verify_run.py: plan.json, results/lammps.log and a 3-atom result inside its box.
const runFolder = (mode, log) => {
  const dir = tempDir("lr-verify");
  mkdirSync(join(dir, ".job")); mkdirSync(join(dir, "results"));
  const res = join(dir, "results", `${mode}.data`);
  writeFileSync(res, ["LAMMPS data file", "", "3 atoms", "", "0 10 xlo xhi", "0 10 ylo yhi", "0 10 zlo zhi", "",
    "Atoms # full", "", "1 1 1 -0.8 5 5 5", "2 1 2 0.4 5.9 5 5", "3 1 2 0.4 5 5.9 5", ""].join("\n"));
  writeFileSync(join(dir, ".job", "plan.json"), JSON.stringify({ mode, atoms: 3, result: res,
    input: { path: join(dir, "in.data"), format: "data" } }));
  writeFileSync(join(dir, "results", "lammps.log"), log);
  return dir;
};

check("lammps-run-1", "0ac6: plan reads a LAMMPS data file named .lmps", () => {
  const { dir, env } = setup("lmps", "water.lmps");
  const r = plan(env, join(dir, "water.lmps"), join(dir, "nvt"), "--mode", "nvt");
  rmSync(dir, { recursive: true, force: true });
  assert(r.code === 0 && /STATE=PLANNED/.test(r.out), `exit ${r.code}\n${(r.out + r.err).slice(-300)}`);
});

check("lammps-run-2", "50b3: the energy is the PotEng column (E_pair of a minimisation); a non-finite number of the last thermo line fails", () => {
  const npt = runFolder("npt", ["   Step          Temp          Press          PotEng         KinEng         TotEng        Density",
    "         0   300            7345.9898      104.52009      177.95436      282.47445      0.39999999",
    "    100000   269.26586     -764.73572     -1006.83        159.72345     -847.10658      1.0177655",
    "Loop time of 73.0889 on 32 procs for 100000 steps with 300 atoms", ""].join("\n"));
  const relax = runFolder("relax", ["   Step          Temp          E_pair         E_mol          TotEng         Press",
    "      1500   0             -190.1934       35.41          -154.7834      -12.5", "Loop time of 1.2 on 1 procs", ""].join("\n"));
  const infPress = runFolder("npt", readFileSync(join(npt, "results", "lammps.log"), "utf8").replace("-764.73572", "inf"));
  const a = run("python3", [join(S, "verify_run.py"), npt]);
  const b = run("python3", [join(S, "verify_run.py"), relax]);
  const c = run("python3", [join(S, "verify_run.py"), infPress]);
  for (const d of [npt, relax, infPress]) rmSync(d, { recursive: true, force: true });
  assert(/energy finite\s+ok\s+last PotEng -1007\b/.test(a.out), `npt: ${a.out}`);
  assert(/energy finite\s+ok\s+last E_pair -190.2\b/.test(b.out), `relax: ${b.out}`);
  assert(c.code === 1 && /energy finite\s+FAIL\s+last PotEng -1007; not finite or above 1e12: Press/.test(c.out), `inf Press: ${c.out}`);
});

// status of a RUNNING plan, with a squeue on PATH that answers `answer` on stderr and exits `code`
const statusWith = (stdout, stderr, code) => {
  const dir = tempDir("lr-status");
  mkdirSync(join(dir, "run", ".job"), { recursive: true }); mkdirSync(join(dir, "bin"));
  writeFileSync(join(dir, "run", ".job", "STATE"), "RUNNING\n");
  writeFileSync(join(dir, "run", ".job", "jobid"), "12345\n");
  const sq = join(dir, "bin", "squeue");
  writeFileSync(sq, `#!/bin/sh\n[ -n "${stdout}" ] && echo "${stdout}"\n[ -n "${stderr}" ] && echo "${stderr}" >&2\nexit ${code}\n`);
  chmodSync(sq, 0o755);
  const r = run("bash", [join(S, "lammps.sh"), "status", join(dir, "run")], { PATH: `${join(dir, "bin")}:${process.env.PATH}` });
  rmSync(dir, { recursive: true, force: true });
  return (r.out.match(/^STATE=(\S+)/m) || [])[1];
};
check("lammps-run-3", "6a56: status says VANISHED for a job squeue no longer knows, RUNNING while it runs", () => {
  const gone = statusWith("", "slurm_load_jobs error: Invalid job id specified", 1);
  const live = statusWith("RUNNING", "", 0);
  const down = statusWith("", "slurm_load_jobs error: Unable to contact slurm controller (connect failure)", 1);
  assert(gone === "VANISHED" && live === "RUNNING" && down === "RUNNING", `gone ${gone}, live ${live}, controller down ${down}`);
});

check("lammps-run-4", "b3ff: a failed run names log files that exist", () => {
  const { dir, env } = setup("fail", "tip4p.data", { binaries: { lammps: "false" } });
  const out = join(dir, "relax");
  const p = plan(env, join(dir, "tip4p.data"), out, "--mode", "relax", "--steps", "10");
  assert(p.code === 0, `plan exit ${p.code}\n${p.err.slice(-300)}`);
  // an mpirun on PATH that runs its program without MPI: a real one inside a batch job can stop the job
  mkdirSync(join(dir, "bin"), { recursive: true });
  writeFileSync(join(dir, "bin", "mpirun"), '#!/bin/bash\n[ "$1" = "-np" ] && shift 2\nexec "$@"\n');
  chmodSync(join(dir, "bin", "mpirun"), 0o755);
  const j = run("bash", [join(S, "job_body.sh"), out], { ...env, PATH: `${join(dir, "bin")}:${process.env.PATH}` });
  const named = (j.out.match(/^FAILED: .* see (\S+)$/m) || [])[1];
  rmSync(join(out, "results", "REPORT.md"), { force: true });
  const st = run("bash", [join(S, "lammps.sh"), "status", out], env);
  const next = (st.out.match(/^NEXT=read (\S+)/m) || [])[1];
  const ok = named && existsSync(join(out, named)) && next && existsSync(next);
  rmSync(dir, { recursive: true, force: true });
  assert(ok, `job_body names ${named}, status names ${next}\n${j.out.slice(-300)}`);
});

check("lammps-run-5", "5276: plan prints and writes PLAN.txt when the options come first", () => {
  const { dir, env } = setup("order", "tip4p.data");
  const out = join(dir, "relax");
  const r = plan(env, "--mode", "relax", join(dir, "tip4p.data"), out);
  const ok = r.code === 0 && existsSync(join(out, ".job", "PLAN.txt")) && /^PLAN /m.test(r.out);
  rmSync(dir, { recursive: true, force: true });
  assert(ok, `exit ${r.code}, PLAN.txt written: ${ok}\n${r.out.slice(-300)}`);
});

check("lammps-run-6", "803b: a .mol2 relax records and shows no settings file", () => {
  const { dir, env } = setup("mol2set", "tip4p.data");
  writeFileSync(join(dir, "water.mol2"), ["@<TRIPOS>MOLECULE", "water", " 3 2 1 0 0", "SMALL", "NO_CHARGES", "",
    "@<TRIPOS>ATOM", "      1 O1   0.0000  0.0000  0.0000 O.3  1 WAT  0.0000",
    "      2 H1   0.7570  0.0000  0.5859 H    1 WAT  0.0000", "      3 H2  -0.7570  0.0000  0.5859 H    1 WAT  0.0000",
    "@<TRIPOS>BOND", "     1     1     2 1", "     2     1     3 1", ""].join("\n"));
  const out = join(dir, "relax");
  const r = plan(env, join(dir, "water.mol2"), out, "--mode", "relax");
  const pl = r.code === 0 ? JSON.parse(readFileSync(join(out, ".job", "plan.json"), "utf8")) : {};
  rmSync(dir, { recursive: true, force: true });
  assert(r.code === 0 && pl.settings === null && !/^\s+settings\s/m.test(r.out),
    `exit ${r.code}, settings ${JSON.stringify(pl.settings)}\n${r.out.slice(-300)}`);
});

check("lammps-run-7", "6df7: plan stops with exit 2 on a data file that cannot be read, also with --uncharged", () => {
  const { dir, env } = setup("empty", "tip4p.data");
  writeFileSync(join(dir, "empty.data"), "");
  writeFileSync(join(dir, "text.data"), "this is not a LAMMPS data file\n");
  const a = plan(env, join(dir, "empty.data"), join(dir, "nvt"), "--mode", "nvt");
  const b = plan(env, join(dir, "empty.data"), join(dir, "nvt_u"), "--mode", "nvt", "--uncharged");
  const c = plan(env, join(dir, "text.data"), join(dir, "nvt_t"), "--mode", "nvt", "--uncharged");
  rmSync(dir, { recursive: true, force: true });
  assert([a, b, c].every((r) => r.code === 2 && /cannot be read/.test(r.err)),
    `exit ${a.code}, with --uncharged ${b.code} and ${c.code}\n${(b.out + b.err).slice(-300)}`);
});

// A finished run in a triclinic box 0..10 with tilts xy 4, xz -3, yz 2: atoms at fractional (a, b, c).
const tiltedFolder = (fracs) => {
  const dir = runFolder("nvt", ["   Step          Temp          Press          PotEng", "       100   300   1.0   -5.0",
    "Loop time of 1 on 1 procs", ""].join("\n"));
  const rows = fracs.map(([a, b, c], i) => `${i + 1} 1 1 0.0 ${10 * a + 4 * b - 3 * c} ${10 * b + 2 * c} ${10 * c}`);
  writeFileSync(join(dir, "results", "nvt.data"), ["LAMMPS data file", "", `${fracs.length} atoms`, "", "0 10 xlo xhi",
    "0 10 ylo yhi", "0 10 zlo zhi", "4 -3 2 xy xz yz", "", "Atoms # full", "", ...rows, ""].join("\n"));
  writeFileSync(join(dir, ".job", "plan.json"), JSON.stringify({ mode: "nvt", atoms: fracs.length,
    result: join(dir, "results", "nvt.data"), input: { path: join(dir, "in.data"), format: "data" } }));
  return dir;
};
// A cell with negative tilts and atoms on its faces, made by hand; extra rows are added as given.
const FACE_ATOMS = ["1 1 1 0.0 -8.57 7.714999999999999 3.2350000000000003", "2 2 1 0.0 2.22 -0.050000000000000044 3.2350000000000003",
  "3 3 1 0.0 1.5200000000000005 9.665 -3.3", "4 4 1 0.0 -5.17 1.9 -3.3", "5 5 1 0.0 8.910000000000002 7.714999999999999 3.2350000000000003",
  "6 6 1 0.0 -1.8799999999999994 15.48 3.2350000000000003", "7 7 1 0.0 -1.1799999999999997 5.764999999999999 9.77",
  "8 8 1 0.0 5.510000000000001 13.53 9.77", "9 9 1 0.0 -11.969999999999999 13.53 9.77", "10 10 1 0.0 9.61 -2.0 9.77",
  "11 11 1 0.0 -5.226 9.261 8.463000000000001", "12 12 1 0.0 -2.3466666666666667 11.863333333333332 -1.9929999999999997"];
const faceFolder = (extra) => {
  const dir = tiltedFolder([[0.5, 0.5, 0.5]]);
  const rows = [...FACE_ATOMS, ...extra];
  writeFileSync(join(dir, "results", "nvt.data"), ["faces neg", "", `${rows.length} atoms`, "", "-5.17 12.31 xlo xhi", "1.9 17.43 ylo yhi",
    "-3.3 9.77 zlo zhi", "-4.1 -2.7 -3.9 xy xz yz", "", "Atoms # full", "", ...rows, ""].join("\n"));
  writeFileSync(join(dir, ".job", "plan.json"), JSON.stringify({ mode: "nvt", atoms: rows.length,
    result: join(dir, "results", "nvt.data"), input: { path: join(dir, "in.data"), format: "data" } }));
  return dir;
};
const insideLine = (d) => (run("python3", [join(S, "verify_run.py"), d]).out.match(/atoms inside the box.*$/m) || [""])[0];
check("lammps-run-8", "b57b: in a triclinic box an atom is inside when it lies in the tilted cell, a face within 1e-9; plan takes the box", () => {
  const inside = tiltedFolder([[0.98, 0.9, 0.1], [0.02, 0.1, 0.9], [0.5, 0.5, 0.5]]);   // two beyond xlo..xhi
  const out = tiltedFolder([[0.5, 0.5, 0.5], [-0.1, 0.9, 0.1]]);                       // one within xlo..xhi
  const faces = faceFolder([]);                                                        // atoms 1 and 5 on faces
  const far = faceFolder(["13 13 1 0.0 9.434400000000002 7.714999999999999 3.2350000000000003"]);   // fractional 1.03
  const near = faceFolder(["13 13 1 0.0 8.9100000874 7.714999999999999 3.2350000000000003"]);       // 1 + 5e-9
  const a = insideLine(inside), b = insideLine(out), f = insideLine(faces), g = insideLine(far), h = insideLine(near);
  const { dir, env } = setup("tric", "tip4p.data");
  writeFileSync(join(dir, "tric.data"), readFileSync(join(dir, "tip4p.data"), "utf8").replace(/^(.*zlo zhi.*)$/m, "$1\n 1.0 0.5 0.0 xy xz yz"));
  const p = plan(env, join(dir, "tric.data"), join(dir, "nvt"), "--mode", "nvt");
  for (const d of [inside, out, faces, far, near, dir]) rmSync(d, { recursive: true, force: true });
  assert(/ok\s+all inside/.test(a) && /FAIL\s+1 outside/.test(b) && /ok\s+all inside/.test(f) && /FAIL\s+1 outside/.test(g) &&
    /FAIL\s+1 outside/.test(h) && p.code === 0, `inside: ${a}; outside: ${b}; faces: ${f}; 1.03: ${g}; 1+5e-9: ${h}; plan exit ${p.code}`);
});

check("lammps-run-9", "6e0b, b20c: plan stops on an output folder with a space, reads a data file named with one, replaces only its own copy", () => {
  const { dir, env } = setup("space", "water box.data");
  const a = plan(env, join(dir, "water box.data"), join(dir, "out dir"), "--mode", "nvt");
  const b = plan(env, join(dir, "water box.data"), join(dir, "nvt"), "--mode", "nvt");
  const deck = b.code === 0 ? readFileSync(join(dir, "nvt", "in.lammps"), "utf8") : "";
  // the input changes; planned again into the same folder, the plan's own copy is replaced
  writeFileSync(join(dir, "water box.data"), readFileSync(join(dir, "water box.data"), "utf8") + "\n");
  const r = plan(env, join(dir, "water box.data"), join(dir, "nvt"), "--mode", "nvt");
  const replaced = readFileSync(join(dir, "nvt", "water_box.data"), "utf8") === readFileSync(join(dir, "water box.data"), "utf8");
  // a copy edited since that plan is not the plan's own any more: plan stops and keeps it
  writeFileSync(join(dir, "nvt", "water_box.data"), "edited by the user\n");
  const e = plan(env, join(dir, "water box.data"), join(dir, "nvt"), "--mode", "nvt");
  const editKept = readFileSync(join(dir, "nvt", "water_box.data"), "utf8") === "edited by the user\n";
  // another file of that name in the structure's own folder: plan stops and keeps it
  writeFileSync(join(dir, "water_box.data"), "the user's own file\n");
  const c = plan(env, join(dir, "water box.data"), dir, "--mode", "nvt");
  const kept = readFileSync(join(dir, "water_box.data"), "utf8") === "the user's own file\n";
  const ok = a.code === 2 && b.code === 0 && /^read_data\s+\S+\/water_box\.data$/m.test(deck) && r.code === 0 && replaced &&
    e.code === 2 && editKept && c.code === 2 && /exists and is another file/.test(c.err) && kept;
  rmSync(dir, { recursive: true, force: true });
  assert(ok, `space folder exit ${a.code}; space name exit ${b.code}, read_data ${(deck.match(/^read_data.*$/m) || [""])[0]}; ` +
    `re-plan exit ${r.code}, copy replaced ${replaced}; edited copy: exit ${e.code}, kept ${editKept}; own folder: exit ${c.code}, kept ${kept}`);
});

check("lammps-run-10", "e3ae: the generic data file of a .mol2 without angles has no empty section", () => {
  const { dir, env } = setup("h2", "tip4p.data");
  writeFileSync(join(dir, "h2.mol2"), ["@<TRIPOS>MOLECULE", "h2", " 2 1 1 0 0", "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
    "      1 H1   0.0000  0.0000  0.0000 H    1 H2  0.0000", "      2 H2   0.9000  0.0000  0.0000 H    1 H2  0.0000",
    "@<TRIPOS>BOND", "     1     1     2 1", ""].join("\n"));
  const r = plan(env, join(dir, "h2.mol2"), join(dir, "relax"), "--mode", "relax");
  const data = r.code === 0 ? readFileSync(join(dir, "relax", "generic.data"), "utf8") : "";
  rmSync(dir, { recursive: true, force: true });
  const empty = data.split(/\n(?=[A-Z][A-Za-z ]+\n)/).filter((s) => /^[A-Z][A-Za-z ]+\n\s*$/.test(s)).map((s) => s.trim());
  assert(r.code === 0 && data && !/^Angles$/m.test(data) && !/^Angle Coeffs$/m.test(data) && empty.length === 0,
    `exit ${r.code}; empty sections ${JSON.stringify(empty)}; Angles header ${/^Angles$/m.test(data)}`);
});

check("lammps-run-11", "fa87: a settings file whose commands are followed by a tab is read", () => {
  const { dir, env } = setup("tabs", "tip4p.data");
  writeFileSync(join(dir, "settings.lammps"), readFileSync(join(WATER, "settings.lammps"), "utf8")
    .replace(/^pair_style\s+/m, "pair_style\t").replace(/^fix\s+/m, "fix\t"));
  const r = plan(env, join(dir, "tip4p.data"), join(dir, "nvt"), "--mode", "nvt");
  const deck = r.code === 0 ? readFileSync(join(dir, "nvt", "in.lammps"), "utf8") : "";
  rmSync(dir, { recursive: true, force: true });
  assert(/^pair_style\s+lj\/cut\/tip4p\/long/m.test(deck) && /^fix\s+\S+\s+all shake/m.test(deck),
    `exit ${r.code}; pair_style ${(deck.match(/^pair_style.*$/m) || [""])[0]}; shake ${/shake/.test(deck)}`);
});

check("lammps-run-12", "c285: a settings file's timestep that differs from --timestep gives an ALERT; the deck keeps --timestep", () => {
  const { dir, env } = setup("ts", "tip4p.data");
  const alerts = (out) => JSON.parse(readFileSync(join(out, ".job", "plan.json"), "utf8")).alerts.filter((x) => /timestep/.test(x));
  const a = plan(env, join(dir, "tip4p.data"), join(dir, "same"), "--mode", "nvt");          // the shipped file: timestep 1.0
  const sameAlerts = a.code === 0 ? alerts(join(dir, "same")) : null;
  writeFileSync(join(dir, "settings.lammps"), readFileSync(join(WATER, "settings.lammps"), "utf8").replace(/^timestep\s+1\.0/m, "timestep        0.5"));
  const b = plan(env, join(dir, "tip4p.data"), join(dir, "diff"), "--mode", "nvt");
  const diffAlerts = b.code === 0 ? alerts(join(dir, "diff")) : null;
  const deck = b.code === 0 ? readFileSync(join(dir, "diff", "in.lammps"), "utf8") : "";
  rmSync(dir, { recursive: true, force: true });
  assert(sameAlerts && sameAlerts.length === 0 && diffAlerts && diffAlerts.length === 1 &&
    /the settings file says 0\.5 fs, the deck uses 1\.0 fs/.test(diffAlerts[0]) && /^timestep\s+1\.0$/m.test(deck),
    `same: ${JSON.stringify(sameAlerts)}; differs: ${JSON.stringify(diffAlerts)}; deck ${(deck.match(/^timestep.*$/m) || [""])[0]}`);
});

// status of a RUNNING plan whose job squeue no longer knows, with or without the job's log
const vanished = (withLog) => {
  const dir = tempDir("lr-vanish");
  mkdirSync(join(dir, "run", ".job"), { recursive: true }); mkdirSync(join(dir, "bin"));
  writeFileSync(join(dir, "run", ".job", "STATE"), "RUNNING\n");
  writeFileSync(join(dir, "run", ".job", "jobid"), "12345\n");
  if (withLog) writeFileSync(join(dir, "run", ".job", "job_12345.log"), "log\n");
  writeFileSync(join(dir, "bin", "squeue"), "#!/bin/sh\necho 'slurm_load_jobs error: Invalid job id specified' >&2\nexit 1\n");
  chmodSync(join(dir, "bin", "squeue"), 0o755);
  const r = run("bash", [join(S, "lammps.sh"), "status", join(dir, "run")], { PATH: `${join(dir, "bin")}:${process.env.PATH}` });
  const next = (r.out.match(/^NEXT=(.*)$/m) || [])[1] || "";
  const named = [...next.matchAll(/(\/\S+\.log)/g)].map((m) => m[1]);
  const ok = named.every((f) => existsSync(f)) && /sacct -j 12345/.test(next) && (named.length === (withLog ? 1 : 0));
  rmSync(dir, { recursive: true, force: true });
  return { ok, next };
};
check("lammps-run-13", "2744: VANISHED names the job log only when it exists, and sacct -j <id>", () => {
  const a = vanished(false), b = vanished(true);
  assert(a.ok && b.ok, `no log: ${a.next}; with log: ${b.next}`);
});

check("lammps-run-14", "5cb8: a number of 1e12 or more in the last thermo line fails", () => {
  const dir = runFolder("npt", ["   Step          Temp          Press          PotEng         KinEng         TotEng        Density",
    "    100000   269.26586     5.0e12     -1006.83        159.72345     -847.10658      1.0177655",
    "Loop time of 73.0889 on 32 procs for 100000 steps with 300 atoms", ""].join("\n"));
  const r = run("python3", [join(S, "verify_run.py"), dir]);
  rmSync(dir, { recursive: true, force: true });
  assert(r.code === 1 && /energy finite\s+FAIL\s+last PotEng -1007; not finite or above 1e12: Press/.test(r.out), r.out);
});

check("lammps-run-15", "76ff: run stops when the config cannot be staged", () => {
  // runner.mode dry-run: the temporary folder is under /tmp, which run refuses in slurm mode before staging
  const { dir, env } = setup("stage", "tip4p.data", { runner: { mode: "dry-run", slurm: { default_partition: "p" } } });
  const out = join(dir, "nvt");
  const p = plan(env, join(dir, "tip4p.data"), out, "--mode", "nvt");
  chmodSync(join(out, ".job"), 0o555);
  const r = run("bash", [join(S, "lammps.sh"), "run", out], env);
  chmodSync(join(out, ".job"), 0o755);
  const wrote = existsSync(join(out, "job.sh"));
  rmSync(dir, { recursive: true, force: true });
  assert(p.code === 0 && r.code === 4 && !/STATE=DRY_RUN/.test(r.out) && !wrote,
    `plan ${p.code}; run exit ${r.code}, ${/STATE=DRY_RUN/.test(r.out) ? "went on to STATE=DRY_RUN" : "stopped"}, job.sh written ${wrote}\n${r.err.slice(-300)}`);
});

check("lammps-run-16", "1224: lammps.sh --help prints the usage lines only", () => {
  const r = run("bash", [join(S, "lammps.sh"), "--help"]);
  assert(r.code === 0 && /lammps\.sh plan/.test(r.out) && !/set -uo|pipefail/.test(r.out), r.out);
});

// The generic data file that plan writes for a made-up .mol2 of <atoms> [name, x, y, SYBYL type] and <bonds>
// [a, b, mol2 bond type, ...]; rows(name) gives the fields of each row of a section, from its header to the next.
const genericData = (tag, atoms, bonds) => {
  const { dir, env } = setup(tag, "tip4p.data");
  writeFileSync(join(dir, `${tag}.mol2`), ["@<TRIPOS>MOLECULE", tag, `${atoms.length} ${bonds.length} 1 0 0`, "SMALL",
    "NO_CHARGES", "", "@<TRIPOS>ATOM", ...atoms.map(([n, x, y, t], i) => `${i + 1} ${n} ${x} ${y} 0.0 ${t} 1 MOL 0.0`),
    "@<TRIPOS>BOND", ...bonds.map(([a, b, o], i) => `${i + 1} ${a} ${b} ${o}`), ""].join("\n"));
  const r = plan(env, join(dir, `${tag}.mol2`), join(dir, "relax"), "--mode", "relax");
  const data = r.code === 0 ? readFileSync(join(dir, "relax", "generic.data"), "utf8") : "";
  rmSync(dir, { recursive: true, force: true });
  const rows = (name) => {
    const lines = data.split("\n"), at = lines.findIndex((l) => l.split("#")[0].trim() === name), out = [];
    for (const l of at < 0 ? [] : lines.slice(at + 1)) {
      const t = l.split("#")[0].trim();
      if (/^[A-Za-z]/.test(t)) break;
      if (t) out.push(t.split(/\s+/));
    }
    return out;
  };
  return { code: r.code, rows };
};
// 3-vinyl-5-cyanobenzamide: the ring ar; C-C 1 and 2; C=O 2; the amide C-N am (N9 is N.am); C#N 3; one N-H un;
// each bond with the r0 of its order
const ORDERS_ATOMS = [["C1", 1.39, 0, "C.ar"], ["C2", 0.695, 1.2038, "C.ar"], ["C3", -0.695, 1.2038, "C.ar"],
  ["C4", -1.39, 0, "C.ar"], ["C5", -0.695, -1.2038, "C.ar"], ["C6", 0.695, -1.2038, "C.ar"], ["C7", 2.89, 0, "C.2"],
  ["O8", 3.505, 1.0652, "O.2"], ["N9", 3.565, -1.1691, "N.am"], ["C10", -1.43, 2.4768, "C.2"],
  ["C11", -0.76, 3.6373, "C.2"], ["C12", -1.41, -2.4422, "C.1"], ["N13", -1.99, -3.4468, "N.1"],
  ["H14", 4.575, -1.1691, "H"], ["H15", 3.06, -2.0438, "H"], ["H16", -2.51, 2.4768, "H"], ["H17", 0.32, 3.6373, "H"],
  ["H18", -1.3, 4.5726, "H"], ["H19", 1.235, 2.1391, "H"], ["H20", -2.47, 0, "H"], ["H21", 1.235, -2.1391, "H"]];
const ORDERS_BONDS = [[1, 2, "ar", 1.42], [2, 3, "ar", 1.42], [3, 4, "ar", 1.42], [4, 5, "ar", 1.42],
  [5, 6, "ar", 1.42], [6, 1, "ar", 1.42], [1, 7, "1", 1.50], [7, 8, "2", 1.24], [7, 9, "am", 1.365], [9, 14, "1", 1.03],
  [9, 15, "un", 1.03], [3, 10, "1", 1.50], [10, 11, "2", 1.34], [10, 16, "1", 1.07], [11, 17, "1", 1.07],
  [11, 18, "1", 1.07], [5, 12, "1", 1.50], [12, 13, "3", 1.14], [2, 19, "1", 1.07], [4, 20, "1", 1.07],
  [6, 21, "1", 1.07]];

check("lammps-run-17", "977e: each bond of the generic field has r0 = the two atoms' covalent radii (Pyykko) for its mol2 bond type: 1, 2, 3, ar and am, any other type as 1", () => {
  const { code, rows } = genericData("orders", ORDERS_ATOMS, ORDERS_BONDS);
  const r0 = Object.fromEntries(rows("Bond Coeffs").map((f) => [f[0], +f[2]]));
  const got = Object.fromEntries(rows("Bonds").map((f) => [`${f[2]}-${f[3]}`, r0[f[1]]]));
  const bad = ORDERS_BONDS.filter(([a, b, , want]) => !(Math.abs(got[`${a}-${b}`] - want) < 1e-4))
    .map(([a, b, o, want]) => `${a}-${b} (${o}): ${got[`${a}-${b}`]}, not ${want}`);
  assert(code === 0 && Object.keys(got).length === ORDERS_BONDS.length && bad.length === 0,
    `exit ${code}; ${Object.keys(got).length} bonds read; ${bad.join("; ")}`);
});

check("lammps-run-18", "fed3: an angle of the generic field centred on an N.am or a C.cat atom has theta0 120, as on N.pl3", () => {
  // the amide N9 of the made-up benzamide; guanidinium, C1 (C.cat) with three N.pl3
  const guan = [["C1", 0, 0, "C.cat"], ["N2", 1.33, 0, "N.pl3"], ["N3", -0.665, 1.1518, "N.pl3"],
    ["N4", -0.665, -1.1518, "N.pl3"], ["H5", 1.835, 0.8747, "H"], ["H6", 1.835, -0.8747, "H"], ["H7", -1.6825, 1.1518, "H"],
    ["H8", -0.1525, 2.0265, "H"], ["H9", -1.6825, -1.1518, "H"], ["H10", -0.1525, -2.0265, "H"]];
  const guanBonds = [[1, 2, "ar"], [1, 3, "ar"], [1, 4, "ar"], [2, 5, "1"], [2, 6, "1"], [3, 7, "1"], [3, 8, "1"],
    [4, 9, "1"], [4, 10, "1"]];
  const centred = (tag, atoms, bonds, centre) => {
    const { code, rows } = genericData(tag, atoms, bonds);
    const theta = Object.fromEntries(rows("Angle Coeffs").map((f) => [f[0], +f[2]]));
    return { code, got: rows("Angles").filter((f) => +f[3] === centre).map((f) => theta[f[1]]) };
  };
  const am = centred("benzamide", ORDERS_ATOMS, ORDERS_BONDS, 9), cat = centred("guanidinium", guan, guanBonds, 1);
  const ok = (x) => x.code === 0 && x.got.length === 3 && x.got.every((v) => v === 120);
  assert(ok(am) && ok(cat), `N.am N9: exit ${am.code}, theta0 ${JSON.stringify(am.got)}; ` +
    `C.cat C1: exit ${cat.code}, theta0 ${JSON.stringify(cat.got)}`);
});

check("lammps-run-19", "6284: a data file that names its improper style after Improper Coeffs (Improper Coeffs  # cvff) gets that improper_style in the deck; a settings.lammps beside it wins", () => {
  const dir = tempDir("lr-6284");
  const cfg = join(dir, "molagent.json");
  writeFileSync(cfg, JSON.stringify({ runner: { mode: "slurm", slurm: { default_partition: "p" } },
                                      lammps_defaults: { improper_style: "harmonic" } }));
  const env = { MOLAGENT_PKG_ROOT: PKG, MOLAGENT_EFFECTIVE_CONFIG: cfg, PYTHONDONTWRITEBYTECODE: "1" };
  const src = join(skillDir("forcefield-opls"), "examples", "outputs", "whole_vs_fragmented", "whole", "final.lmp");
  const text = readFileSync(src, "utf8");
  const style = (name, body, settings) => {
    const d = join(dir, name);
    mkdirSync(d);
    writeFileSync(join(d, "pm6.lmp"), body);
    if (settings) writeFileSync(join(d, "settings.lammps"), settings);
    const r = plan(env, join(d, "pm6.lmp"), join(d, "nvt"), "--mode", "nvt");
    const deck = existsSync(join(d, "nvt", "in.lammps")) ? readFileSync(join(d, "nvt", "in.lammps"), "utf8") : "";
    return { r, imp: (deck.match(/^improper_style\s+(\S+)/m) || [])[1] };
  };
  const named = style("named", text);
  const beside = style("beside", text, "improper_style harmonic\n");
  rmSync(dir, { recursive: true, force: true });
  assert(/^Improper Coeffs\s+# cvff$/m.test(text), "the example's final.lmp does not name cvff after Improper Coeffs");
  assert(named.r.code === 0 && named.imp === "cvff" && /improper_style\s+cvff, as the data file names it/.test(named.r.out),
         `named: exit ${named.r.code}, improper_style ${named.imp}\n${(named.r.out + named.r.err).slice(-300)}`);
  assert(beside.r.code === 0 && beside.imp === "harmonic", `settings.lammps beside: exit ${beside.r.code}, improper_style ${beside.imp}`);
});

check("lammps-run-20", "43d0: a data file without the comment gets the improper_style of its improper coefficient lines, 3 values cvff, 2 values harmonic; a file without impropers gets cvff, the built-in default of lammps_defaults", () => {
  const dir = tempDir("lr-cvffdef");
  const cfg = join(dir, "molagent.json");
  writeFileSync(cfg, JSON.stringify({ runner: { mode: "slurm", slurm: { default_partition: "p" } } }));
  const env = { MOLAGENT_PKG_ROOT: PKG, MOLAGENT_EFFECTIVE_CONFIG: cfg, PYTHONDONTWRITEBYTECODE: "1" };
  const ex = join(skillDir("forcefield-opls"), "examples", "outputs");
  const bare = (p) => readFileSync(p, "utf8").replace(/^Improper Coeffs\s+#\s*\S+$/m, "Improper Coeffs");
  const style = (name, body) => {
    const d = join(dir, name);
    mkdirSync(d);
    writeFileSync(join(d, "in.lmp"), body);
    const r = plan(env, join(d, "in.lmp"), join(d, "nvt"), "--mode", "nvt");
    const deck = existsSync(join(d, "nvt", "in.lammps")) ? readFileSync(join(d, "nvt", "in.lammps"), "utf8") : "";
    return { r, imp: (deck.match(/^improper_style\s+(\S+)/m) || [])[1] };
  };
  const three = style("three", bare(join(ex, "whole_vs_fragmented", "whole", "final.lmp")));
  const two = style("two", bare(join(ex, "improper_styles", "harmonic", "final.lmp")));
  const none = style("none", readFileSync(join(WATER, "tip4p.data"), "utf8"));
  rmSync(dir, { recursive: true, force: true });
  assert(three.r.code === 0 && three.imp === "cvff" && /improper_style\s+cvff, by the 3 values of the data file's improper coefficients/.test(three.r.out),
         `3 values: exit ${three.r.code}, improper_style ${three.imp}\n${(three.r.out + three.r.err).slice(-300)}`);
  assert(two.r.code === 0 && two.imp === "harmonic", `2 values: exit ${two.r.code}, improper_style ${two.imp}\n${(two.r.out + two.r.err).slice(-300)}`);
  assert(none.imp === "cvff", `no impropers: exit ${none.r.code}, improper_style ${none.imp}\n${(none.r.out + none.r.err).slice(-300)}`);
});

check("lammps-run-21", "b3b8: an atom outside the box of the result is named as outside the box; the check fails and quarantines the result", () => {
  const dir = runFolder("nvt", ["   Step   Temp   PotEng", "   100   300   -10.5", "Loop time of 1 on 1 procs", ""].join("\n"));
  const res = join(dir, "results", "nvt.data");
  writeFileSync(res, readFileSync(res, "utf8").replace("3 1 2 0.4 5 5.9 5", "3 1 2 0.4 10.4 5 5"));
  const r = run("python3", [join(S, "verify_run.py"), dir]);
  const line = (r.out.match(/atoms inside the box.*$/m) || [""])[0];
  const quarantined = existsSync(`${res}.QUARANTINE`);
  rmSync(dir, { recursive: true, force: true });
  assert(r.code === 1 && /FAIL\s+1 outside the box$/.test(line) && !/refuse/.test(r.out) && quarantined,
         `exit ${r.code}, quarantined ${quarantined}: ${line}`);
});

check("lammps-run-22", "shake: nvt at 2 fs or more without SHAKE in the settings gives an ALERT; 1 fs, or a settings file with SHAKE, gives none; nothing adds SHAKE", () => {
  const { dir, env } = setup("shake", "tip4p.data");
  const shake = (out) => JSON.parse(readFileSync(join(out, ".job", "plan.json"), "utf8")).alerts.filter((x) => /without SHAKE/.test(x));
  const a = plan(env, join(dir, "tip4p.data"), join(dir, "with2"), "--mode", "nvt", "--timestep", "2");
  const withShake = a.code === 0 ? shake(join(dir, "with2")) : null;
  writeFileSync(join(dir, "settings.lammps"), readFileSync(join(WATER, "settings.lammps"), "utf8").replace(/^fix\s+rigidwater.*$/m, ""));
  const b = plan(env, join(dir, "tip4p.data"), join(dir, "no2"), "--mode", "nvt", "--timestep", "2");
  const no2 = b.code === 0 ? shake(join(dir, "no2")) : null;
  const deck = b.code === 0 ? readFileSync(join(dir, "no2", "in.lammps"), "utf8") : "";
  const c = plan(env, join(dir, "tip4p.data"), join(dir, "no1"), "--mode", "nvt", "--timestep", "1");
  const no1 = c.code === 0 ? shake(join(dir, "no1")) : null;
  rmSync(dir, { recursive: true, force: true });
  assert(withShake && withShake.length === 0 && no2 && no2.length === 1 && /timestep 2\.0 fs without SHAKE/.test(no2[0]) &&
    no1 && no1.length === 0 && !/^fix\s.*\bshake\b/m.test(deck),
    `with SHAKE 2 fs: ${JSON.stringify(withShake)}; without 2 fs: ${JSON.stringify(no2)}; without 1 fs: ${JSON.stringify(no1)}; fix shake in deck ${/^fix\s.*\bshake\b/m.test(deck)}`);
});

check("lammps-run-23", "69eb: --mode equilibrate writes a deck that minimises, runs the 21 stages of the 21-step protocol with a restart file after each, and ends with the hold, the data file and a restart file", () => {
  const { dir, env } = setup("equil", "tip4p.data");
  const out = join(dir, "equilibrate");
  const r = plan(env, join(dir, "tip4p.data"), out, "--mode", "equilibrate");
  const deck = existsSync(join(out, "in.lammps")) ? readFileSync(join(out, "in.lammps"), "utf8") : "";
  const runs = [...deck.matchAll(/^run\s+(\d+)/gm)].map((m) => +m[1]);
  const npt = [...deck.matchAll(/^fix\s+eq all npt temp 300 300 100\.0 iso (\S+)/gm)].map((m) => +m[1]);
  rmSync(dir, { recursive: true, force: true });
  assert(r.code === 0 && /protocol\s+21step: 21 stages, 1\.56 ns/.test(r.out), `exit ${r.code}\n${(r.out + r.err).slice(-500)}`);
  assert(/^minimize /m.test(deck) && deck.indexOf("minimize") < deck.indexOf("velocity"), "no minimisation before the stages");
  assert(runs.length === 21 && runs.reduce((a, b) => a + b, 0) === 1560000 && runs[20] === 800000, `runs ${runs}`);
  assert(JSON.stringify(npt) === JSON.stringify([1000, 30000, 50000, 25000, 5000, 500, 1]), `NPT pressures ${npt}`);
  assert((deck.match(/^write_restart\s+\S+stage_[ab]\.restart/gm) || []).length === 21, "not 21 stage restart files");
  assert(/^write_data\s+\S+equilibrate\.data\nwrite_restart\s+\S+equilibrate\.restart/m.test(deck), "no data file and restart file at the end");
});

check("lammps-run-24", "acf6: a finished NPT run leaves its restart file, results/equilibration.txt from equilibration-check, a REPORT.md with its runs and verdict, and status prints EQUILIBRATION", () => {
  const { dir, env } = setup("eqv", "tip4p.data", { binaries: { lammps: join(tempDir("lr-bin"), "lmp") } });
  const lmp = JSON.parse(readFileSync(env.MOLAGENT_EFFECTIVE_CONFIG, "utf8")).binaries.lammps;
  // a stand-in LAMMPS: a steady thermo block in the log, the input data file as the result, an empty restart file
  writeFileSync(lmp, `#!/bin/bash
while [ $# -gt 0 ]; do case "$1" in -in) IN=$2; shift 2;; -log) LOG=$2; shift 2;; *) shift;; esac; done
DATA=$(awk '$1=="read_data"{print $2}' "$IN"); RES=$(awk '$1=="write_data"{print $2}' "$IN"); RST=$(awk '$1=="write_restart"{f=$2} END{print f}' "$IN")
{ echo "LAMMPS (7 Feb 2024)"; echo "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes"
  echo "   Step          Temp          Press          PotEng         KinEng         TotEng        Density"
  for i in $(seq 0 200); do awk -v i=$i 'BEGIN{printf "%10d   %.4f   %.4f   %.4f   %.4f   %.4f   %.6f\\n", i*500, 300+5*sin(i*2.3), 10*sin(i*1.7), -100+sin(i*1.1), 50+sin(i*0.9), -50+sin(i*1.3), 1.0+0.001*sin(i*2.9)}'; done
  echo "Loop time of 1.0 on 1 procs for 100000 steps with 3 atoms"; echo "Total wall time: 0:00:01"; } > "$LOG"
cp "$DATA" "$RES"; : > "$RST"
`);
  chmodSync(lmp, 0o755);
  const out = join(dir, "npt");
  const p = plan(env, join(dir, "tip4p.data"), out, "--mode", "npt");
  const j = run("bash", [join(S, "job_body.sh"), out], env);
  const st = run("bash", [join(S, "lammps.sh"), "status", out], env);
  const rep = existsSync(join(out, "results", "REPORT.md")) ? readFileSync(join(out, "results", "REPORT.md"), "utf8") : "";
  const restart = existsSync(join(out, "results", "npt.restart"));
  rmSync(dir, { recursive: true, force: true });
  assert(p.code === 0 && j.code === 0, `plan ${p.code}, job ${j.code}\n${(j.out + j.err).slice(-600)}`);
  assert(restart, "no results/npt.restart");
  assert(/^STATE=DONE/m.test(st.out) && /^EQUILIBRATION=PASS/m.test(st.out), `status:\n${st.out}`);
  assert(/## Runs/.test(rep) && /\| 1 \|  \| run \| complete \| 0\.\.100000 \|/.test(rep) && /## Equilibration of the last run/.test(rep) && /VERDICT=PASS/.test(rep),
    `REPORT.md:\n${rep.slice(-1200)}`);
});

report();
