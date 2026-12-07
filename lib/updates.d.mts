// Types of updates.mjs, for the extension's TypeScript.
export const STATE_VERSION: 1;
export interface SessionStartResult { kind: "same" | "update" | "first"; text: string | null; state: Record<string, unknown>; [k: string]: unknown }
export function atSessionStart(o: { pkgRoot: string; agentDir: string; env?: NodeJS.ProcessEnv; now?: Date; python?: string;
                                    table?: Array<{ old: string; new: string; since: string }> }): SessionStartResult;
export function newerShipped(pkgRoot: string, agentDir: string): Array<{ name: string; dir: string; how: string }>;
export function updateNotes(pkgRoot: string, agentDir: string): string[];
export function logDirOf(agentDir: string, env?: NodeJS.ProcessEnv): string;
export function regressions(pkgRoot: string, agentDir: string, o?: { env?: NodeJS.ProcessEnv; python?: string }): Array<{ skill: string; worked: string; failed: string }>;
