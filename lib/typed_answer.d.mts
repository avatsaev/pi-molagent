// Types of typed_answer.mjs, for the extension's TypeScript.
export const TOOL: string;
export const QUESTION_MAX: number;
export function typedAnswers(event: unknown): Array<{ question: string; answer: string }>;
export function typedAnswerNote(event: any): { content: Array<{ type: string; text?: string; [k: string]: unknown }>; structuredContent?: unknown } | undefined;
