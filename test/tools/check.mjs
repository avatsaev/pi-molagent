// tools: the list of programs (tools/<id>.md) and its reader lib/tools.mjs.   node test/tools/check.mjs
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { listTools, checkTools, checkCommand, readVersion, KEYS, SECTIONS } from "../../lib/tools.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const PKG = join(HERE, "..", "..");
const READER = join(PKG, "lib", "tools.mjs");

// check, assert and report as in test/skills/lib.mjs
const results = [];
function check(id, what, fn) {
  try {
    const detail = fn();
    results.push({ id, what, ok: true, detail: detail ?? "" });
  } catch (err) {
    results.push({ id, what, ok: false, detail: err.message });
  }
}
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
function report() {
  for (const r of results) {
    console.log(`  ${r.ok ? "PASS" : "FAIL"}  ${r.id}  ${r.what}${r.detail ? "  -- " + r.detail : ""}`);
  }
  const failed = results.filter(r => !r.ok).length;
  console.log(`  ${results.length - failed} passed, ${failed} failed`);
  process.exitCode = failed ? 1 : 0;
}
const reader = (args) => {
  const r = spawnSync(process.execPath, [READER, ...args], { encoding: "utf8", timeout: 60000 });
  return { code: r.status, out: r.stdout ?? "", err: r.stderr ?? "" };
};

// Names of programs and config keys today's package has no tools file for, each with the reason.
const NOT_A_TOOL = {
  "binaries.vasp": "no skill runs VASP (polymer-csp, which did, left the package)",
  "binaries.vasp_module": "no skill runs VASP (polymer-csp, which did, left the package)",
  "binaries.xtune": "xtune's source and licence could not be confirmed; a question for the user",
  "ligpargen.charge_model": "a setting of forcefield-opls, not a program",
  "ligpargen.default_formats": "a setting of forcefield-opls, not a program",
};

const tools = listTools(PKG);
const files = readdirSync(join(PKG, "tools")).filter(f => f.endsWith(".md")).sort();
const tmp = mkdtempSync(join(tmpdir(), "molagent-tools-"));

// The programs and config keys today's extension and skills name.
function named() {
  const out = { programs: new Set(), keys: new Set(), sources: [] };
  const env = join(PKG, "extension", "env-check.ts");
  if (existsSync(env)) {
    const t = readFileSync(env, "utf8");
    const req = /const SKILL_REQUIREMENTS[^{]*\{([\s\S]*?)\n\};/.exec(t);
    if (req) {
      out.sources.push("SKILL_REQUIREMENTS");
      for (const m of req[1].matchAll(/^\s*"[^"]+":\s*\[([^\]]*)\]/gm)) {
        for (const n of m[1].matchAll(/"([^"]+)"/g)) out.programs.add(n[1]);
      }
    }
    const bn = /const binaryNames = \[([^\]]*)\]/.exec(t);
    if (bn) {
      out.sources.push("env-check binaryNames");
      for (const n of bn[1].matchAll(/"([^"]+)"/g)) out.programs.add(n[1]);
    }
  }
  for (const top of ["skills", "packs"]) {
    const walk = (d) => {
      if (!existsSync(d)) return;
      for (const e of readdirSync(d, { withFileTypes: true })) {
        if (!e.isDirectory() || e.name.startsWith(".")) continue;
        const md = join(d, e.name, "SKILL.md");
        if (existsSync(md)) {
          const fm = readFileSync(md, "utf8").split("\n---")[0];
          const r = /^\s+requires:\s*(.*)$/m.exec(fm);
          if (r) {
            if (!out.sources.includes("SKILL.md requires")) out.sources.push("SKILL.md requires");
            for (const w of r[1].trim().split(/\s+/).filter(Boolean)) out.programs.add(w);
          }
        } else walk(join(d, e.name));
      }
    };
    walk(join(PKG, top));
  }
  const cfg = join(PKG, "extension", "config.ts");
  if (existsSync(cfg)) {
    const t = readFileSync(cfg, "utf8");
    for (const [schema, prefix] of [["BinariesSchema", "binaries"], ["LigpargenSchema", "ligpargen"]]) {
      const m = new RegExp(`const ${schema} = Type\\.Object\\(\\s*\\{([\\s\\S]*?)\\n  \\}`).exec(t);
      if (!m) continue;
      out.sources.push(`config.ts ${schema}`);
      for (const k of m[1].matchAll(/^\s+([a-z_]+):\s+Type\./gm)) out.keys.add(`${prefix}.${k[1]}`);
    }
  }
  return out;
}

