// gaussian-input-builder: one check per fixed problem of its script (the problem id is in each description).
// Fixture: test/skills/fixtures/dihedral-fit-pipeline/dme.mol2 (DME).
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture, skillDir } from "../lib.mjs";

const S = join(skillDir("gaussian-input-builder"), "scripts", "prepare_input.py");
const DME = join(fixture("dihedral-fit-pipeline"), "dme.mol2");
const tmp = tempDir("gaussian-input-builder");
let k = 0;
const build = (args) => {
  const out = join(tmp, `c${++k}`);
  const r = run("python3", ["-B", S, "--input", DME, "--method", "B3LYP", "--basis", "6-31G(d)", "--out-dir", out, ...args]);
  return { ...r, out, all: r.out + r.err, coms: existsSync(out) ? readdirSync(out).filter((f) => f.endsWith(".com")) : [] };
};
const RES = ["--nprocshared", "8", "--mem-gb", "16"];

try {
  check("gaussian-input-builder-1", "c70f: an unknown --job word stops with the list of jobs, --job scan is sent to gaussian-scan; neither writes a file", () => {
    const u = build(["--job", "optimise please", ...RES, "--write"]);
    assert(u.code === 1 && /Unknown --job 'optimise please'/.test(u.all) && u.coms.length === 0, `unknown: exit ${u.code}, files ${u.coms}`);
    const s = build(["--job", "scan", ...RES, "--write"]);
    assert(s.code === 2 && /Use gaussian-scan/.test(s.all) && s.coms.length === 0, `scan: exit ${s.code}, files ${s.coms}`);
  });
  check("gaussian-input-builder-2", "384d: --solvent without a solvent name stops and asks for it; a named solvent writes its SCRF keyword", () => {
    const g = build(["--job", "sp", "--solvent", "solvent", ...RES, "--write"]);
    assert(g.code === 2 && /names no solvent/.test(g.all) && g.coms.length === 0, `generic: exit ${g.code}, files ${g.coms}`);
    const w = build(["--job", "sp", "--solvent", "water", "--scrf-model", "IEFPCM", ...RES, "--write"]);
    assert(w.code === 0 && w.coms.length === 1, `water: exit ${w.code}`);
    assert(/SCRF=\(IEFPCM,Solvent=water\)/.test(readFileSync(join(w.out, w.coms[0]), "utf8")), "no SCRF=(IEFPCM,Solvent=water)");
  });
  check("gaussian-input-builder-3", "98de: --write without --nprocshared and --mem-gb stops; with them the input carries exactly the user's values and ends in an empty line", () => {
    const n = build(["--job", "opt", "--write"]);
    assert(n.code === 2 && /--write needs --nprocshared and --mem-gb/.test(n.all) && n.coms.length === 0, `no resources: exit ${n.code}, files ${n.coms}`);
    const y = build(["--job", "opt", ...RES, "--write"]);
    const text = readFileSync(join(y.out, y.coms[0]), "utf8");
    assert(/^%mem=16GB$/m.test(text) && /^%nprocshared=8$/m.test(text), text.split("\n").slice(0, 3).join(" | "));
    assert(text.endsWith("\n\n") && !text.endsWith("\n\n\n"), "the input does not end in exactly one empty line");
  });
  check("gaussian-input-builder-4", "a766: P, N or T after '#' is the print flag only as a word of its own: '# PBE1PBE/...', '#PBE1PBE/...', '# pop=...' keep their first word (was 'BE1PBE', 'op=')", () => {
    const code = ["import sys", `sys.path.insert(0, ${JSON.stringify(join(skillDir("gaussian-input-builder"), "scripts"))})`,
      "from gaussian_input import normalize_route_prefix as n",
      "print('|'.join(n(r) for r in ['# PBE1PBE/6-31G(d) Opt', '# TPSSh/def2SVP', '# N12SX/6-31G', '#p M062X/6-31G**', '#T B3LYP/STO-3G', '# B3LYP/6-31G', '#PBE1PBE/6-31G(d)', '# pop=Hirshfeld M062X/6-31g**', '#TD=(NStates=10) B3LYP/6-31G', '#']))"].join("\n");
    const r = run("python3", ["-c", code]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim()}`);
    assert(r.out.trim() === "#P PBE1PBE/6-31G(d) Opt|#P TPSSh/def2SVP|#P N12SX/6-31G|#P M062X/6-31G**|#P B3LYP/STO-3G|#P B3LYP/6-31G|#P PBE1PBE/6-31G(d)|#P pop=Hirshfeld M062X/6-31g**|#P TD=(NStates=10) B3LYP/6-31G|#P", r.out.trim());
  });
  check("gaussian-input-builder-5", "8475: read_gaussian_input skips '!' comment lines before the route; the Link 0 lines around them are read", () => {
    const com = join(tmp, "comment.com");
    writeFileSync(com, "! a comment line first\n%chk=w.chk\n! between Link 0 lines\n%mem=8GB\n#p opt b3lyp/6-31g(d)\n\nwater\n\n0 1\nO 0.0 0.0 0.1173\nH 0.0 0.7572 -0.4692\nH 0.0 -0.7572 -0.4692\n\n");
    const code = ["import sys", `sys.path.insert(0, ${JSON.stringify(join(skillDir("gaussian-input-builder"), "scripts"))})`,
      "from gaussian_input import read_gaussian_input as r", "g = r(sys.argv[1])",
      "print(g.link0, '|', g.route, '|', g.title_lines, '|', g.charge_mult, '|', len(g.coordinates))"].join("\n");
    const r = run("python3", ["-B", "-c", code, com]);
    assert(r.code === 0 && r.out.trim() === "{'chk': 'w.chk', 'mem': '8GB'} | #p opt b3lyp/6-31g(d) | ['water'] | (0, 1) | 3", `exit ${r.code} ${r.out}${r.err}`);
  });
  check("gaussian-input-builder-6", "4a7f: an IOp word before the method/basis word stays as it is: replace_method_basis and replace_basis_with_chkbasis change the method/basis word", () => {
    const code = ["import sys", `sys.path.insert(0, ${JSON.stringify(join(skillDir("gaussian-input-builder"), "scripts"))})`,
      "from gaussian_input import replace_method_basis as r, replace_basis_with_chkbasis as c, split_route_tokens as s, strip_route_hash as h",
      "t = s(h('#p iop(3/107=0289700000,3/108=0289700000) opt wb97xd/6-31g(d)'))",
      "print(' '.join(r(t, 'M062X', None)), '|', ' '.join(c(t)))"].join("\n");
    const r = run("python3", ["-B", "-c", code]);
    assert(r.code === 0 && r.out.trim() === "iop(3/107=0289700000,3/108=0289700000) opt M062X/6-31g(d) | iop(3/107=0289700000,3/108=0289700000) opt wb97xd/ChkBasis",
      `exit ${r.code} ${r.out}${r.err}`);
  });
  check("gaussian-input-builder-7", "3c74: a 'q,m' charge line is read; a line of several pairs (counterpoise, Guess=Fragment, a fragment's spin down as a negative multiplicity) gives the system's pair and the fragments' with fragments=True and stays a coordinate line without; only the first job of an input with --Link1-- is read", () => {
    const atoms = "O 0.0 0.0 0.1173\nH 0.0 0.7572 -0.4692\nH 0.0 -0.7572 -0.4692\n";
    const comma = join(tmp, "comma.com"), cp = join(tmp, "cp.com"), gf = join(tmp, "gf.com"), two = join(tmp, "two.com");
    writeFileSync(comma, "#p sp b3lyp/6-31g(d)\n\nwater\n\n0,1\n" + atoms + "\n");
    writeFileSync(cp, "#p sp b3lyp/6-31g(d) counterpoise=2\n\ndimer\n\n0 1 1 2 -1 2\nO(Fragment=1) 0.0 0.0 0.0\nH(Fragment=2) 0.0 0.0 1.0\n\n");
    writeFileSync(gf, "#p ub3lyp/6-31g(d) guess=fragment=2\n\nafm\n\n0,1,0,7,0,-7\nFe(Fragment=1) 0.0 0.0 0.0\nFe(Fragment=2) 0.0 0.0 2.5\n\n");
    writeFileSync(two, "%chk=w.chk\n#p opt b3lyp/6-31g(d)\n\nwater\n\n0 1\n" + atoms + "\n--Link1--\n%chk=w.chk\n#p freq b3lyp/6-31g(d) geom=allcheck\n\n");
    const code = ["import sys", `sys.path.insert(0, ${JSON.stringify(join(skillDir("gaussian-input-builder"), "scripts"))})`,
      "from gaussian_input import read_gaussian_input as r",
      "for p, f in zip(sys.argv[1::2], sys.argv[2::2]):", "    g = r(p, fragments=f == '1')",
      "    print(g.charge_mult, g.fragment_pairs, len(g.coordinates), g.post_blocks, g.link1_line)"].join("\n");
    const res = run("python3", ["-B", "-c", code, comma, "0", cp, "1", cp, "0", gf, "1", two, "0"]);
    assert(res.code === 0, `exit ${res.code} ${res.err}`);
    const out = res.out.trim().split("\n");
    assert(out[0] === "(0, 1) [] 3 [] None", `'0,1': ${out[0]}`);
    assert(out[1] === "(0, 1) [(1, 2), (-1, 2)] 2 [] None", `counterpoise, fragments=True: ${out[1]}`);
    assert(out[2] === "None [] 3 [] None", `counterpoise, default: ${out[2]}`);
    assert(out[3] === "(0, 1) [(0, 7), (0, -7)] 2 [] None", `Guess=Fragment with a spin-down fragment: ${out[3]}`);
    assert(out[4] === "(0, 1) [] 3 [] 10", `--Link1--: ${out[4]}`);
  });
  check("gaussian-input-builder-8", "bc97: a basis/ECP header of several symbols, in any case or with a minus sign ('Pt I Pb 0', 'PT 0', '-C 0') is a basis block; a ModRedundant or connectivity block is not", () => {
    const code = ["import sys", `sys.path.insert(0, ${JSON.stringify(join(skillDir("gaussian-input-builder"), "scripts"))})`,
      "from gaussian_input import contains_basis_block as c",
      "print(c(['Pt I Pb 0\\nlanl2']), c(['PT 0\\nlanl2']), c(['-C 0\\nlanl2']), c(['C 0\\n6-31G(d)\\n****']), c(['B 1 2 S 30 0.2']), c(['1 2 1.0\\n2']))"].join("\n");
    const r = run("python3", ["-B", "-c", code]);
    assert(r.code === 0 && r.out.trim() === "True True True True False False", `exit ${r.code} ${r.out}${r.err}`);
  });
  // gaussian_input on a few routes; t() prints a result list as its words and an exception as its type
  const GI = ["import sys", `sys.path.insert(0, ${JSON.stringify(join(skillDir("gaussian-input-builder"), "scripts"))})`,
    "import gaussian_input as g", "def t(f, *a, **k):", "    try:", "        v = f(*a, **k)", "        return ' '.join(v) if isinstance(v, list) else str(v)",
    "    except Exception as e:", "        return type(e).__name__"];
  const py = (lines, args = []) => run("python3", ["-B", "-c", [...GI, ...lines].join("\n"), ...args]);
  check("gaussian-input-builder-9", "be16: separate method and basis words ('# opt 6-31g(d,p) m062x') are replaced in place; a method alone where the route has no basis word is <method>/ChkBasis only with chkbasis, else a ValueError; a '/' between other words (td=(...)/6-31+g*) is no method/basis word", () => {
    const r = py(["S, R = g.split_route_tokens, g.replace_method_basis",
      "print('|'.join([t(R, S('# opt 6-31g(d,p) m062x scf=xqc'), 'B3LYP', '6-31G(d)'), t(R, S('# 6-31g(d,p) m062x sp'), 'B3LYP', None),",
      "  t(R, S('# opt 6-31g(d,p) m062x'), None, 'def2SVP'), t(R, S('#P SP Geom=Check'), 'B3LYP', None), t(R, S('#P SP Geom=Check'), 'B3LYP', None, chkbasis=True),",
      "  t(R, S('#P b3lyp td=(nstates=6)/6-31+g*'), 'M062X', 'def2SVP'), t(R, S('#P M062X/6-31g** opt'), 'B3LYP', None)]))"]);
    assert(r.code === 0, `exit ${r.code} ${r.err}`);
    assert(r.out.trim() === "opt 6-31G(d) B3LYP scf=xqc|6-31g(d,p) B3LYP sp|opt def2SVP m062x|ValueError|B3LYP/ChkBasis SP Geom=Check|M062X td=(nstates=6)/def2SVP|B3LYP/6-31g** opt", r.out.trim());
  });
  check("gaussian-input-builder-10", "0bff: an inline '!' comment in a route line is no part of the route (the words after it are Gaussian's comment); a route line that is only a comment adds nothing", () => {
    const com = join(tmp, "bang.com");
    writeFileSync(com, "%chk=w.chk\n#p b3lyp/6-31g(d) ! optimise first\n! a comment line\nopt\n\nwater\n\n0 1\nO 0.0 0.0 0.1173\nH 0.0 0.7572 -0.4692\nH 0.0 -0.7572 -0.4692\n\n");
    const r = py(["print(g.read_gaussian_input(sys.argv[1]).route)"], [com]);
    assert(r.code === 0 && r.out.trim() === "#p b3lyp/6-31g(d) opt", `exit ${r.code} ${r.out}${r.err}`);
  });
  check("gaussian-input-builder-11", "cb84: has_scrf_read sees SCRF(PCM,Read), SCRF=Read and SCRF=(SMD,OniomPCM=(A,Potential),Read), not SCRF=(PCM,Solvent=Water)", () => {
    const r = py(["print(*[g.has_scrf_read(x) for x in ['#p b3lyp/6-31g(d) SCRF(PCM,Read)', '#p scrf=read', '#p scrf=(smd,oniompcm=(a,potential),read)', '#p SCRF=(PCM,Solvent=Water)']])"]);
    assert(r.code === 0 && r.out.trim() === "True True True False", `exit ${r.code} ${r.out}${r.err}`);
  });
  check("gaussian-input-builder-12", "f452: a Gen or ChkBasis word of its own is seen (has_gen_basis, has_chkbasis), not 'Generic' in SCRF; replace_basis_with_chkbasis replaces a separate Gen word", () => {
    const r = py(["print(g.has_gen_basis('#P B3LYP Gen Freq'), g.has_gen_basis('#P B3LYP/GenECP'), g.has_chkbasis('#P B3LYP ChkBasis Freq'), g.has_gen_basis('#p scrf=(solvent=generic)'),",
      "      t(g.replace_basis_with_chkbasis, g.split_route_tokens('#P B3LYP Gen Freq')))"]);
    assert(r.code === 0 && r.out.trim() === "True True True False B3LYP ChkBasis Freq", `exit ${r.code} ${r.out}${r.err}`);
  });
  check("gaussian-input-builder-13", "71f0: Geom=(AllCheck), Geom(AllCheck), Geom=(Check,NewDefinition), Guess=(Mix,Read) and Guess(Read) are read by their options", () => {
    const r = py(["print(g.has_geom_allcheck('#p Geom=(AllCheck) SP'), g.has_geom_allcheck('#p Geom(AllCheck)'), g.has_geom_check('#p Geom=(Check,NewDefinition)'),",
      "      g.has_geom_check('#p Geom=(AllCheck)'), g.has_guess_read('#p Guess=(Mix,Read)'), g.has_guess_read('#p Guess(Read)'), g.has_guess_read('#p Guess=TCheck'))"]);
    assert(r.code === 0 && r.out.trim() === "True True True False True True False", `exit ${r.code} ${r.out}${r.err}`);
  });
  check("gaussian-input-builder-14", "8147: com_text writes a Link 0 command without a value as %key (%NoSave), not %key=", () => {
    const r = py(["print(g.com_text([('chk', 'a.chk'), ('NoSave', ''), ('mem', '8GB')], '#P SP', 't', 0, 1, [('H', 0.0, 0.0, 0.0)]).split(chr(10))[:3])"]);
    assert(r.code === 0 && r.out.trim() === "['%chk=a.chk', '%NoSave', '%mem=8GB']", `exit ${r.code} ${r.out}${r.err}`);
  });
  check("gaussian-input-builder-15", "d816: --job ts writes Opt=(TS,CalcFC) Freq with Gaussian's curvature test on; NoEigenTest only with --ts-noeigentest", () => {
    const route = (r) => (readFileSync(join(r.out, r.coms[0]), "utf8").split("\n").find((l) => l.startsWith("#")) || "");
    const a = build(["--job", "ts", ...RES, "--write"]);
    const b = build(["--job", "ts", "--ts-noeigentest", ...RES, "--write"]);
    assert(a.code === 0 && /Opt=\(TS,CalcFC\) Freq/.test(route(a)) && !/NoEigenTest/i.test(route(a)), `ts: exit ${a.code} ${route(a)}`);
    assert(b.code === 0 && /Opt=\(TS,CalcFC,NoEigenTest\) Freq/.test(route(b)), `noeigentest: exit ${b.code} ${route(b)}`);
  });
  check("gaussian-input-builder-16", "262d: --job irc writes no bare IRC input: it stops (exit 2) and names gaussian-irc", () => {
    const r = build(["--job", "irc", ...RES, "--write"]);
    assert(r.code === 2 && /Use gaussian-irc/.test(r.all) && r.coms.length === 0, `exit ${r.code} files ${r.coms}\n${r.all}`);
  });
  check("gaussian-input-builder-17", "3efd: without --method and --basis no method is chosen silently: STATE=NEEDS_INPUT with NEED lines, exit 10, no file; 'default' takes B3LYP with GD3BJ and the basis by atom count", () => {
    const out = join(tmp, "nd");
    const r = run("python3", ["-B", S, "--input", DME, "--out-dir", out, ...RES, "--write"]);
    assert(r.code === 10 && /STATE=NEEDS_INPUT/.test(r.out) && /NEED: method:/.test(r.out) && /NEED: basis:/.test(r.out) && !existsSync(out), `exit ${r.code}\n${r.out}${r.err}`);
    const d = run("python3", ["-B", S, "--input", DME, "--method", "default", "--basis", "default", "--out-dir", out, ...RES]);
    assert(d.code === 0 && /# B3LYP\/6-31G\(d,p\) Opt EmpiricalDispersion=GD3BJ/.test(d.out), `default: exit ${d.code}\n${d.out}`);
  });
} finally {
  report();
}
