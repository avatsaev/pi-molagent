/**
 * molagent — paths.ts
 *
 * Package-relative path resolution helpers used by both the extension
 * and (via $MOLAGENT_PKG_ROOT) by Python / shell scripts. A skill's folder
 * comes from lib/skills_view.mjs (listSkills), never from a fixed path.
 */

import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/**
 * Absolute path to the package root (the directory that contains
 * extension/, packs/, lib/, etc.).
 *
 * Works whether the extension is loaded via:
 *  - direct path  (`pi -e ./extension/index.ts`)
 *  - package install (`~/.pi/agent/git/.../extension/index.ts`)
 */
export function getPkgRoot(): string {
  // __dirname is the extension/ directory; parent is the package root
  const here = dirname(fileURLToPath(import.meta.url));
  return resolve(here, "..");
}

/**
 * Absolute path to a shared library file under lib/.
 */
export function getLibFile(pkgRoot: string, name: string): string {
  return join(pkgRoot, "lib", name);
}

/**
 * The skill whose scripts a command runs: the first `<name>/scripts/` of a known skill name,
 * whatever path comes before it (the view, packs/..., a user's copy). null when there is none.
 */
export function scriptSkill(cmd: string, names: readonly string[]): string | null {
  if (names.length === 0) return null;
  const alt = names.map(n => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  const m = new RegExp(`(?<![A-Za-z0-9_-])(${alt})/scripts/`).exec(cmd);
  return m ? m[1] : null;
}

/**
 * A command with each $MOLAGENT_SKILLS/<name> and ${MOLAGENT_SKILLS}/<name> of a known skill replaced
 * by that skill's folder: what the shell would have read had the view been made.
 */
export function expandSkillsVar(cmd: string, dirs: ReadonlyMap<string, string>): string {
  return cmd.replace(/\$(?:\{MOLAGENT_SKILLS\}|MOLAGENT_SKILLS)\/([a-z0-9][a-z0-9-]*)(?![a-z0-9-])/g,
                     (all, name: string) => dirs.get(name) ?? all);
}
