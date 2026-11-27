// skill-standard: one check per fixed problem of its script (the problem id is in each description).
import { cpSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const CHECKER = join(PKG, "skills", "skill-standard", "scripts", "skill_check.py");
const tmp = tempDir("skill-standard");

try {
  check("skill-standard-1", "5bb3: --against does not report shell variables or emphasis words of the old text", () => {
    const dir = join(tmp, "skill-feedback");
    cpSync(join(PKG, "skills", "skill-feedback"), dir, { recursive: true });
    const old = join(tmp, "old_SKILL.md");
    writeFileSync(old, readFileSync(join(dir, "SKILL.md"), "utf8").replace("## Results",
      "IMPORTANT: keep this.\n\n```bash\nDIH=35; OUT=run1; python3 x.py --dih $DIH --out $OUT\n```\n\n## Results"));
    const r = run("python3", [CHECKER, dir, "--against", old]);
    const compared = r.out.split("\n").filter(l => /^\s+(lost|stale|accepted)\s/.test(l));
    assert(compared.some(l => l.includes("--dih")), `the comparison did not run:\n${r.out}`);
    const noise = compared.filter(l => /\b(DIH|OUT|IMPORTANT)\b/.test(l));
    assert(noise.length === 0, noise.join("\n"));
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
