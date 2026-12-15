import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  ApiError,
  decide,
  getReview,
  type DecisionBody,
  type ReviewCitation,
  type ReviewItem,
} from "../api/client";
import { bump } from "../counter";

const GONE = "Already resolved or expired";

/** Splits chunk text around the first occurrence of the quote; `hit` is null when it can't be marked. */
export function splitAtQuote(
  text: string,
  quote: string,
): { before: string; hit: string | null; after: string } {
  const at = quote === "" ? -1 : text.indexOf(quote);
  if (at < 0) return { before: text, hit: null, after: "" };
  return {
    before: text.slice(0, at),
    hit: quote,
    after: text.slice(at + quote.length),
  };
}

const flag = (v: boolean | null) =>
  v === null ? "not asked" : v ? "yes" : "no";

function ChunkText({ c }: { c: ReviewCitation }) {
  if (c.chunk_text === null) return <p>chunk text not recorded</p>;
  const { before, hit, after } = splitAtQuote(c.chunk_text, c.quote);
  return (
    <p style={{ whiteSpace: "pre-wrap" }}>
      {before}
      {hit !== null && <mark>{hit}</mark>}
      {after}
    </p>
  );
}

function CitationView({ c }: { c: ReviewCitation }) {
  return (
    <>
      <blockquote style={{ whiteSpace: "pre-wrap" }}>{c.quote}</blockquote>
      <p>{c.valid ? "quote checked" : "quote not found in the chunk"}</p>
      <p>
        {c.directive === null
          ? "Source not among the retrieved text"
          : `Directive ${c.directive}, section ${c.section ?? "unknown"}, edition ${c.edition ?? "unknown"}`}
      </p>
      {c.directive !== null && c.source_url?.startsWith("https://") && (
        <p>
          <a href={c.source_url} target="_blank" rel="noopener noreferrer">
            Open Directive {c.directive} (PDF)
          </a>
        </p>
      )}
      {c.directive !== null && c.section && (
        <p>In the PDF, search for section {c.section}</p>
      )}
      <ChunkText c={c} />
    </>
  );
}

type Load = ReviewItem | "gone" | "failed" | null;

function Detail({ id }: { id: number }) {
  const navigate = useNavigate();
  const [item, setItem] = useState<Load>(null);
  const [edited, setEdited] = useState("");
  const [note, setNote] = useState("");
  const [unticked, setUnticked] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [gone, setGone] = useState(false);
  // Synchronous: a fast double click fires twice before React re-renders.
  const inFlight = useRef(false);
  // Bumped on unmount so a decision response after leaving is dropped.
  const generation = useRef(0);

  useEffect(() => {
    // StrictMode runs effects twice in development; ignore the stale result.
    let current = true;
    getReview(id)
      .then((r) => {
        if (!current) return;
        setItem(r);
        setEdited(r.answer);
      })
      .catch((e) => {
        if (!current) return;
        setItem(e instanceof ApiError && e.status === 409 ? "gone" : "failed");
      });
    return () => {
      current = false;
      bump(generation);
    };
  }, [id]);

  if (item === null) return <p role="status">Loading…</p>;
  if (item === "failed") return <p role="alert">Request failed</p>;
  if (item === "gone" || gone) {
    return (
      <>
        <p role="alert">{GONE}</p>
        <Link to="/review">Back to the review queue</Link>
      </>
    );
  }

  const valid = item.citations.filter((c) => c.valid);
  const kept = valid.filter((c) => !unticked.has(c.index));

  function submit(body: DecisionBody) {
    if (inFlight.current) return;
    inFlight.current = true;
    const mine = generation.current;
    setBusy(true);
    setError(null);
    decide(id, body)
      .then(() => {
        if (mine === generation.current) navigate("/review");
      })
      .catch((e) => {
        if (mine !== generation.current) return;
        if (e instanceof ApiError && e.status === 409) setGone(true);
        else
          setError(
            e instanceof ApiError && e.status === 422 && e.detail
              ? e.detail
              : "Request failed",
          );
        setBusy(false);
      })
      .finally(() => {
        inFlight.current = false;
      });
  }

  const trimmed = note.trim();
  const withNote = (b: DecisionBody): DecisionBody =>
    trimmed ? { ...b, note: trimmed } : b;

  return (
    <>
      <p>
        <Link to="/review">Back to the review queue</Link>
      </p>
      <h1>{item.question}</h1>
      <p>
        Confidence {Math.round(item.grade.confidence * 100)}%. Supported:{" "}
        {flag(item.grade.supported)}. On topic: {flag(item.grade.on_topic)}.
        Checks ok: {item.grade.checks_ok ? "yes" : "no"}.
      </p>
      <h2>Draft answer</h2>
      <p style={{ whiteSpace: "pre-wrap" }}>{item.answer}</p>
      <h2>Citations</h2>
      {item.citations.length === 0 && <p>No citations</p>}
      <ul>
        {item.citations.map((c) => (
          <li key={c.index}>
            <CitationView c={c} />
          </li>
        ))}
      </ul>
      {valid.length === 0 && (
        <p>
          No citation in this draft was found in its retrieved text, so it can
          only be rejected.
        </p>
      )}
      <label>
        Note (internal, never shown to the asker)
        <br />
        <textarea value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      {valid.length > 0 && (
        <>
          <h2>Edit</h2>
          <label>
            Edited answer
            <br />
            <textarea
              rows={8}
              cols={60}
              value={edited}
              onChange={(e) => setEdited(e.target.value)}
            />
          </label>
          <p>
            The edited text is not re-checked. Keep only citations that support
            it.
          </p>
          {item.citations.map((c) => (
            <div key={c.index}>
              <label>
                <input
                  type="checkbox"
                  disabled={!c.valid}
                  checked={c.valid && !unticked.has(c.index)}
                  onChange={(e) =>
                    setUnticked((prev) => {
                      const s = new Set(prev);
                      if (e.target.checked) s.delete(c.index);
                      else s.add(c.index);
                      return s;
                    })
                  }
                />{" "}
                Keep citation {c.index + 1}
                {!c.valid && " (quote not found in the chunk)"}
              </label>
            </div>
          ))}
          {edited.trim() === "" && <p>The edited answer is empty.</p>}
          {kept.length === 0 && (
            <p>Keep at least one citation to edit, or reject instead.</p>
          )}
        </>
      )}
      {error && <p role="alert">{error}</p>}
      <p>
        {valid.length > 0 && (
          <button
            className="btn btn-primary"
            type="button"
            disabled={busy}
            onClick={() => submit(withNote({ decision: "approve" }))}
          >
            Approve
          </button>
        )}{" "}
        {valid.length > 0 && (
          <button
            className="btn"
            type="button"
            disabled={busy || kept.length === 0 || edited.trim() === ""}
            onClick={() =>
              submit(
                withNote({
                  decision: "edit",
                  edited_answer: edited,
                  keep: kept.map((c) => c.index),
                }),
              )
            }
          >
            Edit
          </button>
        )}{" "}
        <button
          className="btn btn-danger"
          type="button"
          disabled={busy}
          onClick={() => submit(withNote({ decision: "reject" }))}
        >
          Reject
        </button>
      </p>
    </>
  );
}

export default function ReviewDetailPage() {
  const { id = "" } = useParams();
  const n = Number(id);
  // Keyed by id, so a previous route's state and responses are never shown.
  return (
    <main>
      {Number.isInteger(n) && n > 0 ? (
        <Detail key={n} id={n} />
      ) : (
        <p role="alert">Request failed</p>
      )}
    </main>
  );
}
