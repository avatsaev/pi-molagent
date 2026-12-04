// Types of skills_view.mjs, for the extension's TypeScript.
export interface SkillEntry { name: string; dir: string; field: string; pack: string; requires: string[] }
export interface ViewResult { viewDir: string; links: number; written: string[]; removed: string[]; foreign: string[]; problems: string[] }
export const PACKS: string;
export const OWNER: string;
export function ownPackage(): string;
export function scanSkills(pkgRoot: string): { skills: SkillEntry[]; problems: string[] };
export function listSkills(pkgRoot: string): SkillEntry[];
export function viewDirFor(agentDir: string, pkgRoot: string): string;
export function buildView(viewDir: string, pkgRoot: string): ViewResult;
export function tempViewDir(agentDir: string, pkgRoot: string): string;
export function ensureView(agentDir: string, pkgRoot: string): { view: string | null; place: "agent" | "temp" | null; built: ViewResult | null; errors: string[] };
