import { useEffect, useState } from "react";
import { Link } from "react-router";
import { listRuns, type RunSummary } from "../api/client";
import { useAuth } from "../auth";
import { formatCost, statusWords } from "../runStatus";
import { usePageTitle } from "../usePageTitle";

export default function QuestionsPage() {
  usePageTitle("Questions");
  const { user } = useAuth();
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // StrictMode runs effects twice in development; ignore the stale result.
    let current = true;
    listRuns()
      .then((next) => {
        if (current) setRuns(next);
      })
      .catch(() => {
        if (current) setError("Request failed");
      });
    return () => {
      current = false;
    };
  }, []);

  const admin = user?.role === "admin";

  return (
    <main id="content">
      <h1>{admin ? "Questions" : "My questions"}</h1>
      {error && <p role="alert">{error}</p>}
      {!error && runs === null && <p role="status">Loading…</p>}
      {runs !== null && runs.length === 0 && <p>No questions yet</p>}
      {runs !== null && runs.length > 0 && (
        <div
          className="table-wrapper"
          tabIndex={0}
          role="region"
          aria-labelledby="runs-caption"
        >
          <table>
            <caption id="runs-caption" className="visually-hidden">
              Questions
            </caption>
            <thead>
              <tr>
                {admin && <th scope="col">Asked by</th>}
                <th scope="col">Question</th>
                <th scope="col">Status</th>
                <th scope="col">Time</th>
                <th scope="col">Cost</th>
                <th scope="col">
                  <span className="visually-hidden">Open</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id}>
                  {admin && <td>{r.username}</td>}
                  <td>{r.question}</td>
                  <td>
                    {r.unseen && <strong>New </strong>}
                    {statusWords(r.status, user?.role ?? "customer")}
                  </td>
                  <td>{new Date(r.created_at).toLocaleString()}</td>
                  <td>{formatCost(r.cost_usd)}</td>
                  <td>
                    <Link to={`/runs/${r.id}`}>Open</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
