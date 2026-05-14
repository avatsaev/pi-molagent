/**
 * molagent — paths.ts
 *
 * Package-relative path resolution helpers used by both the extension
 * and (via $MOLAGENT_PKG_ROOT) by Python / shell scripts.
 */

import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { existsSync, readdirSync, statSync } from "node:fs";

/**
 * Absolute path to the package root (the directory that contains
 * extension/, skills/, lib/, etc.).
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
 * Absolute path to the skills/ directory.
 */
export function getSkillsRoot(pkgRoot: string): string {
  return join(pkgRoot, "skills");
}

/**
 * Absolute path to a specific skill's scripts/ directory.
 */
export function getSkillScriptsDir(pkgRoot: string, skillName: string): string {
  return join(pkgRoot, "skills", skillName, "scripts");
}

/**
 * Absolute path to a specific file inside a skill's scripts/ directory.
 */
export function getSkillScript(pkgRoot: string, skillName: string, script: string): string {
  return join(getSkillScriptsDir(pkgRoot, skillName), script);
}

/**
 * Absolute path to a shared library file under lib/.
 */
export function getLibFile(pkgRoot: string, name: string): string {
  return join(pkgRoot, "lib", name);
}

/**
 * Return the list of all skill directory names present on disk (synchronous).
 */
export function listSkillNames(pkgRoot: string): string[] {
  const skillsDir = getSkillsRoot(pkgRoot);
  if (!existsSync(skillsDir)) return [];
  return readdirSync(skillsDir).filter((entry: string) => {
    try {
      return (
        statSync(join(skillsDir, entry)).isDirectory() &&
        existsSync(join(skillsDir, entry, "SKILL.md"))
      );
    } catch {
      return false;
    }
  });
}
