import { useEffect, useState } from "react";
import { fetchReadiness, type Readiness } from "./api/client";

type Status = "checking" | Readiness["status"];

const LABELS: Record<Status, string> = {
  checking: "Checking…",
  ready: "Ready",
  unavailable: "Unavailable",
};

export default function App() {
  const [status, setStatus] = useState<Status>("checking");

  useEffect(() => {
    // StrictMode runs effects twice in development; ignore the stale result.
    let current = true;
    fetchReadiness().then((next) => {
      if (current) setStatus(next);
    });
    return () => {
      current = false;
    };
  }, []);

  return (
    <>
      <main>
        <h1>Directive Copilot</h1>
        <p role="status">{LABELS[status]}</p>
      </main>
      <footer>
        Demo only; not legal or regulatory advice. Always consult the current
        directive on aer.ca.
      </footer>
    </>
  );
}
