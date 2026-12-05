// Types of after_skill.mjs, for the extension's TypeScript.
export const QUESTION: (skill: string) => string;
export const COMMENT: (skill: string) => string;
export const OPTIONS: string[];
export const ASK_KEY: string;
export const ASKED_ENTRY: string;
export const ASK_TIMEOUT_MS: number;
export const NOT_ASKED: Set<string>;
export interface Judged { skill: string; kind: "done" | "job" | "none"; jobs: string[]; why: string }
export function scriptsRun(cmd: string, names: readonly string[]): string[];
export function jobIds(output: string): string[];
export function exitCode(output: string, isError?: boolean): number;
export function writtenFiles(cmd: string, output: string, cwd: string, since: number): string[];
export function judge(o: { cmd: string; output: string; isError?: boolean; names: readonly string[]; cwd?: string; since?: number }): Judged[];
export function endedJobs(text: string): string[];
export interface Tracker {
  note(results: Judged[]): void;
  jobEnded(id: string): string | null;
  waitingJobs(): string[];
  due(): string[];
  markAsked(skill: string): void;
  wasAsked(skill: string): boolean;
  counted(): Array<[string, string]>;
}
export function createTracker(): Tracker;
export function noProblem(skill: string, comment: string, when?: Date): string;
export interface Kept { ok: boolean; id?: string | null; state: string; file?: string | null; out?: string; err?: string }
export function keepAnswer(o: { pkgRoot: string; agentDir: string; skill: string; answer: string; comment?: string; model?: string; cwd?: string | null;
                                env?: NodeJS.ProcessEnv; python?: string; now?: Date }): Kept;
export function completeMessage(skill: string, k: Kept): string;
