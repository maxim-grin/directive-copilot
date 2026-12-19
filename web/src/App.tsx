import { useEffect, useState } from "react";
import { Link, Navigate, Route, Routes } from "react-router";
import { fetchVersion } from "./api/client";
import { RequireRole, useAuth } from "./auth";
import ThemeSwitch from "./ThemeSwitch";
import NoticeBanner from "./NoticeBanner";
import AdminUsersPage from "./pages/AdminUsersPage";
import AskPage from "./pages/AskPage";
import LoginPage from "./pages/LoginPage";
import QuestionsPage from "./pages/QuestionsPage";
import ReviewDetailPage from "./pages/ReviewDetailPage";
import ReviewListPage from "./pages/ReviewListPage";
import RunPage from "./pages/RunPage";

// Shown quietly: a failed fetch leaves the footer without a version.
function Version() {
  const [version, setVersion] = useState<string>();
  useEffect(() => {
    fetchVersion()
      .then((live) => setVersion(live.version))
      .catch(() => {});
  }, []);
  return version ? <> v{version}</> : null;
}

function Home() {
  const { user } = useAuth();
  if (user?.role === "admin") return <Navigate to="/questions" replace />;
  if (user?.role === "reviewer") {
    return <ReviewListPage />;
  }
  return <AskPage />;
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
      <button className="btn btn-quiet" type="button" onClick={onClick}>
        Log out
      </button>
      {failed && <span role="alert"> Log out failed. Try again</span>}
    </>
  );
}

function Header() {
  const { user } = useAuth();
  return (
    <header>
      <a className="skip-link visually-hidden" href="#content">
        Skip to main content
      </a>
      {user && (
        <>
          <nav aria-label="Primary">
            <Link to="/">Home</Link>{" "}
            {user.role !== "reviewer" && <Link to="/questions">Questions</Link>}{" "}
            {user.role === "reviewer" && <Link to="/review">Review</Link>}{" "}
            {user.role === "admin" && <Link to="/admin/users">Users</Link>}{" "}
          </nav>
          <span>
            {user.username} ({user.role})
          </span>{" "}
          <LogoutButton />{" "}
        </>
      )}
      <ThemeSwitch />
    </header>
  );
}

const ANY: ("customer" | "reviewer" | "admin")[] = [
  "customer",
  "reviewer",
  "admin",
];

export default function App() {
  const { user } = useAuth();
  return (
    <>
      <Header />
      {user?.role === "customer" && <NoticeBanner />}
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
          path="/questions"
          element={
            <RequireRole roles={["customer", "admin"]}>
              <QuestionsPage />
            </RequireRole>
          }
        />
        <Route
          path="/runs/:id"
          element={
            <RequireRole roles={["customer", "admin"]}>
              <RunPage />
            </RequireRole>
          }
        />
        <Route
          path="/review"
          element={
            <RequireRole roles={["reviewer"]}>
              <ReviewListPage />
            </RequireRole>
          }
        />
        <Route
          path="/review/:id"
          element={
            <RequireRole roles={["reviewer"]}>
              <ReviewDetailPage />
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
        <Version />
      </footer>
    </>
  );
}
