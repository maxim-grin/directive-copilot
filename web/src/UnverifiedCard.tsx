import { useAsk } from "./AskState";

/** Shown to a customer for a rejected or expired run; the reviewer's reason is never shown. */
export default function UnverifiedCard({ question }: { question: string }) {
  const { setQuestion, focusBox } = useAsk();
  return (
    <section className="answer-card waiting-card">
      <h2 className="lead">We couldn&apos;t verify an answer</h2>
      <p>
        Our checks weren&apos;t sure about the answer, so we didn&apos;t show
        it. You can ask again, maybe with a bit more detail, or check the
        directive on aer.ca.
      </p>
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
