// equilibration-check: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const tmp = tempDir("equilibration-check");
// noise without a trend or a period near the window: a fixed scramble of -1..1
const noise = (i) => (((i * 7919) % 1009) / 504 - 1);
const series = (name, dens) => {
  const p = join(tmp, name);
  const rows = ["Step,Temp,Density"];
  for (let i = 0; i < 2000; i++) rows.push(`${i * 100},${(300 + 3 * noise(i + 5)).toFixed(4)},${(dens(i) + 0.002 * noise(i)).toFixed(6)}`);
  writeFileSync(p, rows.join("\n") + "\n");
  return p;
};

try {
  check("equilibration-check-1", "700b: a density that still rises fails, one that settles at row 600 is averaged from row 601, a steady one passes", () => {
    const E = join(skillDir("equilibration-check"), "scripts", "eqcheck.py");
    const ev = (p) => run("python3", ["-B", E, p]);
    let r = ev(series("steady.csv", () => 1.0));
    assert(r.code === 0 && /VERDICT=PASS/.test(r.out) && /COLUMN Density PASS mean 0\.99999/.test(r.out), `steady: exit ${r.code} ${r.out.slice(-400)} ${r.err.slice(-300)}`);
    r = ev(series("ramp.csv", (i) => 0.9 + 0.1 * i / 2000));
    assert(r.code === 1 && /COLUMN Density FAIL/.test(r.out) && /WINDOW none/.test(r.out), `ramp: exit ${r.code} ${r.out.slice(-400)}`);
    r = ev(series("late.csv", (i) => (i < 600 ? 0.9 + 0.1 * i / 600 : 1.0)));
    assert(/WINDOW rows 601\.\.2000 /.test(r.out), `settling: ${r.out.split("\n").filter((l) => l.startsWith("WINDOW")).join(" ")}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
