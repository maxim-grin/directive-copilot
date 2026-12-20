import { splitAnswer } from "./splitAnswer";

/**
 * Shows an answer as text, its short first paragraph emphasised when details follow.
 * An answer without a blank line is shown whole and plain.
 */
export default function AnswerText({ answer }: { answer: string }) {
  const { lead, rest } = splitAnswer(answer);
  if (rest === null) return <p style={{ whiteSpace: "pre-wrap" }}>{answer}</p>;
  return (
    <>
      <p className="lead" style={{ whiteSpace: "pre-wrap" }}>
        {lead}
      </p>
      <p style={{ whiteSpace: "pre-wrap" }}>{rest}</p>
    </>
  );
}
