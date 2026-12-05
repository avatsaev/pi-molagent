// probe: lib/probe.py against recorded machines (fixtures/<name>/record, expected.json), a live run on this
// machine, and a record of this machine replayed.   node test/probe/check.mjs
import { spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir, tmpdir, userInfo } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const PKG = join(HERE, "..", "..");
const PROBE = join(PKG, "lib", "probe.py");
const FIX = join(HERE, "fixtures");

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

function probe(args) {
  const t = Date.now();
  const r = spawnSync("python3", ["-B", PROBE, ...args], { encoding: "utf8", timeout: 120000, maxBuffer: 1 << 26 });
  return { code: r.status, out: r.stdout ?? "", err: r.stderr ?? "", seconds: (Date.now() - t) / 1000 };
}
function probeJson(args) {
  const r = probe([...args, "--json"]);
  assert(r.code === 0, `probe ${args.join(" ")}: exit ${r.code} ${r.err.trim().split("\n").pop()}`);
  return { facts: JSON.parse(r.out), seconds: r.seconds };
}
/** The first path where a and b differ, or null. */
function diff(a, b, path = "") {
  if (typeof a !== typeof b || Array.isArray(a) !== Array.isArray(b) || (a === null) !== (b === null)) {
    return `${path || "/"}: ${JSON.stringify(a)?.slice(0, 120)} vs ${JSON.stringify(b)?.slice(0, 120)}`;
  }
  if (a && typeof a === "object") {
    const keys = [...new Set([...Object.keys(a), ...Object.keys(b)])];
    if (Array.isArray(a) && a.length !== b.length) return `${path}: ${a.length} items vs ${b.length}`;
    for (const k of keys) {
      if (!(k in a) || !(k in b)) return `${path}/${k}: only in ${k in a ? "the first" : "the second"}`;
      const d = diff(a[k], b[k], `${path}/${k}`);
      if (d) return d;
    }
    return null;
  }
  return a === b ? null : `${path}: ${JSON.stringify(a)} vs ${JSON.stringify(b)}`;
}

// the format (probe 1): every fact and its keys
const FORMAT = {
  host: ["short", "full", "source"],
  os: ["system", "release", "distribution", "machine", "source"],
  cpu: ["logical_cores", "usable_cores", "model", "source"],
  memory_mb: ["value", "source"],
  gpus: ["value", "note", "source"],
  users_logged_in: ["value", "source"],
  job: ["kind", "id", "cores", "memory_mb", "source"],
  node_role: ["value", "evidence", "source"],
  limits: ["cgroup", "rlimit_cpu_s", "rlimit_as_mb", "source"],
  scheduler: ["kind", "also_found", "commands", "compat_commands", "submit", "cluster", "version", "slurm", "source"],
  modules: ["system", "command", "set_up", "found", "evidence", "source"],
  conda: ["executables", "environments", "source"],
  containers: ["found", "looked_for", "source"],
  storage: ["home", "scratch", "tmpdir", "tmp", "quota", "source"],
  python: ["this", "path_python3", "source"],
  ssh_hosts: ["value", "source"],
  internet: ["checked", "source"],
  timing: ["seconds", "commands", "slowest"],
};
// the partition and qos names of the recorded login node, read from its names.json (no site name in this file)
const RN = JSON.parse(readFileSync(join(FIX, "puma-login", "names.json"), "utf8"));
const fixtures = existsSync(FIX) ? readdirSync(FIX).filter(n => existsSync(join(FIX, n, "record", "index.json"))).sort() : [];
const tmp = mkdtempSync(join(tmpdir(), "molagent-probe-"));
let live = null;

