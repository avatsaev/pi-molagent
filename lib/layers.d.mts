// Types of layers.mjs, for the extension's TypeScript.
import type { MapEntry } from "./skill_map.mjs";
export const FIELDS_MARK: string;
export const PACKS_MARK: string;
export const SKILLS_MARK: string;
export const NO_PACK_MAX: number;
export interface CatalogField { id: string; title: string; folder: string; always: boolean; default: boolean }
export function readCatalog(pkgRoot: string): CatalogField[] | null;
export function ownPacksRoot(agentDir: string | null): string | null;
export function packScope(readme: string): string;
export interface OwnPack { field: string; pack: string; dir: string; readme: string; skills: string[] }
export function ownPacks(pkgRoot: string, agentDir: string | null): OwnPack[];
export function fieldLines(o: { pkgRoot: string; agentDir?: string | null; entries?: MapEntry[] }): string[];
export interface PackReadme { kind: "package" | "own"; field: string; pack: string }
export function packReadmeOf(abs: string, o: { pkgRoot: string; agentDir?: string | null }): PackReadme | null;
export function packSkillsText(where: PackReadme, o: { pkgRoot: string; agentDir?: string | null; entries?: MapEntry[]; view?: string | null; missing?: ((e: MapEntry) => string) | null }): string;
export function ownReadmeOf(where: PackReadme, agentDir: string | null): { file: string; text: string } | null;
export function noPackLines(o: { pkgRoot: string; agentDir?: string | null; entries?: MapEntry[]; view?: string | null; missing?: ((e: MapEntry) => string) | null; max?: number }): string[];
