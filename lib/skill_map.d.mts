// Types of skill_map.mjs, for the extension's TypeScript.
export interface MapEntry { name: string; description: string; path: string; field: string | null; pack: string | null; ready: boolean; missing: string[] }
export interface PiSkill { name: string; description?: string; filePath: string; disableModelInvocation?: boolean }
export interface SkillRecord { skill: string; status: string; missing?: string[]; field: string | null; pack: string | null; user_pack?: string }
export const MAP_BUDGET: number;
export const MAP_BUDGET_MIN: number;
export const ONE_LINE: number;
export const TOOL_LIMIT: number;
export const TOOL: string;
export function oneLine(description: string, max?: number): string;
export function loadedSkills<S extends { skill: string }>(o: { piSkills: PiSkill[]; skills: S[]; locals?: Map<string, string> }): S[];
export function buildEntries(o: { piSkills: PiSkill[]; skills: SkillRecord[]; locals?: Map<string, string>; view?: string | null }): MapEntry[];
export function renderMap(entries: MapEntry[], o?: { budget?: number; fieldOrder?: string[] }): string[];
export function words(text: string): string[];
export function stem(word: string): string;
export interface SkillIndex { docs: { entry: MapEntry; name: Set<string>; body: Set<string> }[]; df: Map<string, number>; n: number }
export function buildIndex(entries: MapEntry[]): SkillIndex;
export interface Found { results: MapEntry[]; total: number; programs: { field: string; pack: string; skills: number }[] }
export function search(index: SkillIndex, o?: { query?: string; program?: string; field?: string; limit?: number }): Found;
export function renderSearch(found: Found, asked?: { query?: string; program?: string; field?: string }, all?: number): string;
