import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router";
import { EXAMPLES } from "./examples";
import { MAX_QUESTION, MIN_QUESTION, useAsk } from "./AskState";

/** The pill question box; "compact" lives in the header, "hero" on the ask page. */
export default function QuestionBox({
  variant,
}: {
  variant: "hero" | "compact";
}) {
  const { question, setQuestion, pending, result, ask, focus, clearFocus } =
    useAsk();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const id = useId();
  const countId = `${id}-count`;
  const textarea = useRef<HTMLTextAreaElement>(null);
  const form = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (focus !== variant) return;
    textarea.current?.focus();
    clearFocus();
  }, [focus, variant, clearFocus]);

  // The phone's fixed box grows with its text; the page pads by its real height.
  useEffect(() => {
    const el = form.current;
    if (variant !== "compact" || !el) return;
    const root = document.documentElement;
    const observer = new ResizeObserver(() =>
      root.style.setProperty("--qbox-h", `${el.offsetHeight}px`),
    );
    observer.observe(el);
    return () => {
      observer.disconnect();
      root.style.removeProperty("--qbox-h");
    };
  }, [variant]);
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
    <form ref={form} className={`qbox qbox-${variant}`} onSubmit={submit}>
      <label htmlFor={id} className="visually-hidden">
        Question
      </label>
      <div className="qbox-pill">
        <textarea
          id={id}
          ref={textarea}
          aria-describedby={countId}
          maxLength={MAX_QUESTION}
          rows={1}
          placeholder={result ? "Ask another question" : undefined}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            // isComposing and keyCode 229: Enter confirms an IME candidate (Safari reports only 229), not a send.
            if (
              e.key === "Enter" &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing &&
              e.keyCode !== 229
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
      <small id={countId} className="qbox-count">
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
