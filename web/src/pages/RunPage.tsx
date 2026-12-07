import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { ApiError, getRun, type Run } from "../api/client";
import AnswerCard from "../AnswerCard";
import { STATUS_WORDS } from "../runStatus";

// Tagged with the id it was fetched for, so a previous route's result is never shown.
// Statuses whose answer the asker may see.
const RELEASED: Run["status"][] = ["answered", "approved", "edited"];

type Loaded = { id: string; run?: Run; error?: string };

export default function RunPage() {
  const { id = "" } = useParams();
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    // StrictMode runs effects twice in development; a stale id's result is dropped.
    let current = true;
    getRun(Number(id))
      .then((run) => {
        if (current) setLoaded({ id, run });
      })
      .catch((err: unknown) => {
        if (!current) return;
        const notFound = err instanceof ApiError && err.status === 404;
        setLoaded({ id, error: notFound ? "Run not found" : "Request failed" });
      });
    return () => {
      current = false;
    };
  }, [id]);

  const shown = loaded?.id === id ? loaded : null;
  if (!shown) return <p role="status">Loading…</p>;
  if (shown.error) return <p role="alert">{shown.error}</p>;
  const run = shown.run;
  if (!run) return null;

  return (
    <main>
      <h1>{run.question}</h1>
      {RELEASED.includes(run.status) && run.answer !== null ? (
        <AnswerCard
          answer={run.answer}
          answerable={run.answerable ?? false}
          citations={run.citations}
          cost={run.cost}
        />
      ) : (
        <p>{STATUS_WORDS[run.status]}</p>
      )}
    </main>
  );
}
