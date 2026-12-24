// pi's skill filters of this package that name a skill folder that moved (lib/path_moves.json, lib/updates.mjs
// applyFilterMoves): A281. Run from test/acceptance.mjs with its check and assert. Every case works in folders of its
// own under a temporary folder; nothing outside them is written.
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { pathToFileURL } from "node:url";

export async function run({ check, assert, PKG }) {
  const UP = await import(pathToFileURL(join(PKG, "lib", "updates.mjs")).href);
  const T = mkdtempSync(join(tmpdir(), "molagent-filters-"));
  const put = (p, t) => { mkdirSync(dirname(p), { recursive: true }); writeFileSync(p, t); return p; };
  const env = { ...process.env };
  for (const k of ["MOLAGENT_CONFIG", "MOLAGENT_SKILLS"]) delete env[k];
  const a = join(T, "agent"), file = join(a, "settings.json");
  const settings = { defaultModel: "m", packages: [
    "npm:pi-other",
    { source: "./pkg-link", skills: ["+packs/core/meta/skill-standard/SKILL.md", "-packs/building-analysis/structures/wrap-unwrap/SKILL.md",
                                     "!packs/force-fields/opls/*/references/**", "+packs/molecular-dynamics/lammps/lammps/SKILL.md", "+packs/core/jobs/x/SKILL.md"] },
    { source: "npm:pi-btw", skills: ["+packs/core/meta/skill-standard/SKILL.md"] }] };
  const before = JSON.stringify(settings, null, 2);
  put(file, before);
  // the package as a local path of the agent folder's settings: ./pkg-link is PKG
  const { symlinkSync } = await import("node:fs");
  symlinkSync(PKG, join(a, "pkg-link"));
  const moves = UP.readPathMoves(PKG);
  const start = UP.atSessionStart({ pkgRoot: PKG, agentDir: a, env });
  const after = JSON.parse(readFileSync(file, "utf8"));
  const again = UP.applyFilterMoves({ agentDir: a, pkgRoot: PKG });
  check("A281", "pi's skill filters of this package that name a moved skill folder name its new one, at a session start (a dated backup, the rest of settings.json as it was, said once); one of a skill that is gone is dropped; a glob over a regrouped pack is named and kept; another package's filters stay; a second start changes nothing; every new folder of lib/path_moves.json is a skill of the package", () => {
    for (const m of moves) assert(m.new === null || existsSync(join(PKG, m.new, "SKILL.md")), `${m.new}: no skill there`);
    const mine = after.packages[1].skills;
    assert(JSON.stringify(mine) === JSON.stringify(["+packs/molagent/skills/skill-standard/SKILL.md", "-packs/core/building/wrap-unwrap/SKILL.md",
                                                    "!packs/force-fields/opls/*/references/**", "+packs/core/jobs/x/SKILL.md"]), `filters: ${JSON.stringify(mine)}`);
    assert(JSON.stringify(after.packages[2]) === JSON.stringify(settings.packages[2]) && after.packages[0] === "npm:pi-other" && after.defaultModel === "m", "another entry changed");
    const f = start.filters;
    assert(f.changed.length === 2 && f.dropped.length === 1 && f.left.join() === "!packs/force-fields/opls/*/references/**" && readFileSync(f.backup, "utf8") === before, `result: ${JSON.stringify(f)}`);
    const t = start.text ?? "";
    assert(t.includes(`pi's skill filters of molagent in ${file} named folders that moved`) && t.includes("- +packs/molecular-dynamics/lammps/lammps/SKILL.md is dropped: the pack's README holds what this skill held") &&
           t.includes("that name a folder the package no longer has, as its packs were regrouped; they match nothing now. Set the skills again with pi config:\n- !packs/force-fields/opls/*/references/**"), `message: ${t}`);
    assert(!again.changed.length && !again.dropped.length && again.backup === null, `again: ${JSON.stringify(again)}`);
    return `${moves.length} moves in the table; 2 filters renamed, 1 dropped, a glob over a regrouped pack named and kept; the other package's kept; again nothing`;
  });
  rmSync(T, { recursive: true, force: true });
}
