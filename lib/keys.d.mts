// Types of keys.mjs, for the extension's TypeScript.
export const UNSAFE_SEGMENTS: string[];
export function unsafeKey(key: string): string | null;
export function assertSafeKey(key: string): void;
export function keySegments(key: string): string[] | null;
