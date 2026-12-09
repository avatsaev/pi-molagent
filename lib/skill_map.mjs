// skill_map.mjs — the skill map of the molagent section, and the search of the tool molagent_skills.
// Plain Node (ESM), no imports: the same result for the same input.
//
// An entry is one skill pi has on: { name, description, path, field, pack, listed, ready, missing }.
// field and pack are null for a skill that is in no pack (the user's own, another package's); listed is
// false for a skill of a kind of work the user's work profile leaves out.

/** The most characters the map takes, unless the config says otherwise (skill_map.budget). */
export const MAP_BUDGET = 8000;
/** The least budget the map is built for. */
export const MAP_BUDGET_MIN = 1000;
/** The most characters of a description on a skill's line. */
export const ONE_LINE = 110;
/** The most skills one call of the tool returns. */
export const TOOL_LIMIT = 10;
/** The tool the map names for the skills it does not. */
export const TOOL = "molagent_skills";

const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

/** The opening of a description as one line of at most max characters: up to a break (. ; : or a dash), else cut at a word. */
export function oneLine(description, max = ONE_LINE) {
  const text = String(description ?? "").replace(/\s+/g, " ").trim();
  if (max <= 0 || !text) return "";
  // the first break that leaves at least 30 characters
  let out = text;
  for (const m of text.matchAll(/\. |; | - | – | — |: /g)) if (m.index >= 30) { out = text.slice(0, m.index); break; }
  if (out.length <= max) return out.replace(/[.;:,]$/, "");
  out = out.slice(0, max - 1);
  const sp = out.lastIndexOf(" ");
  return `${(sp >= max / 2 ? out.slice(0, sp) : out).replace(/[.;:,(]$/, "")}…`;
}

/**
 * The entries of a chat: the skills pi has on (piSkills: its name, description, filePath and
 * disableModelInvocation) joined with what molagent knows of each (skills: the readiness records of the probe).
 * locals: name -> the name pi gives the user's local version of it; view: the skill view's folder, or null;
 * listed: the names the work profile lists, or null for every skill; a skill of the user's packs or in no pack is always
 * listed. A skill pi hides from the model is left out.
 */
export function buildEntries({ piSkills, skills, locals = new Map(), view = null, listed = null }) {
  const pi = new Map((piSkills ?? []).map(s => [s.name, s]));
  const claimed = new Set(), out = [];
  for (const s of skills ?? []) {
    const local = locals.get(s.skill) ?? null;
    claimed.add(s.skill);
    if (local) claimed.add(local);
    const p = (local && pi.get(local)) || pi.get(s.skill);
    if (!p || p.disableModelInvocation) continue;
    out.push({ name: s.skill, description: p.description ?? "", path: view ? `${view}/${s.skill}/SKILL.md` : p.filePath,
               field: s.field, pack: s.pack, listed: !listed || listed.has(s.skill) || Boolean(s.user_pack) || s.field === null,
               ready: s.status === "ready", missing: s.missing ?? [] });
  }
  for (const p of piSkills ?? []) {
    if (claimed.has(p.name) || p.disableModelInvocation) continue;
    out.push({ name: p.name, description: p.description ?? "", path: p.filePath, field: null, pack: null,
               listed: true, ready: true, missing: [] });
  }
  return out;
}

/** <base> when a skill's file is <base>/<name>/SKILL.md, else null. */
function baseOf(e) {
  const tail = `/${e.name}/SKILL.md`;
  return typeof e.path === "string" && e.path.endsWith(tail) ? e.path.slice(0, -tail.length) : null;
}

