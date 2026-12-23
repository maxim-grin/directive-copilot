import { LONG_LEAD, splitAnswer } from "./splitAnswer";

/**
 * Shows an answer as text: its first sentence emphasised, the rest below it.
 * An answer with no sentence end is shown whole and plain.
 */
export default function AnswerText({ answer }: { answer: string }) {
  const parts = splitAnswer(answer);
  if (parts === null) return <p style={{ whiteSpace: "pre-wrap" }}>{answer}</p>;
  const { lead, rest } = parts;
  return (
    <>
      <p
        className={lead.length > LONG_LEAD ? "lead lead-long" : "lead"}
        style={{ whiteSpace: "pre-wrap" }}
      >
        {lead}
      </p>
      {rest !== "" && <p style={{ whiteSpace: "pre-wrap" }}>{rest}</p>}
    </>
  );
}
