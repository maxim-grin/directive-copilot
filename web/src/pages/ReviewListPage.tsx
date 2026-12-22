import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { listReviews, type ReviewSummary } from "../api/client";
import { bump } from "../counter";
import { usePageTitle } from "../usePageTitle";

function age(iso: string): string {
  const mins = Math.max(0, Math.floor((Date.now() - Date.parse(iso)) / 60000));
  if (mins < 60) return `${mins} min`;
  if (mins < 60 * 24) return `${Math.floor(mins / 60)} h`;
  return `${Math.floor(mins / 1440)} d`;
}

const flag = (v: boolean | null) =>
  v === null ? "no verdict" : v ? "yes" : "no";

export default function ReviewListPage() {
  usePageTitle("Review queue");
  const [items, setItems] = useState<ReviewSummary[] | null>(null);
  const [total, setTotal] = useState(0);
  const [next, setNext] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  // Bumped by the first-load effect and its cleanup so a load-more response
  // from before a retry or unmount is dropped.
  const generation = useRef(0);
  // Set synchronously: a fast double click fires twice before React re-renders
  // and would append the same cursor's page twice.
  const inFlight = useRef(false);

  useEffect(() => {
    // StrictMode runs effects twice in development; ignore the stale result.
    let current = true;
    bump(generation);
    listReviews()
      .then((page) => {
        if (!current) return;
        setItems(page.items);
        setTotal(page.total);
        setNext(page.next_cursor);
        setLoading(false);
      })
      .catch(() => {
        if (!current) return;
        setError("Request failed");
        setLoading(false);
      });
    return () => {
      current = false;
      bump(generation);
    };
  }, [attempt]);

  function retryFirst() {
    setError(null);
    setLoading(true);
    setAttempt((n) => n + 1);
  }

  // The button is disabled while loading, so one load-more is in flight at a time.
  function loadMore() {
    if (next === null || inFlight.current) return;
    inFlight.current = true;
    const mine = generation.current;
    setError(null);
    setLoading(true);
    listReviews(next)
      .then((page) => {
        if (mine !== generation.current) return;
        // Dedupe: an item can't appear twice, so keys stay unique.
        setItems((prev) => {
          const seen = new Set((prev ?? []).map((r) => r.run_id));
          return [
            ...(prev ?? []),
            ...page.items.filter((r) => !seen.has(r.run_id)),
          ];
        });
        setTotal(page.total);
        setNext(page.next_cursor);
        setLoading(false);
      })
      .catch(() => {
        if (mine !== generation.current) return;
        setError("Request failed");
        setLoading(false);
      })
      .finally(() => {
        inFlight.current = false;
      });
  }

  return (
    <main id="content">
      <h1>Review queue</h1>
      {items !== null && <p role="status">{total} waiting</p>}
      {items === null && error && (
        <>
          <p role="alert">{error}</p>
          <button className="btn btn-quiet" type="button" onClick={retryFirst}>
            Retry
          </button>
        </>
      )}
      {items === null && loading && <p role="status">Loading…</p>}
      {items !== null && items.length === 0 && <p>Nothing to review yet</p>}
      {items !== null && items.length > 0 && (
        <ul className="review-list">
          {items.map((r) => (
            <li key={r.run_id}>
              <p>
                <Link to={`/review/${r.run_id}`}>{r.question}</Link>
              </p>
              <p>
                Waiting {age(r.created_at)}. Confidence{" "}
                {Math.round(r.grade.confidence * 100)}%. Supported:{" "}
                {flag(r.grade.supported)}. On topic: {flag(r.grade.on_topic)}.
                Checks ok: {flag(r.grade.checks_ok)}. Citations:{" "}
                {r.citation_count}.
              </p>
              <p>{r.excerpt}</p>
            </li>
          ))}
        </ul>
      )}
      {items !== null && error && <p role="alert">{error}</p>}
      {items !== null && (next !== null || error) && (
        <button
          className="btn btn-quiet"
          type="button"
          disabled={loading}
          onClick={loadMore}
        >
          {error ? "Retry" : "Load more"}
        </button>
      )}
    </main>
  );
}
