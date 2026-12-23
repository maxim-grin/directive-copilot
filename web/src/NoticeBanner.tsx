import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { listUnseen, markSeen, type RunSummary } from "./api/client";
import { NOT_VERIFIED } from "./runStatus";

const answered = (r: RunSummary) =>
  r.status === "approved" || r.status === "edited";

/**
 * Lists unseen review outcomes for a customer. Every failure is swallowed: this is
 * a convenience, and the Questions list stays the source of truth.
 */
export default function NoticeBanner() {
  const { pathname } = useLocation();
  const [runs, setRuns] = useState<RunSummary[]>([]);
  // Ids dismissed this session, so a fetch in flight at Dismiss cannot bring them back.
  const dismissed = useRef(new Set<number>());

  useEffect(() => {
    // Ignore a result that arrives after a newer navigation.
    let current = true;
    listUnseen()
      .then((next) => {
        if (current) setRuns(next.filter((r) => !dismissed.current.has(r.id)));
      })
      .catch(() => {});
    return () => {
      current = false;
    };
  }, [pathname]);

  // The run being viewed marks itself seen; its notice would only repeat the page.
  const open = /^\/runs\/(\d+)$/.exec(pathname)?.[1];
  const shown = runs.filter((r) => String(r.id) !== open);
  if (shown.length === 0) return null;

  function dismiss() {
    shown.forEach((r) => dismissed.current.add(r.id));
    void Promise.allSettled(shown.map((r) => markSeen(r.id)));
    setRuns([]);
  }

  const item = (r: RunSummary) => (
    <>
      {answered(r) ? (
        <>Your question &quot;{r.question}&quot; has an answer.</>
      ) : (
        <>
          {NOT_VERIFIED} (&quot;{r.question}&quot;)
        </>
      )}{" "}
      <Link to={`/runs/${r.id}`}>
        {answered(r) ? "View answer" : "View question"}
      </Link>
    </>
  );

  return (
    <div className="notice" role="status">
      {shown.length === 1 ? (
        <p>{item(shown[0])}</p>
      ) : (
        <ul>
          {shown.map((r) => (
            <li key={r.id}>{item(r)}</li>
          ))}
        </ul>
      )}
      <button className="btn btn-quiet" type="button" onClick={dismiss}>
        Dismiss
      </button>
    </div>
  );
}
