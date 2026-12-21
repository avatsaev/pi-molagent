/**
 * molagent — guards.ts
 *
 * The one block of the tool_call hook (G6): a write inside the installed package folder, by the edit and write tools
 * and by a shell command (bash, bg_start).
 *
 * pi's package update resets the installed package folder (git reset --hard): a change made there is lost. G6 is on
 * when the package is inside the agent folder (an install) and off for a checkout elsewhere. A path is judged with its
 * links resolved.
 *
 * A shell command is judged by what it names: the files its redirections write (>, >>, &>), the files the common file
 * commands change (rm, rmdir, mv and its sources, cp, install, ln and rsync to their target, touch, mkdir, tee, chmod,
 * chown, truncate, unlink, sed -i, perl -i, dd of=), a git command that changes a work tree (checkout, reset, pull, ...)
 * and patch, run in a folder of the package; also behind sudo, env, nice, timeout and the like. Each command of a list
 * or a pipe is judged in the folder a cd, pushd or popd before it left, a cd inside ( ) ending with it. A link removed,
 * moved or replaced (rm, unlink, mv, ln) is judged by its own folder, not by what it leads to. $HOME, $PWD, $MOLAGENT_PKG_ROOT and $MOLAGENT_SKILLS are put in; a path with another variable or a command
 * inside is not judged, nor what a script or a program writes by itself.
 */

import { existsSync, realpathSync } from "node:fs";
import { basename, dirname, isAbsolute, join, relative, resolve } from "node:path";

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
        : "The package's files change only with a package release: tell the user what you would change."),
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

// ─── shell commands ──────────────────────────────────────────────────────────

interface Word { text: string; known: boolean; link?: boolean }
interface Simple { words: Word[]; redirects: { op: string; target: Word }[]; group?: "(" | ")" }

/**
 * The simple commands of a shell command: words with quotes removed (known false when a part could not be read: a
 * variable other than the ones given, a command inside, an unclosed quote) and the redirections; a here-document's
 * lines are skipped; ( and ) are marks of their own (a subshell: a cd inside it ends with it); { } are passed over.
 */
