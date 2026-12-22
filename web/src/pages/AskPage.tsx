import { Link } from "react-router";
import { useAuth } from "../auth";
import { statusWords } from "../runStatus";
import AnswerCard from "../AnswerCard";
import { useAsk } from "../AskState";
import QuestionBox from "../QuestionBox";
import { usePageTitle } from "../usePageTitle";

export default function AskPage() {
  usePageTitle("Ask a question");
  const { user } = useAuth();
  const { pending, result, failure, reset } = useAsk();
  const asked = pending || result !== null || failure !== null;

  // The hero box returns on the next render, so focus waits a tick.
  function askAnother() {
    reset();
    setTimeout(
      () => document.querySelector<HTMLElement>(".qbox-hero textarea")?.focus(),
      0,
    );
  }

  return (
    <main id="content">
      <h1>Ask a question</h1>
      <p>
        Hi! I answer questions about two Alberta Energy Regulator directives:
        017, measurement requirements for oil and gas, and 060, flaring,
        incinerating and venting. I answer in English only and show the text I
        used. When I find an answer, I quote the directive and check each quote
        against its text. If an answer still looks doubtful, a person reviews it
        before you see it.
      </p>
      {!asked && <QuestionBox variant="hero" />}
      {pending && <p role="status">Asking…</p>}
      {failure && (
        <p role="alert">
          {failure.message}
          {failure.runId !== undefined && (
            <>
              {" "}
              <Link to={`/runs/${failure.runId}`}>View the run</Link>
            </>
          )}
        </p>
      )}
      {result && !("answer" in result) && (
        <p>
          {statusWords(result.status, user?.role ?? "customer")}{" "}
          <Link to={`/runs/${result.run_id}`}>View the run</Link>
        </p>
      )}
      {result && "answer" in result && (
        <AnswerCard
          answer={result.answer}
          answerable={result.answerable}
          citations={result.citations}
          cost={result.cost}
        />
      )}
      {!pending && (result || failure) && (
        <p>
          <button className="btn btn-quiet" type="button" onClick={askAnother}>
            Ask another question
          </button>
        </p>
      )}
    </main>
  );
}
