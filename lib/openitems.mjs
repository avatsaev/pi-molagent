// openitems.mjs — what /molagent:init cannot settle by itself (PLAN step 8), handed to the model in one message after
// the summary: the site documents and links (the model reads them and proposes each fact, with its line), the
// job-script lines a program start depends on that lib/jobscripts.py keeps unread, and a program found in two or more
// places that the user left unset. The model asks the user about each item through ask_user_question; a confirmed
// config value goes through the tool molagent_config_write (extension/init.ts: a confirm, then init's writer), a rule
// through rules-standard. Plain Node (ESM, node: modules only).

import { existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { writeJsonAtomic } from "./checkjob.mjs";

/** <agent folder>/molagent/open_items.json: the items of an init whose session reloads before they are sent. */
export function pendingPath(agentDir) { return join(agentDir, "molagent", "open_items.json"); }
/** A pending message older than this is dropped at the session start, not sent. */
export const PENDING_MAX_S = 600;

const RULE_WORDS = /\b(must|never|do not|don't|not allowed|forbidden|required|requires|require|only|limit|limits|maximum|max\.?|at most|login node|login nodes|qos|partition|module load|walltime|wall time)\b/i;

/** The lines of a site document that look like a rule or a site fact: [{ line, text }], at most max. */
export function ruleLines(file, max = 8) {
  let text = "";
  try { if (statSync(file).size > 256 * 1024) return []; text = readFileSync(file, "utf8"); } catch { return []; }
  if (/\0/.test(text.slice(0, 4096))) return [];
  const html = /\.html?$/i.test(file);
  const out = [];
  text.replace(/\r/g, "").split("\n").forEach((ln, i) => {
    const t = (html ? ln.replace(/<[^>]*>/g, " ") : ln).replace(/\s+/g, " ").trim();
    if (t && t.length <= 300 && RULE_WORDS.test(t) && out.length < max) out.push({ line: i + 1, text: t });
  });
  return out;
}

/**
 * The open items. ev: lib/jobscripts.py's output; links: the documentation links the user typed; places: [{ tool,
 * skills, keys, offered: [{ set, label }] }] programs left unset with two or more places; short(file): the file as
 * the chat shows it. [{ kind, file?, line?, text?, why, question }]
 */
export function openItems({ ev, links = [], places = [], short = f => f, readmeOf = null }) {
  const items = [];
  for (const d of ev?.documents ?? []) {
    if (readmeOf && d.file === readmeOf) continue;
    const rl = d.note ? [] : ruleLines(d.file);
    items.push({ kind: "document", file: short(d.file), path: d.file, lines: rl,
                 why: d.note ? `a site document (${d.note}), not read by init` : "a site document, not read by init",
                 question: "Which facts in it should molagent keep? Read it whole, propose each fact it states (a partition and its limits, a required qos, a module name, a login-node rule) with its line, and ask about each." });
  }
  for (const u of links) {
    items.push({ kind: "link", file: u, why: "a link to the site's documentation the user gave",
                 question: "Read the page (and the pages it names for running jobs), propose each fact with the page it came from, and ask about each." });
  }
  for (const s of ev?.scripts ?? []) {
    const starts = (s.programs ?? []).map(p => p.line);
    for (const u of s.unread ?? []) {
      if (!/named by a variable|named by a command substitution/.test(u.why)) continue;
      items.push({ kind: "script-line", file: short(s.file), line: u.line, text: u.text.trim(), why: u.why,
                   question: "Which program does this line start, and where do the jobs get it (a module, a path)?" });
    }
    const firstStart = Math.min(...starts, ...((s.unread ?? []).filter(u => /named by/.test(u.why)).map(u => u.line)));
    if (!Number.isFinite(firstStart)) continue;
    for (const m of s.modules ?? []) {
      if (!(m.line < firstStart) || !m.names.some(n => n.includes("$"))) continue;
      items.push({ kind: "script-line", file: short(s.file), line: m.line, text: m.text.trim(),
                   why: `a module line before the program start at line ${firstStart} names its module by a variable`,
                   question: "Which module does this line load, and should molagent's jobs load it too?" });
    }
    for (const e of s.environment ?? []) {
      if (!e.source || !(e.line < firstStart)) continue;
      items.push({ kind: "script-line", file: short(s.file), line: e.line, text: e.text.trim(),
                   why: `a source line before the program start at line ${firstStart}: init does not read the file it sources (${e.source})`,
                   question: "What does this file set up for the program (a module, a conda environment, a path), and should molagent's jobs do the same?" });
    }
  }
  for (const p of places) {
    items.push({ kind: "program-places", file: p.tool.name, why: `found in ${p.offered.length} places, and the user left ${p.keys.join(", ")} unset`,
                 places: p.offered.map(o => o.label), keys: p.keys,
                 question: `Which of these should molagent's jobs use for ${p.tool.name} (${p.skills.join(", ")})?` });
  }
  return items;
}

/** At most this many items go in one message; the rest are counted, and listed whole in allItemsPath. */
export const ITEMS_MAX = 10;
/** <agent folder>/molagent/open_items.txt: every open item of the last init, numbered as the message numbers them. */
export function allItemsPath(agentDir) { return join(agentDir, "molagent", "open_items.txt"); }

function itemLines(it, i) {
  const L = [];
  const where = it.line ? `${it.file} line ${it.line}` : it.file;
  L.push(`${i + 1}. ${where}: ${it.why}.${it.text ? ` The line: ${JSON.stringify(it.text)}.` : ""}`);
  if (it.lines?.length) L.push(`   Lines that look like rules or site facts: ${it.lines.map(l => `line ${l.line}: ${JSON.stringify(l.text)}`).join("; ")}.`);
  if (it.places?.length) L.push(`   Places found: ${it.places.join("; ")}. Keys: ${it.keys.join(", ")}.`);
  L.push(`   Ask: ${it.question}`);
  return L;
}

/**
 * The one message to the model: the first ITEMS_MAX items; the others are counted, with the file that lists them
 * all (listFile), and the model offers them after the first ones. ask: "tool" (ask_user_question is there) or
 * "text" (the model asks in plain text, one question at a time with its options).
 */
export function openItemsText(items, { listFile = null, ask = "tool" } = {}) {
  const shown = items.slice(0, ITEMS_MAX), rest = items.length - shown.length;
  const how = ask === "tool" ? "with ask_user_question (2 to 4 options, what was found first)"
                             : "in plain text, one question at a time, each with its options numbered (2 to 4, what was found first), and wait for the answer before the next";
  const L = [`molagent:init left ${items.length} open item${items.length === 1 ? "" : "s"} that only the user can settle` +
             (rest > 0 ? `; the first ${shown.length} are here` : "") + `. Ask the user about each, one at a time, ${how}, and act only on the answers:`,
             "- a config value the user confirms: write it with the tool molagent_config_write (the key, the value, the question, the answer, and the file and line or page it came from); never edit molagent.json or site.json yourself;",
             "- a rule the user confirms: through the skill rules-standard;",
             "- what the user does not confirm: drop it. Invent no value.", ""];
  shown.forEach((it, i) => L.push(...itemLines(it, i)));
  if (rest > 0) {
    L.push("", `${rest} more open item${rest === 1 ? " is" : "s are"} listed${listFile ? ` in ${listFile}` : ""} (items ${shown.length + 1} to ${items.length}). ` +
           `After the first ${shown.length}, offer the user to go through them; read that file only if the user says yes.`);
  }
  return L.join("\n");
}

/** Every open item, numbered, into allItemsPath (the message names it when it holds more than ITEMS_MAX). */
export function writeAllItems(agentDir, items) {
  const f = allItemsPath(agentDir);
  mkdirSync(dirname(f), { recursive: true });
  writeFileSync(f, items.flatMap((it, i) => itemLines(it, i)).join("\n") + "\n");
  return f;
}

/** Keep the message for the session start after the reload. */
export function writePending(agentDir, text, now = new Date()) {
  writeJsonAtomic(pendingPath(agentDir), { open_items: 1, time: now.toISOString(), text });
}

/** The pending message, removed: its text when it is fresh, else null. */
export function takePending(agentDir, now = new Date()) {
  const f = pendingPath(agentDir);
  if (!existsSync(f)) return null;
  let j = null;
  try { j = JSON.parse(readFileSync(f, "utf8")); } catch { /* broken: dropped */ }
  rmSync(f, { force: true });
  if (!j?.text || !j.time) return null;
  const age = (now.getTime() - Date.parse(j.time)) / 1000;
  return age >= 0 && age <= PENDING_MAX_S ? j.text : null;
}
