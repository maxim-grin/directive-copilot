import { Link } from "react-router";
import { useAuth } from "../auth";
import { showsWaiting, statusWords } from "../runStatus";
import WaitingCard from "../WaitingCard";
import AnswerCard from "../AnswerCard";
import { useAsk } from "../AskState";
import { usePageTitle } from "../usePageTitle";

export default function AskPage() {
  usePageTitle("Ask a question");
  const { user } = useAuth();
  const { pending, result, failure, asked: askedText, reset } = useAsk();
  const role = user?.role ?? "customer";
  const asked = pending || result !== null || failure !== null;

  return (
    <main id="content">
      {asked ? (
        <h1 className="visually-hidden">Ask a question</h1>
      ) : (
        <p>
          I answer in English only and show the text I used. Each quote is
          checked against the directive, and a person reviews an answer that
          still looks doubtful before you see it.
        </p>
      )}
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
      {result && !("answer" in result) && showsWaiting(result.status, role) && (
        <WaitingCard />
      )}
      {result &&
        !("answer" in result) &&
        !showsWaiting(result.status, role) && (
          <p>
            {statusWords(result.status, role)}{" "}
            <Link to={`/runs/${result.run_id}`}>View the run</Link>
          </p>
        )}
      {result && "answer" in result && (
        <AnswerCard
          question={askedText}
          answer={result.answer}
          answerable={result.answerable}
          citations={result.citations}
          cost={result.cost}
        />
      )}
      {!pending && (result || failure) && (
        <p>
          <button className="btn btn-quiet" type="button" onClick={reset}>
            Ask another question
          </button>
        </p>
      )}
    </main>
  );
}
