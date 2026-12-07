import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router";
import { listUnseen, markSeen, type RunSummary } from "./api/client";
import { NOT_VERIFIED } from "./runStatus";

/**
 * Lists unseen review outcomes for a customer. Every failure is swallowed: this is
 * a convenience, and the Questions list stays the source of truth.
 */
export default function NoticeBanner() {
  const { pathname } = useLocation();
  const [runs, setRuns] = useState<RunSummary[]>([]);

  useEffect(() => {
    // Ignore a result that arrives after a newer navigation.
    let current = true;
    listUnseen()
      .then((next) => {
        if (current) setRuns(next);
      })
      .catch(() => {});
    return () => {
      current = false;
    };
  }, [pathname]);

  if (runs.length === 0) return null;

  function dismiss() {
    void Promise.allSettled(runs.map((r) => markSeen(r.id)));
    setRuns([]);
  }

  return (
    <div role="status">
      <ul>
        {runs.map((r) => (
          <li key={r.id}>
            {r.status === "approved" || r.status === "edited" ? (
              <>Your question &quot;{r.question}&quot; has an answer.</>
            ) : (
              <>
                {NOT_VERIFIED} (&quot;{r.question}&quot;)
              </>
            )}{" "}
            <Link to={`/runs/${r.id}`}>View</Link>
          </li>
        ))}
      </ul>
      <button type="button" onClick={dismiss}>
        Dismiss
      </button>
    </div>
  );
}