try {
  check("tools-1", "checkTools finds no problem in the package's tools/", () => {
    const p = checkTools(PKG);
    assert(p.length === 0, p.join("; "));
    return `${files.length} files`;
  });

  check("tools-2", "listTools returns every tools/<id>.md, with every field", () => {
    assert(files.length > 0, "tools/ has no file");
    assert(tools.length === files.length, `${tools.length} listed, ${files.length} files`);
    assert(tools.map(t => `${t.id}.md`).join(" ") === files.join(" "), "the ids are not the file names");
    for (const t of tools) {
      for (const k of KEYS) assert(k in t, `${t.id}: no field ${k}`);
      for (const k of ["config", "commands", "modules"]) assert(Array.isArray(t[k]), `${t.id}: ${k} is not a list`);
      for (const s of SECTIONS) assert(t.sections[s.toLowerCase()], `${t.id}: section ${s} empty`);
      assert(t.file === join(PKG, "tools", `${t.id}.md`), `${t.id}: file ${t.file}`);
    }
    return `${tools.length} tools`;
  });

  check("tools-3", "the ids are unique", () => {
    const ids = tools.map(t => t.id);
    const dup = ids.filter((x, i) => ids.indexOf(x) !== i);
    assert(dup.length === 0, `twice: ${dup.join(", ")}`);
  });

  check("tools-4", "every program and program key the extension and the skills name has a tools file or a reason", () => {
    const n = named();
    assert(n.sources.length >= 2, `found only: ${n.sources.join(", ")}`);
    const missing = [];
    for (const p of n.programs) {
      if (!tools.some(t => t.id === p || t.commands.includes(p))) missing.push(p);
    }
    for (const k of n.keys) {
      if (tools.some(t => t.config.includes(k))) {
        assert(!(k in NOT_A_TOOL), `${k} has a tools file and is still listed as not a tool`);
      } else if (!(k in NOT_A_TOOL)) missing.push(k);
    }
    assert(missing.length === 0, `no tools file and no reason: ${missing.join(", ")}`);
    return `${n.programs.size} program names, ${n.keys.size} keys (${n.sources.join(", ")}); ${Object.keys(NOT_A_TOOL).length} keys with a reason`;
  });

  check("tools-5", "a broken file gives one line per problem, and the command line exits 1", () => {
    const pkg = join(tmp, "broken");
    mkdirSync(join(pkg, "tools"), { recursive: true });
    const good = readFileSync(join(PKG, "tools", "lammps.md"), "utf8");
    // keys out of order, an unknown key, a missing key, id not the file name, a pattern that does not compile,
    // a program check without {exe}, a missing and an extra section, a wrong licence
    writeFileSync(join(pkg, "tools", "bad-one.md"), [
      "---", "id: other", "kind: program", "name: Bad", "licence: cheap", "config: binaries.x", "commands: bad",
      "modules: none", "conda: none", "check: bad --version", "version: ([0-9", "colour: blue", "---", "",
      "## Find", "", "PATH.", "", "## Check", "", "x", "", "## Notes", "", "y", "", "## Config", "", "`binaries.x`", ""].join("\n"));
    // the sections in a wrong order, a nested line, text before the first section
    const sec = (t) => { const a = good.indexOf(`## ${t}\n`); const b = good.indexOf("\n## ", a + 3); return good.slice(a, b < 0 ? undefined : b + 1); };
    const head = good.slice(0, good.indexOf("## Find"))
      .replace("commands: lmp_mpi lmp\n", "commands: lmp_mpi lmp\n  nested: yes\n").replace("id: lammps", "id: bad-two")
      .replace("---\n\n", "---\nSome words.\n\n");
    writeFileSync(join(pkg, "tools", "bad-two.md"), head + sec("Find") + sec("Check") + sec("Config") + "\n" + sec("Install"));
    const p = checkTools(pkg);
    const want = [
      "tools/bad-one.md: line 12: unknown key colour",
      "tools/bad-one.md: keys out of order: id kind name licence config commands modules conda check version; the order is id name kind licence config commands modules conda check version",
      "tools/bad-one.md: id other is not the file name bad-one",
      "tools/bad-one.md: licence cheap is not one of free, free-registration, commercial",
      "tools/bad-one.md: the check of a program has no {exe}",
      "tools/bad-one.md: extra section ## Notes",
      "tools/bad-one.md: missing section ## Install",
      "tools/bad-two.md: line 8: not a flat \"key: value\" line: nested: yes",
      "tools/bad-two.md: text before the first section",
      "tools/bad-two.md: sections out of order: Find, Check, Config, Install; the order is Find, Check, Install, Config",
    ];
    for (const w of want) assert(p.includes(w), `not reported: ${w}\n got: ${p.join("\n      ")}`);
    assert(p.some(l => l.startsWith("tools/bad-one.md: the version pattern does not compile")), `no compile problem: ${p.join("; ")}`);
    const extra = p.filter(l => !want.includes(l) && !l.startsWith("tools/bad-one.md: the version pattern does not compile"));
    assert(extra.length === 0, `unexpected: ${extra.join("; ")}`);
    const cli = reader(["check", "--pkg", pkg]);
    assert(cli.code === 1, `exit ${cli.code}`);
    assert(cli.out.includes(want[0]) && cli.out.includes(`2 files, ${p.length} problems`), cli.out.slice(-400));
    // a missing key and a version pattern without a group
    writeFileSync(join(pkg, "tools", "bad-one.md"), good.replace("id: lammps", "id: bad-one").replace(/^conda: .*\n/m, "")
      .replace(/^version: .*$/m, "version: Simulator"));
    rmSync(join(pkg, "tools", "bad-two.md"));
    const q = checkTools(pkg);
    assert(q.join("\n") === "tools/bad-one.md: missing key conda\ntools/bad-one.md: the version pattern has no group", q.join("; "));
    return `${p.length} + ${q.length} problems, as expected`;
  });

  check("tools-6", "the command line lists the same tools as JSON and checks the package with exit 0", () => {
    const l = reader(["list"]);
    assert(l.code === 0, `list exit ${l.code}: ${l.err}`);
    const json = JSON.parse(l.out);
    assert(json.length === tools.length && json.every((t, i) => t.id === tools[i].id), "list differs from listTools");
    const c = reader(["check"]);
    assert(c.code === 0 && c.out.trim() === `${tools.length} files, 0 problems`, `check exit ${c.code}: ${c.out}`);
    const u = reader(["checks"]);
    assert(u.code === 2, `an unknown command exits ${u.code}`);
  });

  check("tools-7", "each version pattern reads the version from a line its program prints", () => {
    // lines these programs printed on a compute node of puma (test/tools: job of arch-p5a), and the version read
    const seen = {
      lammps: ["Large-scale Atomic/Molecular Massively Parallel Simulator - 7 Feb 2024 - Update 1", "7 Feb 2024"],
      vmd: ["Info) VMD for LINUXAMD64, version 1.9.4a55 (October 19, 2021)", "1.9.4a55"],
      openbabel: ["Open Babel 3.1.0 -- Jun 13 2022 -- 01:38:45", "3.1.0"],
      apptainer: ["apptainer version 1.5.4-1.el9", "1.5.4-1.el9"],
      gaussian: ["Gaussian 16", "16"],
      boss: ["BOSS 5.1", "5.1"],
      ligpargen: ["usage: LigParGen2.1 [-h] [-p PATH] [-r RESNAME] [-n MOLNAME] [-s SMILE]", "2.1"],
      python: ["Python 3.12.2", "3.12.2"],
      git: ["git version 2.52.0", "2.52.0"],
      conda: ["conda 25.7.0", "25.7.0"],
      rdkit: ["2025.09.6", "2025.09.6"],
      numpy: ["2.2.3", "2.2.3"],
      pandas: ["2.2.3", "2.2.3"],
      matplotlib: ["3.10.0", "3.10.0"],
    };
    const bad = [];
    for (const t of tools) {
      if (!seen[t.id]) { bad.push(`${t.id}: no sample line`); continue; }
      const got = readVersion(t, `first line\n${seen[t.id][0]}\nlast line`);
      if (got !== seen[t.id][1]) bad.push(`${t.id}: read ${got}, want ${seen[t.id][1]}`);
    }
    assert(bad.length === 0, bad.join("; "));
  });

  check("tools-8", "checkCommand puts the found path, quoted, where {exe} stands", () => {
    const t = tools.find(x => x.id === "lammps");
    assert(checkCommand(t, "/opt/my lammps/lmp") === "'/opt/my lammps/lmp' -h | grep -m1 Simulator", checkCommand(t, "/opt/my lammps/lmp"));
    assert(checkCommand(t, "/x/it's/lmp") === "'/x/it'\\''s/lmp' -h | grep -m1 Simulator", checkCommand(t, "/x/it's/lmp"));
    const py = tools.find(x => x.kind === "python-package");
    assert(checkCommand(py, "/x") === py.check, "a python-package check changed");
  });
  check("tools-9", "importing lib/tools.mjs from a process whose argv[1] is no real file does not throw", () => {
    const missing = join(tmp, "no-such-dir", "no-such-file.js");
    const code = `process.argv[1] = ${JSON.stringify(missing)};\n` +
      `const m = await import(${JSON.stringify("file://" + READER)});\n` +
      `if (typeof m.listTools !== "function") process.exit(3);\n` +
      `console.log(m.listTools(${JSON.stringify(PKG)}).length);`;
    const r = spawnSync(process.execPath, ["--input-type=module", "-e", code, missing], { encoding: "utf8", timeout: 60000 });
    assert(r.status === 0, `exit ${r.status}: ${(r.stderr ?? "").slice(-400)}`);
    assert(r.stdout.trim() === String(tools.length), `printed ${r.stdout.trim()}, want ${tools.length}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
