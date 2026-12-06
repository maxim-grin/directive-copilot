import type { Citation, Cost } from "./api/client";
import { formatCost } from "./runStatus";

type Props = {
  answer: string;
  answerable: boolean;
  citations: Citation[];
  cost: Cost;
};

/** Shows an answer and its citations. Everything is text, so model output cannot inject markup. */
export default function AnswerCard({
  answer,
  answerable,
  citations,
  cost,
}: Props) {
  return (
    <section>
      <h2>
        {answerable
          ? "Answer"
          : "Sorry, I couldn't find that in the directives"}
      </h2>
      <p style={{ whiteSpace: "pre-wrap" }}>{answer}</p>
      {!answerable && (
        <p>
          I can help with measurement (Directive 017) and flaring, incinerating
          and venting (Directive 060).
        </p>
      )}
      {citations.length > 0 && (
        <>
          <h3>Citations</h3>
          <p>citations not yet checked</p>
          <ul>
            {citations.map((c, i) => (
              <li key={i}>
                <blockquote style={{ whiteSpace: "pre-wrap" }}>
                  {c.quote}
                </blockquote>
                <p>
                  {c.directive === null
                    ? "Source not among the retrieved text"
                    : `Directive ${c.directive}, section ${c.section ?? "unknown"}, edition ${c.edition ?? "unknown"}`}
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
      <p>
        {cost.input_tokens} input tokens, {cost.output_tokens} output tokens,{" "}
        {formatCost(cost.usd)}
      </p>
    </section>
  );
}