/** The entries by program, in the order of the fields given, then by name; the skills of no pack last. */
function groupsOf(entries, fieldOrder) {
  const rank = f => { const i = fieldOrder.indexOf(f); return i < 0 ? fieldOrder.length : i; };
  const by = new Map();
  for (const e of entries) {
    const key = e.field === null ? "" : `${e.field} / ${e.pack}`;
    if (!by.has(key)) by.set(key, { key, field: e.field, pack: e.pack, items: [] });
    by.get(key).items.push(e);
  }
  const groups = [...by.values()];
  for (const g of groups) g.items.sort((a, b) => cmp(a.name, b.name));
  return groups.sort((a, b) => (a.field === null) - (b.field === null) || rank(a.field) - rank(b.field) ||
                               cmp(a.field ?? "", b.field ?? "") || cmp(a.pack ?? "", b.pack ?? ""));
}

/** Names as lines of at most width characters. */
function wrap(names, indent, width = 118) {
  const lines = [];
  let cur = indent;
  for (const [i, n] of names.entries()) {
    const piece = n + (i < names.length - 1 ? "," : "");
    if (cur.length > indent.length && cur.length + 1 + piece.length > width) { lines.push(cur); cur = indent; }
    cur += (cur.length > indent.length ? " " : "") + piece;
  }
  if (cur.length > indent.length) lines.push(cur);
  return lines;
}

/**
 * The map: every skill pi has on, by program, within budget characters. The skills of the work profile, and those
 * of no pack, are named with one line each while that fits; then with a shorter line; then by name alone, program
 * by program as far as the budget goes, the rest as a count; then the fields with their counts. A program of a
 * kind of work the profile leaves out is always a count. Returns the lines.
 */
export function renderMap(entries, { budget = MAP_BUDGET, fieldOrder = [] } = {}) {
  budget = Math.max(MAP_BUDGET_MIN, Number.isFinite(budget) ? Math.floor(budget) : MAP_BUDGET);
  if (!entries.length) return ["SKILLS none: pi has no skill on in this chat."];
  const groups = groupsOf(entries, fieldOrder);
  const size = lines => lines.reduce((n, l) => n + l.length + 1, 0);

  // the folder most skills are a subfolder of is named once; any other folder is named where it applies
  const count = new Map();
  for (const e of entries) { const b = baseOf(e); if (b) count.set(b, (count.get(b) ?? 0) + 1); }
  const base = [...count.entries()].sort((a, b) => b[1] - a[1] || cmp(a[0], b[0]))[0]?.[0] ?? null;
  const head = [
    "SKILLS — each holds the instructions for one kind of work. Before work a skill covers, read its SKILL.md with the",
    "  read tool and follow it; paths in it are relative to its folder. Never search the disk for a skill.",
    ...(base ? [`  A skill named below is ${base}/<name>/SKILL.md unless another place is given.`] : []),
    `  A skill not named below, or none that fits the work: the tool ${TOOL} finds it (query, program or field).`,
  ];
  const title = g => (g.field === null ? "in no pack" : g.key);
  const place = g => {
    const bs = new Set(g.items.map(baseOf));
    const b = bs.size === 1 ? [...bs][0] : null;
    return b && b !== base ? b : null;
  };
  const shown = groups.filter(g => g.items.some(e => e.listed));
  const outside = groups.filter(g => !g.items.some(e => e.listed));
  const tail = outside.length
    ? [`outside the user's work profile, found with ${TOOL} only:`, ...wrap(outside.map(g => `${title(g)} (${g.items.length})`), "  ")]
    : [];

  // one line per skill, the description cut shorter until the map fits
  for (const cut of [ONE_LINE, 70, 40]) {
    const lines = [...head];
    for (const g of shown) {
      const at = place(g), items = g.items.filter(e => e.listed), rest = g.items.length - items.length;
      lines.push(`${title(g)} (${g.items.length})${at ? ` — each ${at}/<name>/SKILL.md` : ""}${rest ? ` — ${rest} more with ${TOOL}` : ""}`);
      for (const e of items) {
        const d = oneLine(e.description, cut);
        const own = !at && baseOf(e) !== base ? ` — ${e.path}` : "";
        lines.push(`  ${e.name}${d ? ` — ${d}` : ""}${e.ready ? "" : " [NOT ready]"}${own}`);
      }
    }
    lines.push(...tail);
    if (size(lines) <= budget) return lines;
  }

  // names alone; while that does not fit, the largest program becomes a count
  {
    const line = g => `${title(g)} (${g.items.length})`;
    const block = g => {
      const at = place(g), items = g.items.filter(e => e.listed), own = e => !at && baseOf(e) !== base;
      return [`${line(g)}${at ? ` — each ${at}/<name>/SKILL.md` : ""}:`, ...wrap(items.filter(e => !own(e)).map(e => e.name), "  "),
              ...items.filter(own).map(e => `  ${e.name} — ${e.path}`)];
    };
    const named = new Set(shown.map(g => g.key));
    const build = () => {
      const lines = [...head], counts = [];
      for (const g of shown) { if (named.has(g.key)) lines.push(...block(g)); else counts.push(line(g)); }
      if (counts.length) lines.push(`named by ${TOOL} only:`, ...wrap(counts, "  "));
      return [...lines, ...tail];
    };
    let lines = build();
    for (const g of [...shown].sort((a, b) => size(block(b)) - size(block(a)) || cmp(a.key, b.key))) {
      if (size(lines) <= budget) break;
      named.delete(g.key);
      lines = build();
    }
    if (size(lines) <= budget) return lines;
  }

  // the fields with their counts
  {
    const by = new Map();
    for (const g of groups) {
      const f = g.field ?? "in no pack";
      const r = by.get(f) ?? { skills: 0, programs: 0 };
      r.skills += g.items.length; r.programs += 1;
      by.set(f, r);
    }
    const lines = [...head.slice(0, 2), head[head.length - 1], "fields:",
                   ...wrap([...by.entries()].map(([f, r]) => `${f} (${r.skills} skills, ${r.programs} programs)`), "  ")];
    if (size(lines) <= budget) return lines;
  }
  return [`SKILLS — ${entries.length} skills in ${groups.length} programs. Find one with the tool ${TOOL} (query, program or`,
          "  field), then read its SKILL.md with the read tool and follow it. Never search the disk for a skill."];
}

