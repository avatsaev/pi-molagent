// Types of skills_view.mjs, for the extension's TypeScript.
export interface SkillEntry { name: string; dir: string; field: string; pack: string; requires: string[]; shipped?: string; own?: "based" | "unknown" }
export interface OwnVersion { dir: string; requires: string[]; base: Record<string, unknown> | null }
export interface ViewResult { viewDir: string; links: number; written: string[]; removed: string[]; foreign: string[]; problems: string[] }
export const PACKS: string;
export const OWNER: string;
export function ownPackage(): string;
export function scanSkills(pkgRoot: string, agentDir?: string | null): { skills: SkillEntry[]; problems: string[] };
export function listSkills(pkgRoot: string, agentDir?: string | null): SkillEntry[];
export const BASE_FILE: string;
export function userSkillsDir(agentDir: string): string;
export function ownVersions(agentDir: string | null, names: string[]): Map<string, OwnVersion>;
export function viewDirFor(agentDir: string, pkgRoot: string): string;
export function buildView(viewDir: string, pkgRoot: string, agentDir?: string | null): ViewResult;
export function tempViewDir(agentDir: string, pkgRoot: string): string;
export function ensureView(agentDir: string, pkgRoot: string): { view: string | null; place: "agent" | "temp" | null; built: ViewResult | null; errors: string[] };
