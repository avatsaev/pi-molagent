/**
 * molagent — guards.ts
 *
 * The one block of the tool_call hook (G6): the edit and write tools inside the installed package folder.
 *
 * pi's package update resets the installed package folder (git reset --hard): a change made there is lost. G6 is on
 * when the package is inside the agent folder (an install) and off for a checkout elsewhere. A path is judged with its
 * links resolved. What a shell command or a script writes is not judged.
 */

import { existsSync, realpathSync } from "node:fs";
import { dirname, isAbsolute, relative, resolve } from "node:path";

export interface GuardVerdict {
  guard:  string;
  reason: string;
}

/** The package folder's real path when G6 is on, else null. */
function packageFolder(pkgRoot?: string, agentDir?: string | null): string | null {
  if (!pkgRoot || !agentDir) return null;
  try {
    const p = realpathSync(pkgRoot), a = realpathSync(agentDir);
    return p.startsWith(a + "/") ? p : null;
  } catch { return null; }
}

/** The path with the links of its nearest existing folder resolved (the file itself need not exist). */
function realPath(path: string): string {
  let p = path;
  while (!existsSync(p) && dirname(p) !== p) p = dirname(p);
  try { return resolve(realpathSync(p), relative(p, path)); } catch { return path; }
}

const inside = (path: string, dir: string): boolean => path === dir || path.startsWith(dir + "/");

/** A tool's path as a whole path: ~ from HOME, an absolute one as it is, a relative one from cwd (null when not known). */
function toolPath(text: string, cwd: string | null): string | null {
  if (text === "~" || text.startsWith("~/")) return process.env.HOME ? resolve(process.env.HOME, text.slice(2)) : null;
  if (text.startsWith("~")) return null;
  if (isAbsolute(text)) return resolve(text);
  return cwd === null ? null : resolve(cwd, text);
}

function packageVerdict(what: string, path: string, pkg: string): GuardVerdict {
  const parts = relative(pkg, path).split("/");
  const skill = parts[0] === "packs" && parts.length >= 4 ? parts[3] : null;
  return {
    guard: "G6",
    reason: `${what} inside the package folder, which the next package update resets: the change would be lost.\n\n` +
      (skill
        ? `To change ${skill}: node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs mine ${skill} copies it to ` +
          `<agent folder>/skills/${skill}-local/, which pi uses in place of ${skill} after /reload; make the change there.`
        : "This file changes only with a package release: tell the user what you would change."),
  };
}

/** G6 for the edit and write tools: input.path, relative to cwd. */
export function evaluateToolGuards(toolName: string, input: any, ctx: { pkgRoot?: string; agentDir?: string | null; cwd?: string }): GuardVerdict | null {
  if (toolName !== "edit" && toolName !== "write") return null;
  const pkg = packageFolder(ctx.pkgRoot, ctx.agentDir);
  const path = typeof input?.path === "string" ? input.path.replace(/^@/, "") : "";
  const abs = pkg && path ? toolPath(path, ctx.cwd ?? null) : null;
  const p = abs && realPath(abs);
  return p && pkg && inside(p, pkg) ? packageVerdict(`The ${toolName} tool changes ${path}`, p, pkg) : null;
}

/** G6 alone, for the tests: an edit or write tool call. */
export function packageWrite(tool: { toolName: string; input: any },
                             ctx: { pkgRoot: string; agentDir: string | null; cwd?: string }): GuardVerdict | null {
  return evaluateToolGuards(tool.toolName, tool.input, ctx);
}
