import { Link } from "react-router";

const STEPS = [
  "You asked",
  "An answer was written",
  "A person checks it",
  "You get your answer",
];
const CURRENT = 2;

/** Shown while a person reviews an answer; deliberately gives no time estimate. */
export default function WaitingCard() {
  return (
    <section className="answer-card waiting-card">
      <h2 className="lead">A person is checking this answer</h2>
      <p>Answers that look doubtful are reviewed before you see them.</p>
      <ol className="steps">
        {STEPS.map((s, i) => (
          <li key={s} aria-current={i === CURRENT ? "step" : undefined}>
            {s}
            {i === CURRENT && <strong> (now)</strong>}
          </li>
        ))}
      </ol>
      <p>
        <Link to="/questions">Your questions</Link>
      </p>
    </section>
  );
}
