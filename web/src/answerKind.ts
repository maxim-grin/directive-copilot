/** Opening of the app's fixed off-topic reply; a Python test pins it to copilot.graph. */
export const OFF_TOPIC_PREFIX = "Sorry, I can't help with that.";

export type AnswerKind = "answer" | "not-found" | "off-topic";

const straight = (s: string) => s.replace(/\u2019/g, "'");

/** No field tells the two refusals apart, so the off-topic reply is told by its opening. */
export function answerKind(answer: string, answerable: boolean): AnswerKind {
  if (answerable) return "answer";
  return straight(answer.trimStart()).startsWith(OFF_TOPIC_PREFIX)
    ? "off-topic"
    : "not-found";
}

/** The example question quoted in an off-topic reply: the last pair of quotes, or null. */
export function offTopicExample(answer: string): string | null {
  for (const re of [/\u201c([^\u201d]+)\u201d/g, /"([^"]+)"/g]) {
    const last = [...answer.matchAll(re)].at(-1);
    if (last?.[1]) return last[1];
  }
  return null;
}
