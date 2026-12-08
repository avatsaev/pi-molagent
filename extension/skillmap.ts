/**
 * molagent — skillmap.ts
 *
 * The skill map and the tool molagent_skills (lib/skill_map.mjs).
 *
 * pi lists every skill it has on in the system prompt, name, description and path: about 200 tokens a skill. The
 * map takes that list's place inside the molagent section and stays within skill_map.budget characters whatever
 * the number of skills; the tool finds the skills the map does not name. The skills themselves are pi's: the
 * package declares them in package.json, and pi's settings switch each on or off.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import type { MolagentConfig } from "./config.js";
import { buildIndex, renderSearch, search, MAP_BUDGET, TOOL, TOOL_LIMIT } from "../lib/skill_map.mjs";
import type { MapEntry, SkillIndex } from "../lib/skill_map.mjs";

/** skill_map.on: false gives pi's own list of every skill. */
export function mapOn(cfg: MolagentConfig | null | undefined): boolean {
  return (cfg as any)?.skill_map?.on !== false;
}

/** skill_map.budget, the most characters of the map. */
export function mapBudget(cfg: MolagentConfig | null | undefined): number {
  const b = (cfg as any)?.skill_map?.budget;
  return typeof b === "number" && Number.isFinite(b) ? b : MAP_BUDGET;
}

/** The tool molagent_skills, over the entries of the chat's last request (null before the first). */
export function registerSkillsTool(pi: ExtensionAPI, getEntries: () => MapEntry[] | null) {
  let cached: { entries: MapEntry[]; index: SkillIndex } | null = null;
  pi.registerTool({
    name: TOOL,
    label: "molagent: find a skill",
    description: `Find the skills for a piece of work among every skill that is on, also those the SKILLS map does not ` +
      `name. Give a query (the work in a few words), a program, a field, or several of them. Returns at most ` +
      `${TOOL_LIMIT} skills: name, what it does, ready or not, and the path of its SKILL.md to read.`,
    parameters: Type.Object({
      query: Type.Optional(Type.String({ description: "the work in a few words, such as: torsion scan of a dimer" })),
      program: Type.Optional(Type.String({ description: "a program of the map, such as gaussian or lammps: its skills only" })),
      field: Type.Optional(Type.String({ description: "a field of the map, such as quantum-chemistry: its skills only" })),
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
