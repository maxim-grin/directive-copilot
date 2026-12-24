import { useAsk } from "./AskState";
import { AER_DIRECTIVES } from "./links";

/**
 * Shown to a customer for a run with no answer: "unverified" for a rejected or expired
 * run (the reviewer's reason is never shown), "failed" for one that broke.
 */
export default function NoAnswerCard({
  question,
  kind,
}: {
  question: string;
  kind: "unverified" | "failed";
}) {
  const { setQuestion, focusBox } = useAsk();
  return (
    <section className="answer-card waiting-card">
      {kind === "unverified" ? (
        <>
          <h2 className="lead">We couldn&apos;t verify an answer</h2>
          <p>
            Our checks weren&apos;t sure about the answer, so we didn&apos;t
            show it. You can ask again, maybe with a bit more detail, or check
            the directive on{" "}
            <a href={AER_DIRECTIVES} target="_blank" rel="noopener noreferrer">
              aer.ca
            </a>
            .
          </p>
        </>
      ) : (
        <>
          <h2 className="lead">Something went wrong</h2>
          <p>We couldn&apos;t finish this answer. Please ask again.</p>
        </>
      )}
      {/* Fills the box only: each ask costs money, so the person sends it. */}
      <button
        className="btn btn-primary"
        type="button"
        onClick={() => {
          setQuestion(question);
          focusBox();
        }}
      >
        Ask this again
      </button>
    </section>
  );
}
