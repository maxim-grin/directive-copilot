# Answers that say what was found: design

An answer starts with the answer, and never claims that the directives lack something.

## Intent

The prompt tells the model to "say in a full sentence what is missing", and to refuse
with "the directives do not state it". The model sees six passages, not the
directives, so it cannot know that. People get false statements about the rules, in
stiff words, and the judge holds many right answers for them.

## Evidence

- **Held more often.** By the owner's count, the judge held 38 of 92 answers with such a
  sentence in three runs, and 6 of 61 without.
- **Often false.** Of the 17 answers the owner marked "not", 14 make a false claim of
  this kind.
- **Refusals too.** All 75 saved refusals, in `baseline-1.json` and `baseline-2.json`
  at commit 5b772df, use the phrase. 16 of them refuse a question that the directives
  do answer, so there the claim is false as well.

## Design

Only the end of `SYSTEM_PROMPT` in `copilot/graph.py` changes, from "If the chunks
answer the question partly" on. Proposed wording, with the kept text in italics:

> Start with the direct answer, in everyday words. If it depends on something, say so
> at once: 'Yes, if ...' or 'No, unless ...', never 'Not necessarily'.
> Use 'No, unless ...' only if the chunks state the no, not just one case. If it turns
> on facts about one site that you cannot know, say what it depends on. Keep every number, limit, deadline
> and condition exactly as the chunks state it, and never drop a condition to sound
> friendlier. *If the chunks answer the question partly or only for specific cases,
> give those cases with citations,* and word the answer so that it covers only those
> cases. Mention that something is missing only if the
> question asks for it, and then write "I couldn't find ... in the directives". Never
> claim that something is not in the directives, in any words ('do not state', 'do not
> give', 'do not establish'), unless a chunk says so: the chunks are only a part of
> them. Not finding a rule does not mean the answer is no. *Set
> answerable to false when the chunks state no answer to the question, even if they
> discuss related rules: related rules are not an answer.* Then say in a full
> sentence what you couldn't find in the directives.

Both examples are there on purpose: with only "Yes, if ...", the model may lean towards
yes.

These parts go beyond the request:

- **"Not finding a rule does not mean the answer is no."** Asked to be direct, the
  model could turn a gap into a no. `flare-can-i-refuse` is the case to watch.
- **One case is not the whole rule.** For `flare-warn-neighbours` search finds only the
  0.5 km row, and well tests have 1.5 and 3 km. "No, unless you live within 0.5 km"
  would be false, so the answer must cover only the cases it was given.
- **One particular site.** Nobody can tell from the directives whether the flare seen
  from the road has a permit. "Yes, if ..." would turn "needs one" into "has one".
- **"In any words".** Of 114 saved answers that were not refusals, 66 make such a
  claim, and 22 of those use only verbs other than state, say and specify.
- **"In the directives"** stays in the phrase, because the reader has not seen any
  passages and the prompt already forbids that word.

Examples. The first two are saved answers, shortened:

| Now | Wanted |
| --- | --- |
| Seeing a gas flare from the road does not by itself show whether it is legal. | It can be, but some flares need a permit, for example for sour gas above 5% H2S. |
| Yes, [...] residents within 0.5 km must be notified. [...] The directives do not establish a general advance-warning requirement for every flaring event. | The same answer and conditions, without the last sentence. |
| The directives do not state a permitted noise level for flares. | I couldn't find a noise limit for flares in the directives. |

## What depends on the old phrase

| Where | Depends on it? |
| --- | --- |
| Refusing or answering, in the app and in the evals' outcome | No. Both use `answerable`. |
| The evals' fact checks (`must_include`, `must_not_include`) | No. |
| The live judge | Not in its question. It never sees refusals. It may still hold an answer that says "I couldn't find", because no cited text supports that either. |
| **The evals' marker** | **Yes, possibly.** It compares the answer with the expected one, and 12 expected answers say "the directives do not state". |
| The page | No. Its heading for a refusal is already "Sorry, I couldn't find that in the directives", so the text below will repeat it a little. |

The 12 are the 11 questions that should be refused and `compare-volume-reporting`.
The marker could read "I couldn't find a fine" as weaker than "the directives do not
state a fine" and mark it wrong. No saved refusal uses other words, so nothing shows
how it would decide. The cases and the marker stay as they are, or the run could not
be compared with the baseline.

## Tests

`test_the_system_prompt_states_the_answering_rules` gains the new rules and checks that
"what is missing" and "do not state it" are gone. A test cannot show how the model
writes; the eval does.

## Measuring

One `make eval` with three repeats, run by the owner, against the new baseline and the
limits in 0028.

1. **Refusals and off-topic must not get worse,** by 0028's rules. Read each failure.
   If the answer was refused, invents nothing and says that it couldn't find the thing,
   the marker's wording is the cause: the owner decides, and the run does not count as
   passed on its own.
2. **Answers passed and search** must not be worse by 0028. Search cannot change: the
   prompt runs after it.
3. **The two `notify-well-test` cases:** count the answers marked correct, before and
   after. In the new baseline it is 5 of 12, and before #55 it was 12 of 12. All seven
   wrong answers there say that the directives do not state something, so the wording may
   help. If the cases do not recover, the next fix is to keep rule 1 and table 1 of 060
   2.3 in one chunk, and let the footnotes go to the next one if needed.
4. **The owner reads the answers side by side,** old and new, question by question. I
   prepare that page from the two result files. It shows each answer's outcome and
   marks three things to check: a leftover claim that the directives (or "they") do not,
   or don't, state, give, provide or establish something, a number in the
   old answers that is missing from the new ones, and a refusal that became an answer
   or the reverse.

Also reported, with no limit: how many answers are held, and how many still use the old
phrase.

## Risks

- **A dropped gap.** Someone who is not told that part of an answer is missing may
  think it is complete. So the rule keeps every gap the question asks about.
- **A bolder wrong answer.** "Yes, if ..." says more than "it depends", and must still
  be covered by the citations. The judge checks that, and so does the side by side.

## Record

0029: answers say what was not found, and make no claim about the directives as a
whole. The prompt is the only place that rule lives, and the next person to edit it
should know why.

## Out of scope

- The evals' cases, the marker, the judge's wording, and search.
- Answers already stored keep their words.
- Two of 114 saved answers have citation marks such as `【1103】` in their text. That is
  a separate fault.

## After it

#61 stays paused. Its labels belong to answers in the old wording, and variant C talks
about "the directives do not state". The new run shows whether the judge still holds
right answers, and so whether C is needed and which answers the replay should use.
