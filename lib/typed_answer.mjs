// typed_answer.mjs — the answers the user typed to a question of ask_user_question, and the note the result gets for them.
// Plain Node (ESM, no imports): the extension's tool_result hook and the tests use it.
//
// The tool's result names each answer in details.answers: [{ question, kind: "option" | "custom", answer }]. A typed
// answer is one of kind custom (pi-studio shows it as "something else"; molagent's own tool as "(typed)").

/** The tool whose results are read. */
export const TOOL = "ask_user_question";
/** The most characters of a question in the note. */
export const QUESTION_MAX = 160;

/** The typed answers of a tool result of ask_user_question: [{ question, answer }]; [] for any other result. */
export function typedAnswers(event) {
  if (event?.toolName !== TOOL) return [];
  const details = event.details;
  if (!details || typeof details !== "object" || details.cancelled || !Array.isArray(details.answers)) return [];
  return details.answers
    .filter(a => a && a.kind === "custom" && typeof a.answer === "string" && a.answer.trim() !== "")
    .map(a => ({ question: String(a.question ?? ""), answer: a.answer.trim() }));
}

/** A question as the note names it: one line of at most QUESTION_MAX characters. */
function cut(question) {
  const q = question.replace(/\s+/g, " ").trim();
  return q.length > QUESTION_MAX ? `${q.slice(0, QUESTION_MAX - 1)}…` : q;
}

/** The patch of the result: its content and one note per typed answer; undefined when there is none. */
export function typedAnswerNote(event) {
  const typed = typedAnswers(event);
  if (!typed.length) return undefined;
  const text = typed.map(t => `[molagent] The user typed an answer of their own to "${cut(t.question)}". When it only gives another ` +
    "value (a path, a name, a number), go on. When it shows that what you proposed, or how you asked, did not fit: log it " +
    "now with skill-feedback (under the skill whose text led there, else under rules), then go on.").join("\n");
  // pi drops structuredContent when a handler replaces content without it: pass the tool's own along
  const patch = { content: [...(event.content ?? []), { type: "text", text }] };
  return event.structuredContent === undefined ? patch : { ...patch, structuredContent: event.structuredContent };
}
