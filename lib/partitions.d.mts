// Types of partitions.mjs, for the extension's TypeScript.
export function avoidList(cfg: unknown): string[];
export function isAvoided(cfg: unknown, name: unknown): boolean;
export function probeDefaultPartition(probe: unknown): string | null;
export function jobPartition(cfg: unknown, probe: unknown): { partition: string; from: "config" | "probe" } | { partition: null; why: string };
