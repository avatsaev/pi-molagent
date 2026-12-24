// Types of keys.mjs, for the extension's TypeScript.
export const UNSAFE_SEGMENTS: string[];
export function unsafeKey(key: string): string | null;
export function assertSafeKey(key: string): void;
export function keySegments(key: string): string[] | null;
export const SITE_SECTIONS: string[];
export function isSiteKey(key: string): boolean;
export function siteFileOf(configFile: string): string;
export function fileOfKey(key: string, configFile: string): string;
export const RETIRED_KEYS: string[];
export function dropRetiredKeys<T extends Record<string, unknown>>(config: T): T;
