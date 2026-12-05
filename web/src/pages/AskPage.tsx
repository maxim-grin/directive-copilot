import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { ApiError, ask, type AskResult } from "../api/client";
import AnswerCard from "../AnswerCard";

type Failure = { message: string; runId?: number };

function failureOf(err: unknown): Failure {
  if (err instanceof ApiError && err.status === 429) {
    return { message: "Hourly limit reached. Try again later" };
  }
  if (err instanceof ApiError && err.status === 502) {
    return {
      message: "The question could not be answered",
      runId: err.runId,
    };
  }
  return { message: "Request failed" };
}

export default function AskPage() {
  const [question, setQuestion] = useState("");
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<AskResult | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  // A reply that arrives after unmount must not touch state.
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const text = question.trim();
    if (pending || !text) return;
    setPending(true);
    setResult(null);
    setFailure(null);
    try {
      const out = await ask(text);
      if (mounted.current) setResult(out);
    } catch (err) {
      if (mounted.current) setFailure(failureOf(err));
    } finally {
      if (mounted.current) setPending(false);
    }
  }

  return (
    <main>
      <h1>Ask a question</h1>
      <form onSubmit={submit}>
        <p>
          <label htmlFor="question">Question</label>
        </p>
        <textarea
          id="question"
          maxLength={1000}
          rows={4}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          style={{ width: "100%" }}
        />
        <p>
          <button type="submit" disabled={pending || !question.trim()}>
            Ask
          </button>
        </p>
      </form>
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
      {result && (
        <AnswerCard
          answer={result.answer}
          answerable={result.answerable}
          citations={result.citations}
          cost={result.cost}
        />
      )}
    </main>
  );
}