export function shellCommands(cmd: string, vars: Record<string, string>): Simple[] {
  const out: Simple[] = [];
  let cur: Simple = { words: [], redirects: [] };
  let word = "", inWord = false, known = true, pendingOp: string | null = null;
  const heredocs: { tag: string; strip: boolean }[] = [];
  const endWord = () => {
    if (!inWord) return;
    const w = { text: word, known };
    if (pendingOp) { cur.redirects.push({ op: pendingOp, target: w }); pendingOp = null; }
    else cur.words.push(w);
    word = ""; inWord = false; known = true;
  };
  const endCommand = () => { endWord(); if (cur.words.length || cur.redirects.length) out.push(cur); cur = { words: [], redirects: [] }; pendingOp = null; };
  const varAt = (i: number): [string | null, number] => {
    const m = /^\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))/.exec(cmd.slice(i));
    if (!m) return [null, i + 1];
    const name = m[1] ?? m[2];
    return [name in vars ? vars[name] : null, i + m[0].length];
  };
  // a $( ... ) or ` ... ` part: skipped to its end, the word unknown
  const skipSub = (i: number): number => {
    if (cmd[i] === "`") { const j = cmd.indexOf("`", i + 1); return j < 0 ? cmd.length : j + 1; }
    let depth = 0;
    for (let j = i + 1; j < cmd.length; j++) {
      if (cmd[j] === "(") depth++;
      else if (cmd[j] === ")" && --depth === 0) return j + 1;
    }
    return cmd.length;
  };
  let i = 0;
  while (i < cmd.length) {
    const c = cmd[i];
    if (c === "\n") {
      endCommand();
      i++;
      // the lines of each here-document opened on this line
      for (const h of heredocs.splice(0)) {
        while (i < cmd.length) {
          const e = cmd.indexOf("\n", i), line = cmd.slice(i, e < 0 ? cmd.length : e);
          i = e < 0 ? cmd.length : e + 1;
          if ((h.strip ? line.replace(/^\t+/, "") : line) === h.tag) break;
        }
      }
      continue;
    }
    if (c === " " || c === "\t") { endWord(); i++; continue; }
    if (c === "#" && !inWord) { while (i < cmd.length && cmd[i] !== "\n") i++; continue; }
    if (c === ";" || c === "|" || c === "&" && cmd[i + 1] !== ">") { endCommand(); i++; continue; }
    if (c === "(" || c === ")") { endCommand(); out.push({ words: [], redirects: [], group: c }); i++; continue; }
    if ((c === "{" || c === "}") && !inWord && /^(?:[\s;]|$)/.test(cmd[i + 1] ?? "")) { endCommand(); i++; continue; }
    // redirections: [n]> [n]>> >| &> &>> < << <<< n>&m
    const r = /^(\d*)(<<<|<<-?|&>>|&>|>>|>\||>&|<&|<>|>|<)/.exec(cmd.slice(i));
    if (r && !(inWord && r[1] !== "")) {
      // a word of digits just before is the redirection's file descriptor; another word ends here
      if (inWord && /^\d+$/.test(word)) { word = ""; inWord = false; known = true; } else endWord();
      const op = r[2];
      i += r[0].length;
      if (op === "<<" || op === "<<-") {
        const m = /^\s*(['"]?)([A-Za-z0-9_.-]+)\1/.exec(cmd.slice(i));
        if (m) { heredocs.push({ tag: m[2], strip: op === "<<-" }); i += m[0].length; }
        continue;
      }
      if (op === ">&" || op === "<&") { const m = /^\s*(\d+|-)(?![\w./])/.exec(cmd.slice(i)); if (m) { i += m[0].length; continue; } }
      endWord();
      pendingOp = op;
      while (cmd[i] === " " || cmd[i] === "\t") i++;
      continue;
    }
    inWord = true;
    if (c === "'") { const j = cmd.indexOf("'", i + 1); if (j < 0) { known = false; word += cmd.slice(i + 1); i = cmd.length; } else { word += cmd.slice(i + 1, j); i = j + 1; } continue; }
    if (c === "\\") { if (cmd[i + 1] === "\n") { i += 2; continue; } word += cmd[i + 1] ?? ""; i += 2; continue; }
    if (c === "`") { known = false; i = skipSub(i); continue; }
    if (c === "$" && cmd[i + 1] === "(") { known = false; i = skipSub(i + 1); continue; }
    if (c === "$") { const [v, j] = varAt(i); if (v === null) known = false; else word += v; i = j; continue; }
    if (c === '"') {
      let j = i + 1;
      while (j < cmd.length && cmd[j] !== '"') {
        if (cmd[j] === "\\" && j + 1 < cmd.length) { word += cmd[j + 1]; j += 2; continue; }
        if (cmd[j] === "`") { known = false; j = skipSub(j); continue; }
        if (cmd[j] === "$" && cmd[j + 1] === "(") { known = false; j = skipSub(j + 1); continue; }
        if (cmd[j] === "$") { const [v, k] = varAt(j); if (v === null) known = false; else word += v; j = k; continue; }
        word += cmd[j++];
      }
      if (j >= cmd.length) known = false;
      i = j + 1;
      continue;
    }
    if (c === "~" && word === "" && /^~(\/|$|[\s;|&)])/.test(cmd.slice(i))) { word += vars.HOME ?? "~"; i++; continue; }
    word += c; i++;
  }
  endCommand();
  return out;
}

/** The options of a file command that take a value (the next word, or the rest of the word). */
const VALUE_OPTS: Record<string, RegExp> = {
  touch: /^-[dtr]$/, mkdir: /^-m$/, cp: /^-[tS]$/, mv: /^-[tS]$/, install: /^-[tSgmo]$/, ln: /^-[tS]$/, rsync: /^-[efT]$/,
  truncate: /^-[sr]$/, sed: /^-[a-hj-zA-Z]*[ef]$/, perl: /^-[a-hj-zA-Z]*[eE]$|^-[IMmx]$/, chmod: /^--reference$/, chown: /^--reference$/, tee: /^$/,
};
/** The commands that run the next one, and their options that take a value. */
const WRAPPERS: Record<string, RegExp> = {
  sudo: /^-[ugCDhprtU]$/, env: /^-[uCS]$/, nice: /^-n$/, timeout: /^-[sk]$/, exec: /^-a$/, command: /^$/, nohup: /^$/, time: /^$/, builtin: /^$/,
};
const GIT_WRITES = new Set(["checkout", "switch", "restore", "reset", "clean", "apply", "am", "merge", "rebase", "pull", "stash",
                            "commit", "mv", "rm", "cherry-pick", "revert", "init", "clone", "add", "submodule"]);

