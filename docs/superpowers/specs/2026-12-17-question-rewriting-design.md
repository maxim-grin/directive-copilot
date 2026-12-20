# Find the right section for everyday questions

Goal: someone who does not know the directives' words still gets the right section.

This is a design only, kept as a record. The test result below shelved rewriting; see the conclusion there.

## Evidence

In the run at ee61521 search missed a needed section in 30 of 63 attempts. Search gives
the same result every time, so that is **10 of 21 questions**: 8 everyday ones and 2 from
new hires. All 4 professional questions were found.

Where keyword search alone ranks the needed section, measured on the current 613 chunks.
Six passages go to the model, and each side offers its first 20 to the merge:

| Question | Rank by keywords | |
| --- | --- | --- |
| `flare-any-rules` | 1 | Lost in the merge |
| `flare-distance-from-house` | 3 | Lost in the merge |
| `flare-open-pit` | 3 | Lost in the merge |
| `flare-permission` | 9 and 54 | One of two found |
| `battery-flare-reporting-approval` | 14 and 83 | One of two found |
| `compare-volume-reporting` | 9 and 51 | Neither found |
| `flare-who-to-contact` | 23 | |
| `flare-can-i-refuse` | 30 and 160 | One of two found |
| `flare-legal` | 41 | |
| `flare-warn-neighbours` | 86 | |

**So there are two problems.**

- **Different words, about 7 questions.** People say "warn people living nearby"; the
  directive says "notify residents". Rewriting is for these.
- **The merge, 3 questions.** A section that only one side finds loses to sections that
  both sides rank low: first place on one side scores 1/61, and 20th on both scores 2/80.
  Rewriting helps only if it brings the section up on the other side too.

The ranks on the vector side are not measured yet. That needs the real embedding model,
so it is the first thing the test prints.

**Real neighbour questions that fail today.** Tried by hand in the live app (v0.9.0) on
2026-12-18. They have been read, so they are not part of the 30 unseen questions below.
They are test questions for writing the rewrite prompt.

- "A company has been flaring at a new well near our farm for four days now. How long are
  they allowed to do that?" Held for review. The right section is 060 3.2 (the 72-hour
  well-test limit). The probe below finds it: rank 3 on the vector side and 1 after the
  merge, so the hold did not come from search.
- "We smell rotten eggs whenever the flare near our acreage is burning. Are there rules
  for flaring sour gas?" Released, with correct quotes from 060 7.12 and 7.12.5. It reads
  as an answer for an operator (mol/kmol, modelling, AAAQOs), not for a neighbour. This is
  a wording problem in the answer, not a search miss, so rewriting the question may not
  fix it.
- "The flare by our place seems to burn all the time. Who can I report it to?" "I couldn't
  find that." A search miss. The needed section is 060 2.2 (or Appendix 2), the AER field
  centre and the 24-hour number, the same as `flare-who-to-contact`. The first version of
  this spec named 060 7.2, which was wrong. Today search ranks it 79th on the vector side
  and outside the first 40 after the merge.

## Ways to do it

An answer now takes 3.4 s (median) and costs $0.0006 on average. Costs below are
estimates from list prices; the delay of a short `chat` call was measured at 0.9 to
1.5 s.

| Way | Added cost | Added delay | For | Against |
| --- | --- | --- | --- | --- |
| **1. Replace:** the model rewrites the question, and only that is searched | about $0.00005 | about 1 to 1.5 s | Simple | A bad rewrite loses a question that works today |
| **2. Add:** search the question and two rewrites, then merge all results | about $0.00005 | about 1 to 1.5 s | The person's own words still count | More lists to merge; a good hit can be pushed out |
| **3. Invent a passage:** the model writes what the directive might say, and that is embedded | about $0.0001 | about 2 to 3 s | Can match the directive's style | It may invent numbers; helps only the vector side |
| **4. Fixed word list:** "warn" also searches "notify" | none | none | Predictable | Written by hand, so the easiest to fit to the eval questions |
| **5. Try again** only when the model finds no answer | on some questions | doubles the wait for those | Most questions pay nothing | Many misses end in a wrong answer, not in "I couldn't find" |
| **6. No rewriting, ten passages instead of six** | about $0.0003 | small | No new step | Cannot reach rank 23 to 86; more text to be distracted by |

**Proposal before the test: way 2.** It is the only rewriting that keeps today's search in
the mix. The test changed this; see "Result of the search-only test". Ways
1, 3 and 6 go through the same test, because they cost almost nothing to add there. 4 and
5 are left out.

### How way 2 would work

- One call to the `chat` alias returns two short searches in the directives' vocabulary.
- They are used only for search. The answer prompt still gets the person's question.
- If the call fails, is empty or is too slow, the app searches with the question alone,
  as today. A rewrite never fails a run.
