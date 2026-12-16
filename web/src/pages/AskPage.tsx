import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { ApiError, ask, type AskResult } from "../api/client";
import { useAuth } from "../auth";
import { statusWords } from "../runStatus";
import AnswerCard from "../AnswerCard";
import { usePageTitle } from "../usePageTitle";

// Same limits as AskIn in copilot/routes/runs.py.
const MIN_QUESTION = 10;
const MAX_QUESTION = 500;

type Failure = { message: string; runId?: number };

function failureOf(err: unknown): Failure {
  if (err instanceof ApiError && err.status === 429) {
    return { message: "Hourly limit reached. Try again later" };
  }
  if (err instanceof ApiError && err.status === 502) {
    return {
      message: "Something went wrong on our side. Please try again.",
      runId: err.runId,
    };
  }
  // Other statuses carry a string detail too, but only the 422's is written for users.
  if (err instanceof ApiError && err.status === 422 && err.detail) {
    return { message: err.detail };
  }
  return { message: "Request failed" };
}

export default function AskPage() {
  usePageTitle("Ask a question");
  const { user } = useAuth();
  const [question, setQuestion] = useState("");
  const valid = question.trim().length >= MIN_QUESTION;
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<AskResult | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  // A reply that arrives after unmount must not touch state.
  const mounted = useRef(false);
  const textarea = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const text = question.trim();
    if (pending || text.length < MIN_QUESTION) return;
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

  // The button unmounts on click, so focus has to be moved or it falls to the body.
  function askAnother() {
    setQuestion("");
    setResult(null);
    setFailure(null);
    textarea.current?.focus();
  }

  return (
    <main id="content">
      <h1>Ask a question</h1>
      <p>
        Hi! I answer questions about two Alberta Energy Regulator directives:
        017, measurement requirements for oil and gas, and 060, flaring,
        incinerating and venting. I answer in English only and show the text I
        used. Citations are not checked yet.
      </p>
      <p>
        Try: "How long may a gas well test flare before a permit is needed?"
      </p>
      <form onSubmit={submit}>
        <p>
          <label htmlFor="question">Question</label>
        </p>
        <textarea
          id="question"
          ref={textarea}
          maxLength={MAX_QUESTION}
          rows={4}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          style={{ width: "100%" }}
        />
        <p>
          <button
            className="btn btn-primary"
            type="submit"
            disabled={pending || !valid}
          >
            Ask
          </button>{" "}
          <small>
            {question.trim().length}/{MAX_QUESTION} characters, at least{" "}
            {MIN_QUESTION}
          </small>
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
