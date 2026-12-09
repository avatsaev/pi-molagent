// Types of status.mjs, for the extension's TypeScript.
import type { SkillEntry } from "./skills_view.mjs";
export type ToolStateName = "found" | "configured" | "missing" | "broken" | "unchecked";
export interface ToolState {
  id: string; name: string; kind: string; licence: string; state: ToolStateName;
  path: string | null; module: string | null; version: string | null; source: string | null;
  checked: string | null; note: string; fix: { config: string | null; guide: string };
  via?: string[]; need?: Array<[string, string]>; user_pack?: string;
}
export interface SkillState {
  name: string; field: string | null; pack: string | null; requires: string[]; optional?: string[];
  state: "ready" | "blocked"; waiting_for: string[]; unknown: string[];
}
export interface StatusFile {
  status: 1; time: string; package: { version: string | null; commit: string | null };
  profile: { work: string[] } | null;
  tools: Array<{
    id: string; name: string; licence: string; state: ToolStateName; path: string | null; module: string | null;
    version: string | null; source: string | null; checked: string | null;
    needed_by: Array<{ skill: string; loaded: boolean; via?: string; optional?: true }>;
    fix: { config: string | null; guide: string };
    kind: string; note: string; version_checked: string | null;
  }>;
  skills: Array<{ name: string; field: string | null; pack: string | null; loaded: boolean; state: "ready" | "blocked"; waiting_for: string[] }>;
}
export const STATES: string[];
export const BLOCKING: Set<string>;
export const STATUS_VERSION: 1;
export function ownPackage(): string;
export function which(name: string, env?: NodeJS.ProcessEnv): string | null;
export function insideJob(pkgRoot: string, env?: NodeJS.ProcessEnv): string | null;
export function schedulerHere(env?: NodeJS.ProcessEnv): boolean;
export function jobsElsewhere(cfg: unknown, pkgRoot: string, env?: NodeJS.ProcessEnv): boolean;
export function findSpecs(python: string, modules: string[], timeoutMs?: number, env?: NodeJS.ProcessEnv): Promise<Record<string, string | null> | null>;
export function toolStates(pkgRoot: string, cfg: unknown, opts?: { env?: NodeJS.ProcessEnv; now?: string; elsewhere?: boolean; agentDir?: string | null }): Promise<ToolState[]>;
export function skillStates(skills: SkillEntry[], tools: ToolState[]): SkillState[];
export function neededBy(skills: SkillEntry[], tools: ToolState[]): Record<string, Array<{ skill: string; via?: string }>>;
export function packageInfo(pkgRoot: string): { version: string | null; commit: string | null };
export function keyHelp(pkgRoot: string): Record<string, Record<string, string>>;
export function statusPath(agentDir: string): string;
export function readStatus(agentDir: string): StatusFile | null;
export function buildStatus(o: { pkgRoot: string; tools: ToolState[]; skills: SkillEntry[]; loaded?: string[] | null;
                                 work?: string[] | null; previous?: unknown; time?: string;
                                 versions?: Record<string, { version: string; checked: string }> | null;
                                 lastCheck?: { date: string | null; cluster: string | null; used: boolean; why: string | null } | null }): StatusFile;
export function writeStatus(agentDir: string, status: StatusFile): string;
export function loadedByWork(pkgRoot: string, skills: SkillEntry[], work: string[] | null): string[] | null;
