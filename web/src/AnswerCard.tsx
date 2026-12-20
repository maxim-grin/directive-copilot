import AnswerText from "./AnswerText";
import { Fragment } from "react";
import type { Citation, Cost } from "./api/client";
import { groupCitations } from "./groupCitations";
import { formatCost } from "./runStatus";

type Props = {
  answer: string;
  answerable: boolean;
  citations: Citation[];
  cost: Cost;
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
}: Props) {
  const { directives, unsourced } = groupCitations(citations);
  return (
    <section>
      <h2>
        {answerable
          ? "Answer"
          : "Sorry, I couldn't find that in the directives"}
      </h2>
      <AnswerText answer={answer} />
      {!answerable && (
        <p>
          I can help with measurement (Directive 017) and flaring, incinerating
          and venting (Directive 060).
        </p>
      )}
      {citations.length > 0 && (
        <>
          {directives.length > 0 && (
            <p>
              Sources:
              {directives.map((d, i) => (
                <Fragment key={d.directive}>
                  {i > 0 ? "; " : " "}
                  {d.url === null ? (
                    `Directive ${d.directive} (PDF)`
                  ) : (
                    <a href={d.url} target="_blank" rel="noopener noreferrer">
                      Directive {d.directive} (PDF)
                    </a>
                  )}
                  {d.sections.map(
                    (s) =>
                      s.section && (
                        <Fragment key={s.section}>
                          {" "}
                          <span>§{s.section}</span>
                        </Fragment>
                      ),
                  )}
                </Fragment>
              ))}
            </p>
          )}
          <details>
            <summary>Show the quoted text ({citations.length})</summary>
            {directives.map((d) => (
              <Fragment key={d.directive}>
                <h3>
                  Directive {d.directive}, edition {d.edition ?? "unknown"}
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
        </>
      )}
      <p>
        {cost.input_tokens} input tokens, {cost.output_tokens} output tokens,{" "}
        {formatCost(cost.usd)}
      </p>
    </section>
  );
}
