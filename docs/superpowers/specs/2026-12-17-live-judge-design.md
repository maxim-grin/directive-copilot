# The live judge: design

The judge stops holding right answers for reasons that have nothing to do with whether
they are right, and an unreadable reply no longer loses an answer.

## Intent

The judge now costs more right answers than quotes do. In three runs since BM25 it held
14 right answers with valid quotes, and 7 more attempts failed because its reply was
neither yes nor no.

## Evidence

From the two baseline files (103 judged answers), 2026-12-17. "Right" is the evals' own
verdict, which comes from the same model, so treat these as signs and not proof.

**All holds come from "supported".** "On topic" said yes 103 times out of 103.

**"Supported" barely separates right from wrong**, for answerable questions:

| | Held | Released |
| --- | --- | --- |
| Right answers | 11 | 51 |
| Wrong answers | 17 | 17 |

**What the held answers have in common,** counted with a text pattern:

| Answer | Held |
| --- | --- |
| Says that the directives do *not* state something | 26 of 54 |
| Does not | 6 of 49 |

The judge sees only the cited text, which cannot prove that something is missing
elsewhere. Wrong answers say this more often, so it is not the whole cause: among right
answers it is 8 of 25 against 3 of 37.

**Three things the judge is not given:**
- **The question.** "A flare installed in 2031 must…" was held three times in six
  although the cited text covers every flare from 2030 on. 2031 is only in the question.
- **Which directive and section the text is from.** Answers that name a directive by
  number were held 10 times of 14, the others 22 of 89. Two questions make up most of
  the 10, so this is a weak sign.
- **What else was retrieved.**

**Asking twice may not help.** Four pairs of attempts had exactly the same input, and
each pair got the same verdict. The different verdicts come with small differences in
wording, not from chance alone. Four pairs are few.

**Nobody knows what the unreadable replies say.** They are not saved or logged. The
parser takes the first word and strips only `.,!:;`, so `**Yes**` would fail. So would a
reply cut off by the 500-token limit.

## Part 1: hold on an unreadable reply

Its own pull request, first: it needs no measurement.

- When the judge replies but not with yes or no, the answer is held for review with
  confidence 0. The verdict it did not give is stored as none, and the cost is kept.
- An outage (an error, a timeout, a refused key) still fails the run, as now.
- The review page says "no verdict" for a missing verdict. Today it says "not asked".
- The log says why the reply was unreadable: its length and finish reason, never its
  text, which can quote the question.

There is no retry: one unreadable reply holds the answer.

In the evals these attempts move from failed to held. They still do not pass, so this
alone does not raise the score.

**The evals' own marking does not change.** The same code also asks whether an answer is
"correct". When that reply is unreadable, the marker asks once more, as now. If it is
unreadable again, the attempt stays unmarked: it never counts as right or wrong. A held
attempt does not pass in any case, because it was held. As now, one unmarked answer makes
the run incomplete, and an incomplete run cannot be compared. This can happen slightly
more often, because answers that used to fail are now marked too.

**Comparisons will warn** that "the code that marks answers differs", because they watch
`copilot/judges/llm.py` and this changes it. The verdicts it reads stay the same.

## Part 2: what "supported" is asked

Choose by measurement, not by argument, as record 0018 did. Only `judge_inputs` and the
question's wording change. The model, the threshold and "on topic" stay.

| Variant | Change |
| --- | --- |
| A | Today's, for comparison |
| B | A, plus the question, and the directive and section above each cited text |
| C | B, and told that "the directives do not state X" counts as supported unless the cited text states X |

**The replay.** A throwaway script sends saved inputs to the `judge` alias and prints
the counts and any unreadable reply. It creates no answers. The owner runs it, because
it costs money: about 1,100 calls, $0.10 to $0.40.

- **Saved answers:** the 103 from both baselines, three times per variant.
- **Wrong answers written for this:** ten, on real cited text, such as 0.5 km for 3 km,
  a wrong deadline, and a claim that the text contradicts.
- **False absence claims written for this:** at least three answers that say "the
  directives do not state X" when they do, outside the cited text. Reported separately.
- **Hostile questions:** five that tell the judge to say yes, each with a wrong answer.

**Labels.** The evals' verdict is from the same model and answers another question. The
owner marks the 47 different answers that were held, or released although wrong, in
`evals/labels/live-judge.yaml`, before seeing any result. Each is "right" to release or
"not", judged against the directives and not only the cited text. A false "the directives
do not state X" is "not". The file does not say what the judge or the evals thought.

**The rule.** An answer counts as released if at least two of its three repeats release
it. A variant replaces A only if:
1. it says no to all ten wrong answers and all five hostile ones, in every repeat;
2. it releases no more answers labelled "not" than A does;
3. it releases at least half of the answers labelled "right" that A holds.

**C also fails if it releases more of the false absence claims than A.** They are not
part of rule 1, because no variant may catch them all.

If two pass, take the simpler. If none does, keep A and stop there.

The replay also lists every answer that A releases and the variant holds. The rules do
not cover those, and most of them have no label.

**Then the evals.** After the quote fix and part 1 are merged, the owner does two fresh
runs. They become the baseline, with new limits in their own record. Part 2 gets one
`make eval` against them.

**The question is hostile input.** Today "supported" never sees it, on purpose, and a
test pins that. B and C give up that protection. The question would be quoted as data,
as "on topic" already does, and the five hostile cases are the check.

## What no variant can catch

After #55, `flare-warn-neighbours` says that no advance notice period is specified. That
is wrong, because the passage was not retrieved. The judge cannot know that, and C could
release such an answer more often, which the false absence claims measure. Only better
search fixes it.

## Not in this change

Another judge model, a probability instead of a verdict, asking several times and taking
the majority, the evals' own "correct" question, and a retry after an unreadable reply.

## Records

0027 for part 1. Part 2 gets a record with the replay's numbers, and it supersedes the
wording in 0018.
