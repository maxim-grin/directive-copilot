import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { ApiError, ask as postAsk, type AskResult } from "./api/client";
import { useAuth } from "./auth";

// Same limits as AskIn in copilot/routes/runs.py.
export const MIN_QUESTION = 10;
export const MAX_QUESTION = 500;

export type Failure = { message: string; runId?: number };

function failureOf(err: unknown): Failure {
  if (err instanceof ApiError && err.status === 429) {
    return { message: "Hourly limit reached. Try again later" };
  }
  if (err instanceof ApiError && err.status === 502) {
    return {
      message: "Something went wrong on our side. Please try again.",
      runId: err.runId,
    };
  }
  // Other statuses carry a string detail too, but only the 422's is written for users.
  if (err instanceof ApiError && err.status === 422 && err.detail) {
    return { message: err.detail };
  }
  return { message: "Request failed" };
}

type AskStateValue = {
  question: string;
  setQuestion(q: string): void;
  pending: boolean;
  result: AskResult | null;
  failure: Failure | null;
  /** The question behind `result`; the box may have been edited since. */
  asked: string;
  /** Posts the trimmed question; does nothing while pending or under the minimum. */
  ask(): void;
  /** Set after a failed ask, so the box takes focus with the text kept; null otherwise. */
  focus: "compact" | null;
  clearFocus(): void;
  /** Asks the header box to take focus, as "Ask this again" does after filling it. */
  focusBox(): void;
};

const AskContext = createContext<AskStateValue | null>(null);

function Provider({ children }: { children: ReactNode }) {
  const [question, setQuestion] = useState("");
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<AskResult | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [asked, setAsked] = useState("");
  // Asking swaps the hero box for the header one, so a failure must refocus it.
  const [focus, setFocus] = useState<"compact" | null>(null);
  const clearFocus = useCallback(() => setFocus(null), []);
  const focusBox = useCallback(() => setFocus("compact"), []);

  const ask = useCallback(() => {
    const text = question.trim();
    if (pending || text.length < MIN_QUESTION) return;
    setPending(true);
    setAsked(text);
    setResult(null);
    setFailure(null);
    postAsk(text)
      .then((r) => {
        setResult(r);
        // Answered or held: the box empties unless the user has typed something new.
        setQuestion((q) => (q.trim() === text ? "" : q));
      })
      .catch((err: unknown) => {
        setFailure(failureOf(err));
        setFocus("compact");
      })
      .finally(() => setPending(false));
  }, [question, pending]);

  const value = useMemo(
    () => ({
      question,
      setQuestion,
      pending,
      result,
      failure,
      asked,
      ask,
      focus,
      clearFocus,
      focusBox,
    }),
    [
      question,
      pending,
      result,
      failure,
      asked,
      ask,
      focus,
      clearFocus,
      focusBox,
    ],
  );
  return <AskContext value={value}>{children}</AskContext>;
}

/** Keyed by user, so one person's question and answer never reach the next login. */
export function AskProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  return <Provider key={user?.username ?? ""}>{children}</Provider>;
}

export function useAsk(): AskStateValue {
  const ctx = useContext(AskContext);
  if (!ctx) throw new Error("useAsk needs an AskProvider");
  return ctx;
}