// ─── the search ───────────────────────────────────────────────────────────────

const STOP = new Set(("a an and any are as at be by can do does for from get give has have how i if in into is it its make me my " +
  "need of on one or please run says so some that the their them then this to up use used user uses want we what when which " +
  "will with you your").split(" "));

/** The words of a text, lower case: letters and digits; a word of one character or a common word is left out. */
export function words(text) {
  return String(text ?? "").toLowerCase().split(/[^a-z0-9]+/).filter(w => w.length > 1 && !STOP.has(w));
}

/** A word as it is compared: no plural s, no -ing or -ed, at most five characters. */
export function stem(w) {
  if (w.length > 3 && w.endsWith("s") && !w.endsWith("ss")) w = w.slice(0, -1);
  if (w.length > 5) w = w.replace(/(ing|ed)$/, "");
  if (w.length > 3 && w[w.length - 1] === w[w.length - 2] && !/[aeiou]/.test(w[w.length - 1])) w = w.slice(0, -1);
  return w.length > 5 ? w.slice(0, 5) : w;
}

/** The stems of a text, and of each pair of neighbour words written as one (td dft: tddft). */
function stems(text) {
  const ws = words(text);
  const out = new Set(ws.map(stem));
  for (let i = 0; i + 1 < ws.length; i++) out.add(stem(ws[i] + ws[i + 1]));
  return out;
}

/** The index of the entries: each with the stems of its name and of its description, program and field. */
export function buildIndex(entries) {
  const docs = entries.map(e => {
    const name = new Set(words(e.name).map(stem));
    name.add(stem(e.name.toLowerCase().replace(/[^a-z0-9]+/g, "")));
    const body = stems(`${e.description} ${e.pack ?? ""} ${e.field ?? ""}`);
    return { entry: e, name, body };
  });
  const df = new Map();
  for (const d of docs) for (const t of new Set([...d.name, ...d.body])) df.set(t, (df.get(t) ?? 0) + 1);
  return { docs, df, n: docs.length };
}

