import { useId, useRef, useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router";
import { EXAMPLES } from "./examples";
import { MAX_QUESTION, MIN_QUESTION, useAsk } from "./AskState";

/** The pill question box; "compact" lives in the header, "hero" on the ask page. */
export default function QuestionBox({
  variant,
}: {
  variant: "hero" | "compact";
}) {
  const { question, setQuestion, pending, ask } = useAsk();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const id = useId();
  const textarea = useRef<HTMLTextAreaElement>(null);
  // Lazy init: one pick per page load, stable across re-renders.
  const [example] = useState(
    () => EXAMPLES[Math.floor(Math.random() * EXAMPLES.length)],
  );
  const length = question.trim().length;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (pending || length < MIN_QUESTION) return;
    ask();
    // Asking from a run page shows its result on the ask page.
    if (pathname !== "/") navigate("/");
  }

  return (
    <form className={`qbox qbox-${variant}`} onSubmit={submit}>
      <label
        htmlFor={id}
        className={variant === "compact" ? "visually-hidden" : undefined}
      >
        Question
      </label>
      <div className="qbox-pill">
        <textarea
          id={id}
          ref={textarea}
          maxLength={MAX_QUESTION}
          rows={1}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            // isComposing: Enter confirms an IME candidate, not a send.
            if (
              e.key === "Enter" &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing
            ) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <button
          className="qbox-ask"
          type="submit"
          disabled={pending || length < MIN_QUESTION}
        >
          Ask
        </button>
      </div>
      <small className="qbox-count">
        {length}/{MAX_QUESTION} characters, at least {MIN_QUESTION}
      </small>
      {variant === "hero" && (
        <p className="qbox-example">
          Try:{" "}
          <button
            className="btn btn-quiet"
            type="button"
            onClick={() => {
              setQuestion(example);
              textarea.current?.focus();
            }}
          >
            {example}
          </button>
        </p>
      )}
    </form>
  );
}