/** The words of the command that runs: leading assignments and the commands that run another (with their options) left out. */
function commandWords(words: Word[]): Word[] {
  const w = words.slice();
  for (;;) {
    if (w.length && /^[A-Za-z_][A-Za-z0-9_]*=/.test(w[0].text)) { w.shift(); continue; }
    const wrap = w.length ? WRAPPERS[w[0].text] : undefined;
    if (!wrap) return w;
    const name = w.shift()!.text;
    while (w.length && w[0].text.startsWith("-") && w[0].text !== "-") {
      const o = w.shift()!.text;
      if (o === "--") break;
      if (wrap.test(o) && w.length) w.shift();
    }
    if (name === "timeout" && w.length) w.shift();          // the duration
    if (name === "nice" && w.length && /^-?\d+$/.test(w[0].text)) w.shift();
  }
}

/** The paths a simple command writes, as written (relative ones from its folder), with the command's own folder. A path
 * marked link is judged without following its last part: rm, unlink, mv and ln change the link, not what it leads to. */
function writesOf(s: Simple, cwd: string | null): { paths: Word[]; here: boolean } {
  const paths = s.redirects.filter(r => /^(>|>>|>\||&>|&>>|<>|>&)$/.test(r.op)).map(r => r.target);
  const w = commandWords(s.words);
  if (!w.length) return { paths, here: false };
  const name = w[0].text.split("/").pop() ?? "";
  const args = w.slice(1);
  const vopt = VALUE_OPTS[name] ?? /^$/;
  const plain: Word[] = [], opts: string[] = [];
  let target: Word | null = null, ended = false;
  for (let k = 0; k < args.length; k++) {
    const a = args[k];
    if (!ended && a.text === "--") { ended = true; continue; }
    // a mode of chmod may start with - (chmod -x file)
    const chmodMode = name === "chmod" && !plain.length && /^-[rwxXst]+$/.test(a.text);
    if (!ended && a.text.startsWith("-") && a.text !== "-" && !chmodMode) {
      opts.push(a.text);
      if (/^(-t|--target-directory)$/.test(a.text) && args[k + 1]) { target = args[++k]; continue; }
      if (a.text.startsWith("--target-directory=")) { target = { text: a.text.slice(19), known: a.known }; continue; }
      if (vopt.test(a.text) && args[k + 1]) { k++; continue; }
      continue;
    }
    plain.push(a);
  }
  const inPlace = opts.some(o => /^-[a-zA-Z]*i/.test(o) || o.startsWith("--in-place"));
  switch (name) {
    case "rm": case "rmdir": case "unlink":
      paths.push(...plain.map(a => ({ ...a, link: true }))); break;
    case "touch": case "mkdir": case "tee": case "truncate": case "shred":
      paths.push(...plain); break;
    case "chmod": case "chown": case "chgrp":
      paths.push(...(opts.some(o => o.startsWith("--reference")) ? plain : plain.slice(1))); break;
    case "mv":
      paths.push(...(target ? plain : plain.slice(0, -1)).map(a => ({ ...a, link: true })), ...(target ? [target] : plain.slice(-1))); break;
    case "cp": case "install": case "rsync":
      if (name === "install" && opts.includes("-d")) { paths.push(...plain); break; }
      if (target) paths.push(target); else if (plain.length > 1) paths.push(plain[plain.length - 1]); break;
    case "ln":
      // with -n or -T a link named last is replaced; without, a link to a folder gets the new link inside that folder
      if (target) paths.push(target); else if (plain.length > 1) paths.push({ ...plain[plain.length - 1], link: opts.some(o => /^-[a-zA-Z]*[nT]/.test(o) || o === "--no-dereference" || o === "--no-target-directory") }); else if (plain.length === 1) return { paths, here: true }; break;
    case "sed":
      if (inPlace) paths.push(...(opts.some(o => /^-[a-hj-zA-Z]*[ef]$/.test(o) || /^--(expression|file)/.test(o)) ? plain : plain.slice(1))); break;
    case "perl":
      if (opts.some(o => /^-(?![IMmxlCdDF0])[a-zA-Z]*i/.test(o))) paths.push(...(opts.some(o => /^-[a-hj-zA-Z]*[eE]$/.test(o)) ? plain : plain.slice(1))); break;
    case "dd":
      paths.push(...plain.filter(a => a.text.startsWith("of=")).map(a => ({ text: a.text.slice(3), known: a.known }))); break;
    case "patch":
      return { paths, here: true };
    case "git": {
      // git [-C dir | --work-tree=dir] <subcommand>: a subcommand that changes the work tree, in dir or in the command's
      // folder; stash list and show, clean -n and submodule status and summary only read
      const g = w.slice(1);
      let dir: Word | null = null, k = 0;
      for (; k < g.length && g[k].text.startsWith("-"); k++) {
        if (g[k].text === "-C" && g[k + 1]) dir = g[++k];
        else if (g[k].text.startsWith("--work-tree=")) dir = { text: g[k].text.slice(12), known: g[k].known };
        else if (g[k].text === "-c") k++;
      }
      const sc = g[k]?.text, rest = g.slice(k + 1).map(x => x.text);
      const reads = sc === "stash" && ["list", "show"].includes(rest[0]) || sc === "clean" && rest.some(x => /^(-[a-zA-Z]*n[a-zA-Z]*|--dry-run)$/.test(x)) ||
                    sc === "submodule" && ["status", "summary"].includes(rest[0]);
      if (sc && GIT_WRITES.has(sc) && !reads) { if (dir) paths.push(dir); else return { paths, here: true }; }
      break;
    }
  }
  return { paths, here: false };
}

