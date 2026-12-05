import { useEffect, useState } from "react";
import { Link, Route, Routes } from "react-router";
import { fetchReadiness, type Readiness } from "./api/client";
import { RequireRole, useAuth } from "./auth";
import AdminUsersPage from "./pages/AdminUsersPage";
import LoginPage from "./pages/LoginPage";

type Status = "checking" | Readiness["status"];

const LABELS: Record<Status, string> = {
  checking: "Checking…",
  ready: "Ready",
  unavailable: "Unavailable",
};

function Home() {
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
    <main>
      <h1>Directive Copilot</h1>
      <p role="status">{LABELS[status]}</p>
    </main>
  );
}

// Its own component so a failure message is dropped when the user is cleared.
function LogoutButton() {
  const { logout } = useAuth();
  const [failed, setFailed] = useState(false);

  function onClick() {
    setFailed(false);
    logout().catch(() => setFailed(true));
  }

  return (
    <>
      <button type="button" onClick={onClick}>
        Log out
      </button>
      {failed && <span role="alert"> Log out failed. Try again</span>}
    </>
  );
}

function Header() {
  const { user } = useAuth();
  if (!user) return null;
  return (
    <header>
      <Link to="/">Home</Link>{" "}
      {user.role === "admin" && <Link to="/admin/users">Users</Link>}{" "}
      <span>
        {user.username} ({user.role})
      </span>{" "}
      <LogoutButton />
    </header>
  );
}

const ANY: ("customer" | "reviewer" | "admin")[] = [
  "customer",
  "reviewer",
  "admin",
];

export default function App() {
  return (
    <>
      <Header />
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route
          path="/"
          element={
            <RequireRole roles={ANY}>
              <Home />
            </RequireRole>
          }
        />
        <Route
          path="/admin/users"
          element={
            <RequireRole roles={["admin"]}>
              <AdminUsersPage />
            </RequireRole>
          }
        />
      </Routes>
      <footer>
        Demo only; not legal or regulatory advice. Always consult the current
        directive on aer.ca.
      </footer>
    </>
  );
}
