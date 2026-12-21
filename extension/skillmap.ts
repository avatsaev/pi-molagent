/**
 * molagent — skillmap.ts
 *
 * The tool molagent_skills (lib/skill_map.mjs): finds a skill among every skill that is on, in a pack or in none.
 * The skills themselves are pi's: the package declares them in package.json, and pi's settings switch each on or off.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { buildIndex, renderSearch, search, TOOL, TOOL_LIMIT } from "../lib/skill_map.mjs";
import type { MapEntry, SkillIndex } from "../lib/skill_map.mjs";

/** The tool molagent_skills, over the entries of the chat's last request (null before the first). */
export function registerSkillsTool(pi: ExtensionAPI, getEntries: () => MapEntry[] | null) {
  let cached: { entries: MapEntry[]; index: SkillIndex } | null = null;
  pi.registerTool({
    name: TOOL,
    label: "molagent: find a skill",
    description: `Find the skills for a piece of work among every skill that is on, in every pack and in none. ` +
      `Give a query (the work in a few words), a program, a field, or several of them. Returns at most ` +
      `${TOOL_LIMIT} skills: name, what it does, ready or not, and the path of its SKILL.md to read.`,
    parameters: Type.Object({
      query: Type.Optional(Type.String({ description: "the work in a few words, such as: torsion scan of a dimer" })),
      program: Type.Optional(Type.String({ description: "a pack, such as gaussian or lammps: its skills only" })),
      field: Type.Optional(Type.String({ description: "a field, such as quantum-chemistry: its skills only" })),
    }),
    async execute(_id: string, params: any) {
      const text = (t: string) => ({ content: [{ type: "text" as const, text: t }], details: undefined });
      const entries = getEntries();
      if (!entries) return text("The skills of this chat are not known to molagent here; use the skills pi lists.");
      if (cached?.entries !== entries) cached = { entries, index: buildIndex(entries) };
      const asked = { query: String(params?.query ?? "").trim(), program: String(params?.program ?? "").trim(),
                      field: String(params?.field ?? "").trim() };
      return text(renderSearch(search(cached.index, asked), asked, entries.length));
    },
  } as any);
}
