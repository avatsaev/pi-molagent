// Types of skills_view.mjs, for the extension's TypeScript.
export interface SkillEntry { name: string; dir: string; field: string | null; pack: string | null; requires: string[]; optional?: string[]; shipped?: string; own?: "based" | "unknown"; local?: string; user_pack?: string }
export interface OwnVersion { dir: string; requires: string[]; optional?: string[]; base: Record<string, unknown> | null }
export interface ViewResult { viewDir: string; links: number; written: string[]; removed: string[]; foreign: string[]; problems: string[] }
export const PACKS: string;
export const RULES: string;
export const OWNER: string;
export function ownPackage(): string;
export function scanSkills(pkgRoot: string, agentDir?: string | null): { skills: SkillEntry[]; problems: string[] };
export function listSkills(pkgRoot: string, agentDir?: string | null): SkillEntry[];
export const BASE_FILE: string;
export function userSkillsDir(agentDir: string): string;
export function ownVersions(agentDir: string | null, names: string[]): Map<string, OwnVersion>;
export interface BrokenOwnVersion { name: string; dir: string; file: string; reason: string }
export function checkOwnVersions(agentDir: string | null, names: string[]): { own: Map<string, OwnVersion>; broken: BrokenOwnVersion[] };
export function piSkillCheck(dir: string, name: string): { skill: boolean; declared?: string; ok?: boolean; reason?: string; requires?: string[]; optional?: string[] };
export function setFrontmatterParser(fn: ((content: string) => { frontmatter: Record<string, unknown> }) | null): void;
export function loadPiParser(agentDir?: string | null): Promise<boolean>;
export function viewDirFor(agentDir: string, pkgRoot: string): string;
export function buildView(viewDir: string, pkgRoot: string, agentDir?: string | null): ViewResult;
export function tempViewDir(agentDir: string, pkgRoot: string): string;
export function ensureView(agentDir: string, pkgRoot: string): { view: string | null; place: "agent" | "temp" | null; built: ViewResult | null; errors: string[] };
