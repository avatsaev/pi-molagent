// Types of init.mjs, for the extension's TypeScript.
export const INIT_VERSION: 1;
export const SITE_README: string;
export const HOME_SCAN: { depth: number; max_kb: number; head_kb: number };
export const MACHINE_FACTS: string[];
export interface InitUi {
  select(title: string, options: string[], o?: { id: string }): Promise<string | undefined>;
  confirm(title: string, message: string, o?: { id: string }): Promise<boolean>;
  input(title: string, placeholder?: string, o?: { id: string }): Promise<string | undefined>;
}
export interface InitOptions {
  pkgRoot: string; agentDir: string; cwd: string; target?: "user" | "project"; userFile: string;
  loadConfig: () => Promise<{ config: unknown; userConfig: Record<string, unknown> }>;
  ui: InitUi; say: (text: string, level?: "info" | "warning" | "error") => void;
  env?: NodeJS.ProcessEnv; reload?: (() => Promise<void>) | null; python?: string; now?: Date; probe?: unknown;
  handOff?: ((text: string) => void | Promise<void>) | null; checkWaitS?: number; pollMs?: number; checkProbe?: boolean;
  sbatch?: string | null; askTool?: boolean;
}
export interface InitResult {
  status: "written" | "unchanged" | "stopped" | "refused"; file: string; backup: string | null;
  proposals: Array<{ key: string; value: unknown; source: unknown; for?: string }>;
  changes: Array<{ key: string; old?: unknown; value: unknown; source: unknown; how: "added" | "changed"; note?: string }>;
  asked: Array<{ id: string; method: string; title: string; options?: string[]; placeholder?: string; message?: string }>;
}
export function runInit(o: InitOptions): Promise<InitResult>;
export function readConfigFile(file: string): { raw: string | null; obj: Record<string, unknown> } | { error: string };
export function setKeyPaths(raw: string, values: Record<string, unknown>): string;
export function removeKeyPaths(raw: string, keys: string[]): string;
export function moveKeyPaths(raw: string, moves: Array<{ old: string; new: string }>): string;
export function backupFile(agentDir: string, file: string, raw: string, name: string, stamp: string): string;
export function writeAtomic(file: string, text: string): void;
export function backupDir(agentDir: string): string;
export function stamps(d?: Date): { date: string; stamp: string };
export function loginBudget(probe: unknown): { values: Array<{ key: string; value: number; facts: string[]; rule: string }>; why: string | null };
export function unsourcedKeys(written: unknown, before: unknown, record: unknown, file: string): string[];
export function readRecord(agentDir: string): { init: 1; files: Record<string, unknown> };
export function initPath(agentDir: string): string;
export function siteDir(agentDir: string): string;
export function sameValue(a: unknown, b: unknown): boolean;
export function blockedPath(obj: unknown, key: string): { at: string; value: unknown } | null;
export function parseValue(text: string): unknown;
export interface Higher { layer: string; file: string | null; value: unknown }
export function writeConfigValue(o: {
  agentDir: string; file: string; key: string; value: unknown; question: string; answer: string; source?: string | null;
  confirm: (title: string, message: string) => Promise<boolean>; check?: (() => Promise<string[]>) | null; now?: Date;
  meaning?: string | null; effective?: { value: unknown; layer: string | null; file: string | null } | null; higher?: Higher | null; packageDefault?: unknown;
  by?: "model" | "user";
}): Promise<{ status: "written" | "unchanged" | "stopped" | "refused"; why?: string; backup?: string | null; higher?: Higher | null }>;
export const SHARED_KEYS: string[];
export const GUARD_KEYS: Array<{ key: string; guard: string; dir: (a: unknown, b: unknown) => string | null }>;
export const RUN_KEYS: RegExp[];
export function guardEffects(key: string, old: unknown, value: unknown): Array<{ key: string; guard: string; dir: string; text: string }>;
export function configChangeText(o: { file: string; key: string; value: unknown; meaning?: string | null;
  effective?: { value: unknown; layer: string | null; file: string | null } | null; higher?: Higher | null; backups: string;
  base?: { value: unknown; layer: string | null; file: string | null } | null }): string;