try {
  check("probe-1", "five fixtures, each with record/, expected.json and a one-line SOURCE.txt", () => {
    const want = ["linux-workstation", "macos-laptop", "pbs-login", "puma-compute", "puma-login"];
    assert(JSON.stringify(fixtures) === JSON.stringify(want), `fixtures: ${fixtures.join(", ")}`);
    for (const n of fixtures) {
      assert(existsSync(join(FIX, n, "expected.json")), `${n}: no expected.json`);
      const src = readFileSync(join(FIX, n, "SOURCE.txt"), "utf8").replace(/\n$/, "");
      assert(src.length > 0 && !src.includes("\n"), `${n}: SOURCE.txt is not one line`);
    }
  });
  for (const n of fixtures) {
    check(`probe-replay-${n}`, `--replay of ${n} gives exactly its expected.json`, () => {
      const got = probeJson(["--replay", join(FIX, n, "record")]).facts;
      const want = JSON.parse(readFileSync(join(FIX, n, "expected.json"), "utf8"));
      const d = diff(got, want);
      assert(!d, `differs at ${d}`);
    });
  }
  check("probe-2", "a live --json run here has every key of the format and takes under 60 s", () => {
    live = probeJson(["--record", join(tmp, "rec")]);
    const f = live.facts;
    assert(f.probe === 1 && typeof f.time === "string", `probe ${f.probe}, time ${f.time}`);
    for (const [fact, keys] of Object.entries(FORMAT)) {
      assert(f[fact] && typeof f[fact] === "object", `no fact ${fact}`);
      for (const k of keys) assert(k in f[fact], `${fact} has no key ${k}`);
    }
    assert(Array.isArray(f.errors), "errors is not a list");
    assert(live.seconds < 60, `the run took ${live.seconds} s`);
    return `${live.seconds.toFixed(1)} s, ${f.errors.length} errors`;
  });
  check("probe-3", "--record then --replay of this machine give the same facts", () => {
    assert(live, "the live run failed");
    const again = probeJson(["--replay", join(tmp, "rec")]).facts;
    const d = diff(live.facts, again);
    assert(!d, `differs at ${d}`);
  });
  check("probe-4", "no fixture holds the real user name, home path, user id or account names", () => {
    const names = [["the user name", userInfo().username], ["the home path", homedir()],
                   ["the user id", `user-${userInfo().uid}.slice`], ["the user id", `/run/user/${userInfo().uid}`]];
    const sl = live?.facts?.scheduler?.slurm;
    const partitions = new Set((sl?.partitions ?? []).map(p => p.name));
    // an account named as a partition (a site-wide account of the record) is a site fact, not the user's
    const accounts = new Set([...(sl?.associations ?? []).map(a => a.account), sl?.default_account].filter(Boolean));
    for (const a of accounts) if (!partitions.has(a)) names.push(["an account name", a]);
    let files = 0;
    const walk = (d) => {
      for (const e of readdirSync(d, { withFileTypes: true })) {
        const p = join(d, e.name);
        if (e.isDirectory()) { walk(p); continue; }
        const text = readFileSync(p, "utf8");
        files++;
        for (const [what, v] of names) assert(!text.includes(v), `${p.slice(FIX.length + 1)} holds ${what}`);
      }
    };
    walk(FIX);
    return `${files} files, ${names.length} names (${accounts.size} accounts seen here)`;
  });
  check("probe-5", "an output the parser does not know gives null and an error, never a guess", () => {
    const rec = join(tmp, "strict");
    cpSync(join(FIX, "puma-login", "record"), rec, { recursive: true });
    writeFileSync(join(rec, "sinfo_nodes.out"), "standard|96|515765+|(null)|207\n");
    writeFileSync(join(rec, "sacctmgr_qos.out"), `${RN.qos.part}|ten days|||\n`);
    const f = probeJson(["--replay", rec]).facts;
    const parts = f.scheduler.slurm.partitions;
    assert(parts.length > 0 && parts.every(p => p.node_groups === null), "node groups were read from a '515765+' memory");
    assert(f.scheduler.slurm.qos === null, "qos were read from MaxWall 'ten days'");
    const errs = f.errors.map(e => e.fact);
    assert(errs.includes("scheduler.slurm.partitions") && errs.includes("scheduler.slurm.qos"), `errors: ${errs.join(", ")}`);
  });
  check("probe-6", "(A191) the association query asks DefaultQOS: each association has default_qos, the named one or null when empty; a line with 4 fields is refused, never read; the recorded login and compute nodes give account1's default qos in the record's priority partition", () => {
    const code = [
      "import json, sys", `sys.path.insert(0, ${JSON.stringify(join(PKG, "lib"))})`, "import probe",
      "good = probe.parse_assoc('c|a1|p1|q1,q2|q2\\nc|a1|p2|q1|\\n')",
      "try:\n    probe.parse_assoc('c|a1|p1|q1,q2\\n'); bad = None\nexcept ValueError as e:\n    bad = str(e)",
      "print(json.dumps({'good': good, 'bad': bad}))"].join("\n");
    const r = spawnSync("python3", ["-B", "-c", code], { encoding: "utf8" });
    assert(r.status === 0, `python: ${r.stderr}`);
    const { good, bad } = JSON.parse(r.stdout);
    assert(JSON.stringify(good) === JSON.stringify([{ cluster: "c", account: "a1", partition: "p1", qos: ["q1", "q2"], default_qos: "q2" },
                                                    { cluster: "c", account: "a1", partition: "p2", qos: ["q1"], default_qos: null }]), `parsed: ${JSON.stringify(good)}`);
    assert(bad && bad.includes("expected 5 fields"), `a 4-field line: ${bad}`);
    const cmd = JSON.parse(readFileSync(join(FIX, "puma-login", "record", "index.json"), "utf8")).items.sacctmgr_assoc.argv.join(" ");
    assert(cmd.endsWith("format=Cluster,Account,Partition,QOS,DefaultQOS"), `the recorded query: ${cmd}`);
    for (const n of ["puma-login", "puma-compute"]) {
      const a = probeJson(["--replay", join(FIX, n, "record")]).facts.scheduler.slurm.associations;
      const hp = a.find(x => x.account === "account1" && x.partition === RN.partition.high);
      assert(a.every(x => "default_qos" in x) && hp?.default_qos === RN.qos.part, `${n}: ${JSON.stringify(hp)}`);
    }
    return `default q2 and null read; the 4-field line refused; both records: account1 in ${RN.partition.high}, default ${RN.qos.part}`;
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
