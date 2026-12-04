// Types of checkjob.mjs, for the extension's TypeScript.
export function lastCheck(agentDir: string): { dir: string; stamp: string; plan: unknown; result: any; announced: boolean; jobId: string | null } | null;
export function applyChecks(o: { result: unknown; toolDefs: unknown[]; cfg: unknown; states: any[] }): Array<{ id: string; before: any; after: any }>;
export function changeText(c: { id: string; before: any; after: any }): string;
export function markAnnounced(dir: string): void;
export function schedulerSigns(probe: unknown): Array<{ scheduler: string; sign: string }>;
export function probeCluster(probe: unknown): string | null;
export function thisMachine(env?: NodeJS.ProcessEnv): { cluster: string | null; host: string | null };
export function sameCluster(result: unknown, here: { cluster: string | null; host: string | null }): { same: boolean; why?: string };
