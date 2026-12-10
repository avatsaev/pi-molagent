// plot-standards: one check per fixed problem of its code (the problem id is in each description).
// The plot-script template and the rebuild_all.py pattern are the files scripts/plot_template.py and
// scripts/rebuild_all_template.py, filled in the way references/*.md says; the info.txt layout and step 1's commands
// are code blocks of SKILL.md and references/*.md. They run in python3 with numpy, pandas and matplotlib; where
// python3 lacks them, each check passes with the reason as its detail and one SKIPPED line says so.
import { spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const SK = skillDir("plot-standards");
const HAVE = run("python3", ["-c", "import numpy, pandas, matplotlib"]).code === 0;
const NO_PY = "python3 has no numpy, pandas or matplotlib";
const SKIPPED = `skipped: ${NO_PY}`;
const tmp = tempDir("plot-standards");
const ENV = { MPLBACKEND: "Agg", PYTHONDONTWRITEBYTECODE: "1" };

/** The body of the fenced code block that starts with `start`, from SKILL.md or references/*.md. */
function block(start) {
  const refs = join(SK, "references");
  const files = [join(SK, "SKILL.md"), ...(existsSync(refs) ? readdirSync(refs).filter(f => f.endsWith(".md")).sort().map(f => join(refs, f)) : [])];
  for (const f of files) {
    const lines = readFileSync(f, "utf8").split("\n");
    for (let i = 0; i < lines.length; i++) {
      const m = lines[i].match(/^(\s*)```\w*\s*$/);
      if (!m) continue;
      const body = [];
      let j = i + 1;
      for (; j < lines.length && !/^\s*```\s*$/.test(lines[j]); j++) body.push(lines[j].startsWith(m[1]) ? lines[j].slice(m[1].length) : lines[j].trimStart());
      const text = body.join("\n") + "\n";
      if (text.startsWith(start)) return text;
      i = j;
    }
  }
  throw new Error(`no code block starts with ${JSON.stringify(start)}`);
}
const once = (t, a, b) => {
  const n = t.split(a).length - 1;
  assert(n === 1, `${JSON.stringify(a.slice(0, 60))} found ${n} times`);
  return t.replace(a, () => b);
};
const knob = (t, name, value) => {
  const re = new RegExp(`^(${name}\\s*=\\s*)(\\S+)`, "m");
  assert(re.test(t), `knob ${name} not in the template`);
  return t.replace(re, (_, a) => a + value);
};
const DATA = "label,a,b\nL-A01,2.0,2.8\nL-A01/B2,3.6,3.8\nL-xyz-A03,4.9,4.4\nL-XYZ,5.9,5.0\nLA-A05,7.0,6.0\n";

/** The template filled as a two-series bar chart named `name`, with knob values, and a line that prints the boxes. */
function barScript(name, knobs = {}) {
  let t = readFileSync(join(SK, "scripts", "plot_template.py"), "utf8");
  t = once(t, "# ... plot-specific code here (bars / lines / scatter / heatmap / etc.) ...",
    'x = np.arange(len(d))\nax.bar(x - 0.2, d["a"], 0.4, color=COLOR_1, edgecolor=EDGE_COLOR, label=LEGEND_LABELS[0])\n' +
    'ax.bar(x + 0.2, d["b"], 0.4, color=COLOR_2, edgecolor=EDGE_COLOR, label=LEGEND_LABELS[1])');
  t = once(t, "ax.set_xticks(...)  ; ax.set_xticklabels(..., rotation=X_ROTATION, ha=X_HALIGN,",
    'ax.set_xticks(x)  ; ax.set_xticklabels(d["label"], rotation=X_ROTATION, ha=X_HALIGN,');
  t = t.split("<name>").join(name).replace("<one-line what-this-shows>", "two made-up series");
  for (const [k, v] of Object.entries(knobs)) t = knob(t, k, v);
  return t;
}
const MEASURE = `
import json as _j
fig.canvas.draw()
_r = fig.canvas.get_renderer()
_b = lambda a: list(a.get_window_extent(_r).extents)
_o = lambda p, q: p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3]
_xl, _yl = _b(ax.xaxis.label), _b(ax.yaxis.label)
print("MEASURE " + _j.dumps({"xlabel": _xl, "ylabel": _yl,
      "x_over": any(_o(_xl, _b(t)) for t in ax.get_xticklabels() if t.get_text()),
      "y_over": any(_o(_yl, _b(t)) for t in ax.get_yticklabels() if t.get_text())}))
`;
function measure(name, knobs) {
  const d = join(tmp, name);
  mkdirSync(d, { recursive: true });
  writeFileSync(join(d, "data.csv"), DATA);
  writeFileSync(join(d, `${name}.py`), barScript(name, knobs) + MEASURE);
  const r = run("python3", [join(d, `${name}.py`)], ENV);
  const line = r.out.split("\n").find(l => l.startsWith("MEASURE "));
  assert(r.code === 0 && line, `${name}: exit ${r.code} ${r.err.trim().split("\n").pop()}`);
  return JSON.parse(line.slice(8));
}
/** The DPI a PNG records in its pHYs chunk. */
function pngDpi(path) {
  const b = readFileSync(path);
  for (let i = 8; i + 8 <= b.length; i += 12 + b.readUInt32BE(i)) {
    if (b.toString("ascii", i + 4, i + 8) === "pHYs") return Math.round(b.readUInt32BE(i + 8) * 0.0254);
  }
  return null;
}

try {
  check("plot-standards-1", "45b3: XLABEL_X or YLABEL_Y alone moves the label along its axis and keeps it at its default distance, off the tick labels", () => {
    if (!HAVE) return SKIPPED;
    const base = { XLABEL: '"Polymer"' };
    const m0 = measure("p1_default", base);
    const mx = measure("p1_xlabel_x", { ...base, XLABEL_X: "0.3" });
    const my = measure("p1_ylabel_y", { ...base, YLABEL_Y: "0.3" });
    assert(!mx.x_over && !my.y_over, `a label on the tick labels: XLABEL_X alone ${mx.x_over}, YLABEL_Y alone ${my.y_over}`);
    assert(Math.abs(mx.xlabel[1] - m0.xlabel[1]) < 0.5 && Math.abs(mx.xlabel[3] - m0.xlabel[3]) < 0.5,
      `XLABEL_X alone moved the x label off its default height: y ${mx.xlabel[1]}-${mx.xlabel[3]}, default ${m0.xlabel[1]}-${m0.xlabel[3]}`);
    assert(Math.abs(my.ylabel[0] - m0.ylabel[0]) < 0.5 && Math.abs(my.ylabel[2] - m0.ylabel[2]) < 0.5,
      `YLABEL_Y alone moved the y label off its default distance: x ${my.ylabel[0]}-${my.ylabel[2]}, default ${m0.ylabel[0]}-${m0.ylabel[2]}`);
    assert(mx.xlabel[0] < m0.xlabel[0] && my.ylabel[1] < m0.ylabel[1], "the given coordinate did not move the label");
  });

  check("plot-standards-2", "scripts/plot_template.py and scripts/rebuild_all_template.py, filled in, build a figure folder: data.csv, info.txt in the layout of the text, a 300 DPI PNG, its all_plots copy and README.md; the subfolder runs again after a move", () => {
    if (!HAVE) return SKIPPED;
    const proj = join(tmp, "proj"), fs = join(proj, "figures_standard");
    mkdirSync(join(fs, "_templates"), { recursive: true });
    mkdirSync(join(fs, "all_plots"), { recursive: true });
    const raw = join(proj, "raw.csv");
    // the raw table has one column more than the slice the builder keeps
    writeFileSync(raw, DATA.split("\n").map((l, i) => l && (i ? `${l},x` : `${l},extra`)).join("\n"));
    let r = readFileSync(join(SK, "scripts", "rebuild_all_template.py"), "utf8");
    r = once(r, 'SRC          = "/abs/path/to/raw.csv"', `SRC          = ${JSON.stringify(raw)}`);
    r = once(r, 'PROJECT      = "<fill in: project name>"', 'PROJECT      = "Check project"');
    r = once(r, "DESCRIPTIONS = {}", 'DESCRIPTIONS = {"demo": "Two made-up series per label."}');
    r = once(r, 'def build_<name>():\n    df = pd.read_csv(SRC)\n    # ... project-specific slicing -> slim frame ...\n    _emit("<name>", df)\n\n\nBUILDERS = {"<name>": build_<name>}',
      'def build_demo():\n    df = pd.read_csv(SRC)\n    _emit("demo", df[["label", "a", "b"]])\n\n\nBUILDERS = {"demo": build_demo}');
    writeFileSync(join(fs, "rebuild_all.py"), r);
    writeFileSync(join(fs, "_templates", "demo.py"), barScript("demo"));
    const b = run("python3", [join(fs, "rebuild_all.py")], ENV);
    assert(b.code === 0, `rebuild_all.py: exit ${b.code} ${b.err.trim().split("\n").pop()}`);
    for (const f of ["demo/demo.py", "demo/data.csv", "demo/demo.png", "demo/info.txt", "all_plots/demo.png", "README.md"]) {
      assert(existsSync(join(fs, f)), `figures_standard/${f} missing`);
    }
    assert(readFileSync(join(fs, "demo", "data.csv"), "utf8").trim().split("\n").length === 6, "data.csv is not the 5 rows and the header");
    const keys = (t) => t.trim().split("\n").map(l => l.split(":")[0]);
    const info = readFileSync(join(fs, "demo", "info.txt"), "utf8");
    assert(JSON.stringify(keys(info)) === JSON.stringify(keys(block("Plot: <name>\n"))), `info.txt keys ${keys(info)}`);
    assert(info.includes("Project: Check project\n") && info.includes("Description: Two made-up series per label.\n") &&
      info.includes(`Data source: ${raw}\n`), `info.txt:\n${info}`);
    assert(pngDpi(join(fs, "demo", "demo.png")) === 300, `PNG at ${pngDpi(join(fs, "demo", "demo.png"))} DPI`);
    assert(readFileSync(join(fs, "demo", "demo.png")).equals(readFileSync(join(fs, "all_plots", "demo.png"))), "all_plots/demo.png is not a copy");
    const moved = join(tmp, "elsewhere", "demo");
    mkdirSync(moved, { recursive: true });
    for (const f of ["demo.py", "data.csv"]) copyFileSync(join(fs, "demo", f), join(moved, f));
    const m = run("python3", [join(moved, "demo.py")], ENV);
    assert(m.code === 0 && readFileSync(join(moved, "demo.png")).equals(readFileSync(join(fs, "demo", "demo.png"))),
      `the moved subfolder: exit ${m.code}, PNG ${existsSync(join(moved, "demo.png")) ? "differs" : "missing"}`);
  });
  check("plot-standards-3", "f5f4: step 1 resolves binaries.python given as a command name ('python3') where no 'python' command is on PATH", () => {
    if (!HAVE) return SKIPPED;
    const bin = join(tmp, "f5f4_bin");
    mkdirSync(bin, { recursive: true });
    const py3 = run("python3", ["-c", "import sys; print(sys.executable)"]).out.trim();
    const bash = run("/bin/sh", ["-c", "command -v bash"]).out.trim();
    symlinkSync(py3, join(bin, "python3"));
    symlinkSync(bash, join(bin, "bash"));
    const cfg = join(tmp, "f5f4.json");
    writeFileSync(cfg, JSON.stringify({ binaries: { python: "python3" } }));
    // stdin from /dev/null: a top-level bash whose stdin is a socket (node's pipes) reads ~/.bashrc, which changes PATH
    const r = spawnSync("/bin/bash", ["-c", block('PY="$(')], { encoding: "utf8", timeout: 120000, stdio: ["ignore", "pipe", "pipe"],
      env: { PATH: bin, HOME: process.env.HOME, MOLAGENT_PKG_ROOT: PKG, MOLAGENT_EFFECTIVE_CONFIG: cfg, ...ENV } });
    assert(r.status === 0 && r.stdout.includes(`PY=${join(bin, "python3")}\n`) && r.stdout.includes("deps-ok"),
      `exit ${r.status}: ${r.stdout}${r.stderr}`);
  });
  check("plot-standards-4", "step 10 ends every build with show_figure, path, script and data of the figure folder, and is skipped where the tool is absent", () => {
    const t = readFileSync(join(SK, "SKILL.md"), "utf8");
    const step = t.slice(t.indexOf("\n10. Show:"), t.indexOf("\n## Results"));
    for (const k of ["`show_figure`", "`path`", "`script`", "`data`", "`title`", "`caption`", "`look: false`"]) assert(step.includes(k), `step 10 does not name ${k}`);
    assert(step.includes("<name>.py") && step.includes("data.csv") && step.includes("<name>.png"), "step 10 does not name the figure folder's files");
    assert(/Without the tool `show_figure`: name each PNG's absolute path/.test(step) && /the ones the request named/.test(step), "step 10 has no rule without the tool or no only-the-asked-ones rule");
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
if (!HAVE) console.log(`  SKIPPED  every check of plot-standards: ${NO_PY}`);
report();
