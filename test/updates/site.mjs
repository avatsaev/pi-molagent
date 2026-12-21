// Where and how jobs run, in a file of its own: site.json beside molagent.json (lib/keys.mjs SITE_SECTIONS,
// extension/config.ts loadConfig, lib/init.mjs writeConfigValue, lib/updates.mjs applySiteSplit, lib/rules_check.py):
// A277 to A280. Run from test/acceptance.mjs with its check and assert. Every case works in folders of its own under
// a temporary folder; nothing outside them is written.
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { pathToFileURL } from "node:url";
import { spawnSync } from "node:child_process";

export async function run({ check, assert, PKG, MIRROR }) {
  const INIT = await import(pathToFileURL(join(PKG, "lib", "init.mjs")).href);
  const UP = await import(pathToFileURL(join(PKG, "lib", "updates.mjs")).href);
  const CFGM = await import(join(MIRROR, "config.mts"));
  const T = mkdtempSync(join(tmpdir(), "molagent-site-"));
  const saved = {};
  for (const k of ["MOLAGENT_CONFIG", "MOLAGENT_SKILLS", "PI_CODING_AGENT_DIR"]) { saved[k] = process.env[k]; delete process.env[k]; }
  const read = p => readFileSync(p, "utf8");
  const put = (p, t) => { mkdirSync(dirname(p), { recursive: true }); writeFileSync(p, t); return p; };
  const json = o => JSON.stringify(o, null, 2) + "\n";
  const ag = name => { const d = join(T, name, "agent"); mkdirSync(d, { recursive: true }); return d; };
  const recOf = a => JSON.parse(read(join(a, "molagent", "init.json")));
  const env = { ...process.env };
  for (const k of ["MOLAGENT_CONFIG", "MOLAGENT_SKILLS"]) delete env[k];

  // ─── A277: the loader ───
  {
    const a = ag("load"), cwd = join(T, "load", "work");
    put(join(a, "molagent.json"), json({ binaries: { vmd: "/x/vmd" }, runner: { mode: "local", slurm: { qos: "old", account: "a0" } } }));
    put(join(a, "site.json"), json({ runner: { slurm: { qos: "new" } }, binaries: { vmd: "/y/vmd" }, cluster: { name: "c", login_node_compute_policy: "off" } }));
    put(join(cwd, ".pi", "site.json"), json({ runner: { mode: "slurm" } }));
    const r = await CFGM.loadConfig(cwd, a);
    const none = await CFGM.loadConfig(join(T, "none", "work"), ag("none"));
    check("A277", "molagent reads the user's molagent.json, the site.json beside it, then a project's .pi/molagent.json and .pi/site.json, the later winning key by key; a site.json holds only runner and cluster (any other key is named and ignored); a retired key is dropped; with no file, the warning names the site files too", () => {
      const files = r.files.map(f => `${f.layer}:${f.file.slice(T.length + 1)}`).join(", ");
      assert(files === "user:load/agent/molagent.json, user:load/agent/site.json, project:load/work/.pi/site.json", `files: ${files}`);
      assert(r.config.runner.slurm.qos === "new" && r.config.runner.slurm.account === "a0" && r.config.runner.mode === "slurm" && r.config.binaries.vmd === "/x/vmd" && r.config.cluster.name === "c",
             `values: ${JSON.stringify({ runner: r.config.runner, vmd: r.config.binaries.vmd })}`);
      assert(r.sources["runner.slurm.qos"].file === join(a, "site.json") && r.sources["runner.mode"].layer === "project" && r.sources["binaries.vmd"].file === join(a, "molagent.json"), `sources: ${JSON.stringify(r.sources["runner.slurm.qos"])}`);
      const w = r.warnings.filter(x => x.includes(join(a, "site.json")));
      assert(w.length === 1 && /binaries belongs in the molagent\.json beside it; ignored here/.test(w[0]) && r.warnings.length === 1, `warnings: ${r.warnings.join(" | ")}`);
      assert(r.config.cluster.login_node_compute_policy === undefined, "the retired key is read");
      const nw = none.warnings.find(x => /^No molagent\.json found/.test(x)) ?? "";
      assert(nw.includes(join(T, "none", "agent", "site.json")) && nw.includes(join(T, "none", "work", ".pi", "site.json")), `no file: ${nw}`);
      return `order ${files.replace(/[a-z]+\/(agent|work)\//g, "")}; qos from site.json, mode from the project's; one warning (binaries in site.json); no file: the warning names both site files`;
    });
  }

  // ─── A278: molagent_config_write's writer ───
  {
    const a = ag("write");
    const mol0 = json({ binaries: { vmd: "/x/vmd" } }), site0 = json({ runner: { slurm: { account: "a1" } } });
    put(join(a, "molagent.json"), mol0); put(join(a, "site.json"), site0);
    const args = extra => ({ agentDir: a, file: join(a, "molagent.json"), question: "q", answer: "a", confirm: async () => true, ...extra });
    const w1 = await INIT.writeConfigValue(args({ key: "runner.slurm.qos", value: "std" }));
    const mol1 = read(join(a, "molagent.json")), site1 = read(join(a, "site.json")), rec1 = recOf(a);
    const w2 = await INIT.writeConfigValue(args({ key: "binaries.vmd", value: "/z/vmd" }));
    const site2 = read(join(a, "site.json"));
    const o = ag("old");
    const old0 = json({ binaries: { vmd: "/x/vmd" }, runner: { slurm: { qos: "old" } } });
    put(join(o, "molagent.json"), old0);
    let shown = "";
    const w3 = await INIT.writeConfigValue({ agentDir: o, file: join(o, "molagent.json"), key: "runner.slurm.qos", value: "new", question: "q", answer: "a", confirm: async (_t, m) => { shown = m; return true; } });
    const w4 = await INIT.writeConfigValue({ agentDir: o, file: join(o, "molagent.json"), key: "runner.slurm.qos", value: "new", question: "q", answer: "a", confirm: async () => true });
    check("A278", "molagent_config_write's writer puts runner.* and cluster.* in site.json and the rest in molagent.json, with a backup of the file it changes and the record under that file; a job setting molagent.json still holds from an earlier version leaves it (the confirm says so; its emptied objects go too)", () => {
      assert(w1.status === "written" && w1.file === join(a, "site.json") && mol1 === mol0 && JSON.parse(site1).runner.slurm.qos === "std" && JSON.parse(site1).runner.slurm.account === "a1", `w1: ${JSON.stringify(w1)} ${site1}`);
      assert(w1.backups.length === 1 && read(w1.backups[0]) === site0 && rec1.files[join(a, "site.json")].keys["runner.slurm.qos"].value === "std" && !rec1.files[join(a, "molagent.json")], `w1 backup and record: ${JSON.stringify(w1.backups)} ${JSON.stringify(rec1)}`);
      assert(w2.status === "written" && w2.file === join(a, "molagent.json") && site2 === site1 && JSON.parse(read(join(a, "molagent.json"))).binaries.vmd === "/z/vmd" && read(w2.backups[0]) === mol1, `w2: ${JSON.stringify(w2)}`);
      assert(shown.includes(`It leaves ${join(o, "molagent.json")}, which holds it from an earlier version`), `confirm: ${shown}`);
      assert(w3.status === "written" && w3.backups.length === 1 && read(w3.backups[0]) === old0 && JSON.stringify(JSON.parse(read(join(o, "molagent.json")))) === '{"binaries":{"vmd":"/x/vmd"}}' &&
             JSON.stringify(JSON.parse(read(join(o, "site.json")))) === '{"runner":{"slurm":{"qos":"new"}}}', `w3: ${JSON.stringify(w3)} ${read(join(o, "molagent.json"))}`);
      assert(w4.status === "unchanged" && w4.file === join(o, "site.json"), `w4: ${JSON.stringify(w4)}`);
      return "runner.slurm.qos to site.json, binaries.vmd to molagent.json, each with its backup; from an earlier molagent.json the key moves (named in the confirm), runner left empty goes; again: unchanged";
    });
  }

  // ─── A279: the move at the session start ───
  {
    const s = ag("split"), fM = join(s, "molagent.json"), fS = join(s, "site.json");
    const before = { binaries: { vmd: "/x/vmd" }, runner: { mode: "slurm", slurm: { account: "a1" } },
                     cluster: { name: "c", login_node_compute_policy: "off", preflight: { tight_headroom_fraction: 0.1 } } };
    put(fM, json(before));
    const key = (value) => ({ value, source: { kind: "probe", facts: [] }, date: "2026-12-01" });
    put(join(s, "molagent", "init.json"), json({ init: 1, files: { [fM]: { keys: { "binaries.vmd": key("/x/vmd"), "runner.slurm.account": key("a1"), "cluster.login_node_compute_policy": key("off") }, answers: {} } } }));
    const load0 = await CFGM.loadConfig(join(T, "split", "work"), s);
    const sp = UP.applySiteSplit({ agentDir: s, file: fM });
    const load1 = await CFGM.loadConfig(join(T, "split", "work"), s);
    const sp2 = UP.applySiteSplit({ agentDir: s, file: fM });
    const b = ag("both");
    put(join(b, "molagent.json"), json({ runner: { mode: "local" } })); put(join(b, "site.json"), json({ runner: { mode: "slurm" } }));
    const both = UP.applySiteSplit({ agentDir: b, file: join(b, "molagent.json") });
    const bothMol = read(join(b, "molagent.json"));
    const st = ag("start");
    put(join(st, "molagent.json"), json(before));
    const start = UP.atSessionStart({ pkgRoot: PKG, agentDir: st, env });
    const stB = ag("start-both");
    put(join(stB, "molagent.json"), json({ runner: { mode: "local" } })); put(join(stB, "site.json"), json({ runner: { mode: "slurm" } }));
    const startB = UP.atSessionStart({ pkgRoot: PKG, agentDir: stB, env });
    check("A279", "at a session start runner and cluster of the user's molagent.json move to the site.json beside it (a backup of each file changed, the records of init.json with them, retired keys left behind and named); the settings read are the same; a second start moves nothing; a section both files hold stays where it is, named", () => {
      assert(sp.moved.join() === "runner,cluster" && sp.dropped.join() === "cluster.login_node_compute_policy,cluster.preflight.tight_headroom_fraction" && sp.backups.length === 1 && read(sp.backups[0]) === json(before) && !sp.error,
             `split: ${JSON.stringify(sp)}`);
      assert(JSON.stringify(JSON.parse(read(fM))) === '{"binaries":{"vmd":"/x/vmd"}}' && JSON.stringify(JSON.parse(read(fS))) === '{"runner":{"mode":"slurm","slurm":{"account":"a1"}},"cluster":{"name":"c"}}',
             `files: ${read(fM)} ${read(fS)}`);
      const rec = recOf(s);
      assert(Object.keys(rec.files[fM].keys).join() === "binaries.vmd" && Object.keys(rec.files[fS].keys).join() === "runner.slurm.account", `records: ${JSON.stringify(rec.files)}`);
      assert(JSON.stringify(load0.config) === JSON.stringify(load1.config) && !load1.warnings.length, "the settings read changed");
      assert(!sp2.moved.length && !sp2.backups.length && !sp2.both.length, `again: ${JSON.stringify(sp2)}`);
      assert(both.both.join() === "runner" && !both.moved.length && bothMol === json({ runner: { mode: "local" } }), `both: ${JSON.stringify(both)}`);
      const t = start.text ?? "", tb = startB.text ?? "";
      assert(t.includes(`Where and how jobs run (runner and cluster) moved from ${join(st, "molagent.json")} to its own file, ${join(st, "site.json")}; the file as it was is in `) &&
             t.includes("Left behind, as molagent reads them no more: cluster.login_node_compute_policy, cluster.preflight.tight_headroom_fraction."), `start: ${t}`);
      assert(tb.includes(`${join(stB, "molagent.json")} and ${join(stB, "site.json")} both hold runner, so nothing of it moved`), `start, both: ${tb}`);
      return `runner and cluster moved, 2 retired keys left behind, 1 backup, records moved, the settings read the same; again nothing; both: named, kept`;
    });
  }

  // ─── A280: the rules check names the file a value belongs in ───
  {
    const cfg = put(join(T, "rc", "config.json"), json({ runner: { slurm: { account: "acct9" } }, binaries: { vmd: "/opt/tools/vmd/bin/vmd" } }));
    const rules = put(join(T, "rc", "AGENTS.md"), "# My rules\n\n## Jobs\n- Charge every job to acct9.\n\n## Programs\n- Open structures with /opt/tools/vmd/bin/vmd.\n");
    const r = spawnSync("python3", ["-B", join(PKG, "lib", "rules_check.py"), "--config", cfg, rules], { encoding: "utf8", timeout: 60000, env: { ...env, MOLAGENT_PKG_ROOT: PKG } });
    check("A280", "lib/rules_check.py names the file a site value belongs in: site.json for runner.* and cluster.*, molagent.json for the rest", () => {
      const out = r.stdout ?? "";
      assert(/line 4: rule 5 .*'acct9', the value of runner\.slurm\.account: it belongs in site\.json$/m.test(out), `the account: ${out}${r.stderr}`);
      assert(/line 7: rule 5 .*the value of binaries\.vmd: it belongs in molagent\.json$/m.test(out), `the program: ${out}`);
      return "the account: site.json; the program's path: molagent.json";
    });
  }

  rmSync(T, { recursive: true, force: true });
  for (const [k, v] of Object.entries(saved)) if (v === undefined) delete process.env[k]; else process.env[k] = v;
}
