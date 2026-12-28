import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { ApiError, getRun, markSeen, type Run } from "../api/client";
import { useAuth } from "../auth";
import AnswerCard from "../AnswerCard";
import NoAnswerCard from "../NoAnswerCard";
import WaitingCard from "../WaitingCard";
import {
  showsFailed,
  showsUnverified,
  showsWaiting,
  statusWords,
} from "../runStatus";
import { canSeeSections } from "../sections";
import { usePageTitle } from "../usePageTitle";

// Tagged with the id it was fetched for, so a previous route's result is never shown.
// Statuses whose answer the asker may see.
const RELEASED: Run["status"][] = ["answered", "approved", "edited"];

// Statuses a review or the sweep settled; opening one clears its notice.
const OUTCOMES: Run["status"][] = ["approved", "edited", "rejected", "expired"];

type Loaded = { id: string; run?: Run; error?: string };

export default function RunPage() {
  usePageTitle("Answer");
  const { id = "" } = useParams();
  const { user } = useAuth();
  const role = user?.role ?? "customer";
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    // StrictMode runs effects twice in development; a stale id's result is dropped.
    let current = true;
    getRun(Number(id))
      .then((run) => {
        if (!current) return;
        setLoaded({ id, run });
        // Idempotent, so StrictMode's second effect is harmless; the banner is only
        // a convenience, so a failed mark is dropped.
        if (role === "customer" && OUTCOMES.includes(run.status)) {
          markSeen(run.id).catch(() => {});
        }
      })
      .catch((err: unknown) => {
        if (!current) return;
        const notFound = err instanceof ApiError && err.status === 404;
        setLoaded({ id, error: notFound ? "Run not found" : "Request failed" });
      });
    return () => {
      current = false;
    };
  }, [id, role]);

  const shown = loaded?.id === id ? loaded : null;
  if (!shown) return <p>Loading…</p>;
  if (shown.error) return <p role="alert">{shown.error}</p>;
  const run = shown.run;
  if (!run) return null;

  return (
    <main id="content">
      <h1>{run.question}</h1>
      {RELEASED.includes(run.status) && run.answer !== null ? (
        <AnswerCard
          answer={run.answer}
          answerable={run.answerable ?? false}
          citations={run.citations}
          cost={run.cost}
          asked={run.question}
        />
      ) : showsWaiting(run.status, role) ? (
        <WaitingCard />
      ) : showsUnverified(run.status, role) ? (
        <NoAnswerCard question={run.question} kind="unverified" />
      ) : showsFailed(run.status, role) ? (
        <NoAnswerCard question={run.question} kind="failed" />
      ) : (
        <p>{statusWords(run.status, role)}</p>
      )}
      {canSeeSections(role) && run.sections && run.sections.length > 0 && (
        <section aria-labelledby="sections-heading">
          <h2 id="sections-heading">Sections found</h2>
          <ol>
            {run.sections.map((s, i) => (
              <li key={i}>
                Directive {s.directive}, {s.section}
              </li>
            ))}
          </ol>
        </section>
      )}
    </main>
  );
}
