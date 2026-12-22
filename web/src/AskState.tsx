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
  /** Clears the question, result and failure. */
  reset(): void;
  /** Which box should take focus when it mounts; null on a plain page load. */
  focus: "hero" | "compact" | null;
  clearFocus(): void;
};

const AskContext = createContext<AskStateValue | null>(null);

function Provider({ children }: { children: ReactNode }) {
  const [question, setQuestion] = useState("");
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<AskResult | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [asked, setAsked] = useState("");
  // Asking swaps the hero box for the header one, so focus must follow it.
  const [focus, setFocus] = useState<"hero" | "compact" | null>(null);
  const clearFocus = useCallback(() => setFocus(null), []);

  const ask = useCallback(() => {
    const text = question.trim();
    if (pending || text.length < MIN_QUESTION) return;
    setPending(true);
    setAsked(text);
    setFocus("compact");
    setResult(null);
    setFailure(null);
    postAsk(text)
      .then(setResult)
      .catch((err: unknown) => setFailure(failureOf(err)))
      .finally(() => setPending(false));
  }, [question, pending]);

  const reset = useCallback(() => {
    setQuestion("");
    setResult(null);
    setFailure(null);
    setFocus("hero");
  }, []);

  const value = useMemo(
    () => ({
      question,
      setQuestion,
      pending,
      result,
      failure,
      asked,
      ask,
      reset,
      focus,
      clearFocus,
    }),
    [question, pending, result, failure, asked, ask, reset, focus, clearFocus],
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