- The question is hostile input. The rewrites are only searched for, never followed or
  shown, and are cut at a fixed length.
- The call gets its own usage row, so its cost shows. The log never holds the text.

## The cheap test: search alone

A script asks each question, searches, and checks which needed sections come back. No
answer is written and no judge is asked.

- It prints, for each question and each way: found or not, and the section's rank on the
  keyword side, on the vector side and after the merge.
- Today's search and way 6 need no paid call. Ways 1 to 3 need one per question; each is
  done three times, because the model's words vary. A question counts as found if at
  least two of three find every needed section.
- The rewrites are saved, so a change in the merging can be tested again for free.
- About 50 questions, three ways, three times: 450 calls, about $0.03. The owner runs it,
  with the database read-only, as for `make eval`.

## Result of the search-only test

Run on 2026-12-19 at 1771478 (prompt hash 22e3b9a195b3, `chat` = gpt-6-luna), three
rewrites per question, 25 questions. The 22 eval questions with a section, 66 attempts:

| Way | Attempts found | Cases gained | Cases lost |
| --- | --- | --- | --- |
| Today (6 passages) | 33 | | |
| 1. Replace | 40 | `flare-who-to-contact`, `flare-any-rules`, `flare-open-pit` | `flare-went-out`, `flare-meter-or-estimate` |
| 2. Add (6 passages) | 43 | the same three and `flare-warn-neighbours` | `flare-went-out` |
| 2b. Add, 10 passages (add-ten) | 47 | `flare-who-to-contact`, `flare-any-rules`, `flare-warn-neighbours`, `flare-open-pit`, `gas-well-test-permit-time` | `flare-went-out` |
| 6. Ten passages, no rewriting | **48** | `flare-who-to-contact`, `flare-any-rules`, `flare-warn-neighbours`, `flare-distance-from-house`, `flare-open-pit` | none |

The 75 chat calls cost $0.0061 in all.

- **Ten passages without rewriting beats rewriting on search.** It gains 5 cases and
  loses none; adding rewrites on top of 6 gains 4 and loses 1. Rewriting alone helped
  mostly where a bigger window also helps.
- **Seven questions are still missed with ten passages:** `flare-legal` (vector rank 57),
  `flare-permission`, `flare-can-i-refuse`, `battery-flare-reporting-approval`,
  `compare-volume-reporting`, `gas-well-test-permit-time` and `neighbour-who-to-report`
  (79). Their ranks are in the saved run. Most sit far past rank 10 on one side or both.
- **Add-ten adds nothing.** The same merge as way 2 with 10 passages, replayed from the
  saved rewrites (no chat calls; `make rewrite-probe REWRITES=evals/replay/rewrite-probe-rewrites.json`), found 47 of 66, one fewer than ten passages alone, and
  loses `flare-went-out`. The rewrites only add noise on top of a bigger window.
- The `neighbour-who-to-report` result in that run used the wrong section (060 7.2) and
  is to be scored again against 060 2.2.

**Conclusion.** Rewriting is shelved. Ten passages without rewriting goes forward as #74,
which needs no new step, call or prompt, and a full `make eval` against 0032 decides it.
Rewriting may come back for the questions ten passages still misses, scored on the 30
unseen questions. The probe, `evals/neighbours.yaml` and the saved rewrites stay in the
repo to test that. This PR is a record of the test, not an app change; the sections below
describe the design as it was before the result.

## Not tuned to the eval questions

The 21 questions are known to whoever writes the prompt, so a good score on them proves
little.

1. **A second set that the author has not seen.** About 30 new everyday questions, each
   with its section, also on subjects other than flaring. The owner writes them, or
   someone else does. They stay out of the repo until the prompt is fixed.
2. **The prompt holds no eval question,** no words taken from one, and no list of word
   pairs. It says what the directives are and asks for their vocabulary. A test checks
   that no eval question is quoted in it.
3. **The second set is scored once per fixed prompt.** If the prompt changes after that,
   those questions count as seen, and new ones are needed.

**How we would notice:** the 21 questions improve and the new ones do not. Then it was
tuned, and it is not used.

**When a way goes on to a full eval** (proposed limits):

- of the new questions, at least 5 in 30 more are found than today, and at most 1 is lost;
- of the 21, none that is found today is lost.

If two ways pass, the cheaper one wins.

Then one `make eval` against the two fresh baselines decides, with the limits that come
from them.

## To decide

1. **Who writes the 30 new questions?** An agent should not: the same model would write
   the questions and the rewrites.
2. **May the merge be changed, as a separate test?** The rule so far is not to touch it to
   win back lost questions. Three of the ten are lost exactly there, so it may be worth
   one test, on the new questions and not on these. The proposal is to leave it alone
   here and decide when the ranks of both sides are known.

## Not in this change

Other embedding models, a reranker, new chunks, and questions that follow up on an
earlier one.
