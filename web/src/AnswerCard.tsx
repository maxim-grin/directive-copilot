import { Fragment, useState } from "react";
import type { Citation, Cost } from "./api/client";
import { answerKind, offTopicExample } from "./answerKind";
import AnswerText from "./AnswerText";
import { useAsk } from "./AskState";
import { exampleChips } from "./examples";
import { firstSentence } from "./firstSentence";
import { groupCitations } from "./groupCitations";
import { formatCost } from "./runStatus";
import { showWorried } from "./worried";

type Props = {
  answer: string;
  answerable: boolean;
  citations: Citation[];
  cost: Cost;
  /** Shown small above the answer; omitted where the page heading already is the question. */
  question?: string;
  /** The question the page already shows; kept out of "Try asking" but not shown again. */
  asked?: string;
};

function Quotes({ quotes }: { quotes: string[] }) {
  return quotes.map((quote, i) => (
    <blockquote key={i} style={{ whiteSpace: "pre-wrap" }}>
      {quote}
    </blockquote>
  ));
}

/** Shows an answer and its citations. Everything is text, so model output cannot inject markup. */
export default function AnswerCard({
  answer,
  answerable,
  citations,
  cost,
  question,
  asked,
}: Props) {
  const { question: boxText, setQuestion } = useAsk();
  // An open-by-default attribute cannot be media-queried, so the phone choice is made once here.
  const [open, setOpen] = useState(
    () => window.matchMedia("(min-width: 40.01rem)").matches,
  );
  const { directives, unsourced } = groupCitations(citations);
  const chips = exampleChips(boxText, question ?? asked);
  const kind = answerKind(answer, answerable);
  const refusal = firstSentence(answer);
  const example = kind === "off-topic" ? offTopicExample(answer) : null;

  return (
    <section className="answer-card">
      <h2 className="visually-hidden">Answer</h2>
      {question && <p className="answer-question">{question}</p>}
      {answerable && directives.length > 0 && (
        <p className="tag">
          {directives
            .map(
              (d) =>
                `Directive ${d.directive}` +
                d.sections
                  .filter((s) => s.section)
                  .map((s) => ` §${s.section}`)
                  .join(","),
            )
            .join(" · ")}
        </p>
      )}
      {kind === "answer" ? (
        <AnswerText answer={answer} />
      ) : (
        <>
          {refusal && <h3 className="lead">{refusal.head}</h3>}
          {(refusal ? refusal.body : answer) !== "" && (
            <p style={{ whiteSpace: "pre-wrap" }}>
              {refusal ? refusal.body : answer}
            </p>
          )}
        </>
      )}
      {example && (
        <button
          type="button"
          className="chip"
          onClick={() => setQuestion(example)}
        >
          {example}
        </button>
      )}
      {kind === "not-found" && (
        <details className="why-no-answer">
          <summary>Why no answer?</summary>
          <p>
            I only say what the directives&apos; own text supports. When nothing
            in them answers your question, I say so instead of guessing.
          </p>
        </details>
      )}
      {showWorried(citations) && (
        <aside className="worried" aria-label="Worried?">
          <strong>Worried?</strong> Outside business hours, call the AER&apos;s
          24-hour number: <a href="tel:+18002226514">1-800-222-6514</a>
        </aside>
      )}
      {citations.length > 0 && (
        <details
          className="exact-words"
          open={open}
          onToggle={(e) => setOpen(e.currentTarget.open)}
        >
          <summary>The exact words ({citations.length})</summary>
          {directives.map((d) => (
            <Fragment key={d.directive}>
              <h3>
                Directive {d.directive}, edition {d.edition ?? "unknown"}
                {d.url !== null && (
                  <>
                    {" "}
                    <a href={d.url} target="_blank" rel="noopener noreferrer">
                      PDF
                    </a>
                  </>
                )}
              </h3>
              {d.sections.map((s) => (
                <Fragment key={s.section}>
                  <p>
                    {s.section
                      ? `§${s.section}: search for section ${s.section} in the PDF`
                      : "Section unknown"}
                  </p>
                  <Quotes quotes={s.quotes} />
                </Fragment>
              ))}
            </Fragment>
          ))}
          {unsourced.length > 0 && (
            <>
              <h3>Source not among the retrieved text</h3>
              <Quotes quotes={unsourced} />
            </>
          )}
        </details>
      )}
      {kind === "answer" && chips.length > 0 && (
        <div className="try-asking">
          <h3>Try asking</h3>
          <ul>
            {chips.map((e) => (
              <li key={e}>
                <button
                  type="button"
                  className="chip"
                  onClick={() => setQuestion(e)}
                >
                  {e}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="cost">
        {cost.input_tokens} input tokens, {cost.output_tokens} output tokens,{" "}
        {formatCost(cost.usd)}
      </p>
    </section>
  );
}