/** G6 for a shell command: the first path it writes inside the package folder, judged in cwd; null when none. */
export function shellVerdict(command: string, ctx: { pkgRoot?: string; agentDir?: string | null; cwd?: string }): GuardVerdict | null {
  const pkg = packageFolder(ctx.pkgRoot, ctx.agentDir);
  if (!pkg || typeof command !== "string" || !command.trim()) return null;
  const vars: Record<string, string> = {};
  for (const k of ["HOME", "MOLAGENT_PKG_ROOT", "MOLAGENT_SKILLS"]) if (process.env[k]) vars[k] = process.env[k] as string;
  if (ctx.pkgRoot) vars.MOLAGENT_PKG_ROOT = ctx.pkgRoot;
  let cwd: string | null = ctx.cwd ?? null;
  const subshells: (string | null)[] = [], pushed: (string | null)[] = [];
  const short = command.trim().split("\n")[0].slice(0, 80) + (command.trim().length > 80 || command.trim().includes("\n") ? " ..." : "");
  for (const s of shellCommands(command, vars)) {
    if (s.group === "(") { subshells.push(cwd); continue; }
    if (s.group === ")") { if (subshells.length) cwd = subshells.pop()!; continue; }
    if (cwd) vars.PWD = cwd; else delete vars.PWD;
    const first = s.words.find(w => !/^[A-Za-z_][A-Za-z0-9_]*=/.test(w.text));
    if (first && (first.text === "cd" || first.text === "pushd")) {
      const args = s.words.slice(s.words.indexOf(first) + 1).filter(a => !(a.text.startsWith("-") && a.text !== "-"));
      const to = args[0];
      if (first.text === "pushd") pushed.push(cwd);
      cwd = !to ? (first.text === "cd" ? vars.HOME ?? null : cwd) : to.known && to.text !== "-" ? toolPath(to.text, cwd) : null;
      continue;
    }
    if (first && first.text === "popd") { cwd = pushed.length ? pushed.pop()! : null; continue; }
    const { paths, here } = writesOf(s, cwd);
    if (here && cwd) { const p = realPath(cwd); if (inside(p, pkg)) return packageVerdict(`The command \`${short}\` changes files in ${cwd}`, p, pkg); }
    for (const w of paths) {
      if (!w.known || !w.text) continue;
      // a glob: the folder before its first pattern
      const g = w.text.search(/[*?[]/);
      const text = g < 0 ? w.text : w.text.slice(0, w.text.lastIndexOf("/", g) + 1) || ".";
      const abs = toolPath(text, cwd);
      // a link removed, moved or replaced: its folder is judged, not what it leads to
      const p = abs && (w.link && g < 0 && !text.endsWith("/") ? join(realPath(dirname(abs)), basename(abs)) : realPath(abs));
      if (p && inside(p, pkg)) return packageVerdict(`The command \`${short}\` writes ${w.text}`, p, pkg);
    }
  }
  return null;
}

/** G6 alone, for the tests: an edit or write tool call. */
export function packageWrite(tool: { toolName: string; input: any },
                             ctx: { pkgRoot: string; agentDir: string | null; cwd?: string }): GuardVerdict | null {
  return evaluateToolGuards(tool.toolName, tool.input, ctx);
}
