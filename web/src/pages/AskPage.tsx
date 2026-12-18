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

// Reworded from eval cases; the meaning of each is checked against the directives.
const EXAMPLES = [
  "There's a flare near our house that keeps putting out thick black smoke. Is that allowed?",
  "How often must the inside parts of a gas meter be inspected?",
  "Our gas battery flares about 800 m3 a day on average. Do we need a flare meter?",
  "What opacity limit applies to black smoke from nonroutine or emergency flaring?",
  "What's the minimum heating value for gas sent to a flare?",
  "What's the maximum uncertainty allowed for the monthly volume of a 5 m3/d light oil well in a proration battery?",
];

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
  // Lazy init: one pick per page load, stable across re-renders.
  const [example] = useState(
    () => EXAMPLES[Math.floor(Math.random() * EXAMPLES.length)],
  );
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
        used. When I find an answer, I quote the directive and check each quote
        against its text. If an answer still looks doubtful, a person reviews it
        before you see it.
      </p>
      <p>
        Try:{" "}
        <button
          className="btn btn-quiet"
          type="button"
          onClick={() => {
            setQuestion(example);
            textarea.current?.focus();
          }}
        >
          {example}
        </button>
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
