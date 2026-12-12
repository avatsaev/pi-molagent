// gaussian-irc: one check per fixed problem (the problem id is in each description), on made-up water logs.
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";
import { gaussLog } from "../gaussian-diagnose/fixtures.mjs";

const S = join(skillDir("gaussian-irc"), "scripts", "irc.py");
const tmp = tempDir("gaussian-irc");
const TS = "#P B3LYP/6-31G(d) Opt=(TS,CalcFC) Freq";
const ts = (freqs, chk) => gaussLog({ route: TS, chk, freq: { route: "#P Geom=AllCheck Guess=TCheck B3LYP/6-31G(d) Freq", freqs } });
const irc = (name, text, ...args) => {
  writeFileSync(join(tmp, name), text);
  const r = run("python3", ["-B", S, join(tmp, name), ...args]);
  return { code: r.code, out: r.out + r.err, route: (r.out.match(/^ROUTE (.*)$/m) || [])[1] };
};

try {
  check("gaussian-irc-1", "262d: from a checked transition state and its checkpoint the IRC reads the force constants (IRC=RCFC, Geom=AllCheck, Guess=Read, %OldChk); without the checkpoint IRC=CalcFC from the log's geometry; never a bare IRC", () => {
    writeFileSync(join(tmp, "t.chk"), "");
    const a = irc("t.log", ts([-900, 1600, 3800], "t.chk"), "--maxpoints", "30");
    assert(a.code === 0 && a.route === "# B3LYP/6-31G(d) IRC=(RCFC,MaxPoints=30) Geom=AllCheck Guess=Read" && /^%OldChk=t\.chk$/m.test(a.out), `exit ${a.code}\n${a.out}`);
    const b = irc("u.log", ts([-900, 1600, 3800], "u.chk"), "--direction", "reverse", "--nprocshared", "4", "--mem-gb", "8", "--write");
    assert(b.code === 0 && b.route === "# B3LYP/6-31G(d) IRC=(CalcFC,Reverse)" && existsSync(join(tmp, "u_irc.com")), `exit ${b.code}\n${b.out}`);
  });
  check("gaussian-irc-3", "6bf4: with --output in another folder %OldChk names the TS checkpoint from that folder", () => {
    writeFileSync(join(tmp, "v.chk"), "");
    mkdirSync(join(tmp, "sub"), { recursive: true });
    const a = irc("v.log", ts([-900, 1600, 3800], "v.chk"), "--output", join(tmp, "sub", "v_irc.com"));
    assert(a.code === 0 && /^%OldChk=\.\.\/v\.chk$/m.test(a.out), `exit ${a.code}\n${a.out}`);
  });
  check("gaussian-irc-2", "262d: a log that is no checked transition state (no imaginary frequency; no frequency step) writes nothing: STATE=NOT_A_TS, exit 3", () => {
    const a = irc("m.log", ts([1600, 3700, 3800], "m.chk"), "--write");
    const b = irc("n.log", gaussLog({ route: "#P B3LYP/6-31G(d) Opt=(TS,CalcFC)" }), "--write");
    assert(a.code === 3 && /STATE=NOT_A_TS/.test(a.out) && /CAUSE=ts_no_imaginary/.test(a.out), `0 imaginary: exit ${a.code}\n${a.out}`);
    assert(b.code === 3 && /CAUSE=no_frequencies/.test(b.out) && !existsSync(join(tmp, "n_irc.com")), `no freq: exit ${b.code}\n${b.out}`);
  });
} finally {
  report();
}