const norm = s => String(s ?? "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

/**
 * The skills of the index that fit: of the program and the field when given, ranked by the query's words (a word in
 * the name counts three times one in the description, a rare word more than a common one); with no query, by name.
 * Returns { results: the first limit entries, total: how many fit, programs: [{ field, pack, skills }] of the index }.
 */
export function search(index, { query = "", program = "", field = "", limit = TOOL_LIMIT } = {}) {
  // a program given as the map prints it, "<field> / <program> (<n>)", is that program of that field
  const both = /^(.+?)\s+\/\s+(.+?)(\s*\(\d+\))?$/.exec(String(program ?? "").trim());
  const prog = norm(both ? both[2] : program), fld = norm(field) || norm(both ? both[1] : "");
  const programs = new Map();
  for (const { entry: e } of index.docs) {
    if (e.field === null) continue;
    const k = `${e.field} / ${e.pack}`;
    programs.set(k, { field: e.field, pack: e.pack, skills: (programs.get(k)?.skills ?? 0) + 1 });
  }
  let docs = index.docs;
  if (prog) docs = docs.filter(d => norm(d.entry.pack) === prog || norm(d.entry.name) === prog);
  if (fld) docs = docs.filter(d => norm(d.entry.field) === fld);
  const q = [...stems(query)];
  let hits;
  if (!q.length) {
    hits = docs.map(d => ({ d, score: 0 })).sort((a, b) => cmp(a.d.entry.name, b.d.entry.name));
    if (!prog && !fld) hits = [];
  } else {
    const idf = t => Math.log(1 + index.n / (index.df.get(t) ?? index.n));
    hits = docs.map(d => {
      let score = 0;
      for (const t of q) score += idf(t) * ((d.name.has(t) ? 3 : 0) + (d.body.has(t) ? 1 : 0));
      return { d, score };
    }).filter(h => h.score > 0).sort((a, b) => b.score - a.score || cmp(a.d.entry.name, b.d.entry.name));
  }
  return { results: hits.slice(0, Math.max(1, limit)).map(h => h.d.entry), total: hits.length,
           programs: [...programs.values()].sort((a, b) => cmp(a.field, b.field) || cmp(a.pack, b.pack)) };
}

/** The tool's answer as text. */
export function renderSearch(found, { query = "", program = "", field = "" } = {}, all = 0) {
  const asked = [query && `"${query}"`, program && `program ${program}`, field && `field ${field}`].filter(Boolean).join(", ");
  const programs = found.programs.map(p => `${p.field} / ${p.pack} (${p.skills})`);
  if (!found.results.length) {
    return [asked ? `No skill fits ${asked}.` : `${all} skills are on. Give a query, a program or a field.`,
            ...(programs.length ? ["Programs (field / program, skills):", ...wrap(programs, "  ")] : [])].join("\n");
  }
  const lines = [`${found.total} ${found.total === 1 ? "skill fits" : "skills fit"} ${asked}` +
                 (found.total > found.results.length ? `; the first ${found.results.length}:` : ":")];
  for (const e of found.results) {
    const state = e.ready ? "ready" : `NOT ready${e.missing?.length ? ` (missing ${e.missing.join(", ")})` : ""}`;
    lines.push(`- ${e.name} — ${oneLine(e.description, 160)}`,
               `  ${state}${e.field === null ? "" : ` · ${e.field} / ${e.pack}`} · ${e.path}`);
  }
  lines.push("Read the SKILL.md of the one that fits with the read tool, then follow it. A skill that is NOT ready: report what it misses and ask the user.");
  return lines.join("\n");
}
