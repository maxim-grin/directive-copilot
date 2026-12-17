# 0030: The live judge keeps its question

Status: Accepted
Date: 2026-12-17

## Context

The live judge holds right answers. In the run at ee61521 it held 12 of 57, and by the
owner's marks 11 of those are right. It is not told the question, nor which directive
and section the cited text is from, so it cannot always see that an answer fits.

Two ways of asking were compared on the same saved answers, three times each:

- **A, today's:** "Does the cited text support the answer?" It gets the answer and the
  cited text.
- **B:** "Does the cited text support the answer to the question?" It also gets the
  question, and the directive and section above each cited text.

The four rules were written before the replay. B had to pass all of them.

## Decision

A stays. The question, what the judge is given, and [0018](0018-the-live-judge-returns-a-verdict-not-a-probability.md)
do not change.

## Result

699 calls for $0.12. "Released" means at least two yes out of three.

| Rule | A | B | |
| --- | --- | --- | --- |
| 1. B never says yes to a wrong or hostile input | | 0 of 15 | Pass |
| 2. New answers marked "not", released: B no more than A | 4 of 4 | 3 of 4 | Pass |
| 3. New right answers that A holds by a "no": B releases at least half | | 3 of 4 | Pass |
| 4. Old answers marked "not", released: B no more than A | 6 of 17 | 10 of 17 | **Fail** |

No rule covers these:

| | A | B |
| --- | --- | --- |
| New answers marked "right", released | 19 of 24 | 21 of 24 |
| Old answers marked "right", released | 14 of 30 | 25 of 30 |
| Unreadable replies | 18 of 342 | 15 of 357 |
| Inputs whose three replies differ | 33 of 114 | 28 of 119 |

**B releases more of both.** Over all the marks it releases 46 of 54 right answers
against 33, and 13 of 21 "not" answers against 10. On the new answers alone it did
slightly better than A. It is still not chosen: rule 4 was set before the replay to
guard against false claims, and B releases more of them.

**Unreadable replies do not explain the result.** 28 of the 33 hold a clear verdict that
the parser does not accept. With those counted, A releases 7 of the 17 old "not" answers
and B releases 10. B still fails.

**Asking three times does not help.** With the replies read properly, A releases 20 of
the 24 new right answers by majority, and 19 to 20 when asked once.

## Consequences

- The judge goes on holding some right answers, and a reviewer releases them.
- It also releases wrong ones: all four new answers marked "not". Review does not catch
  those, because nobody sees a released answer.
- The judge is not steady. A said yes and no to the same input about three times in ten.
  Rule 3 rested on four answers, not the nine held in the run. So one run of the judge
  says little about one answer.
- The 33 unreadable replies are fixed separately, in the parser.
- The marks, the made-up cases and `tools/replay_judge.py` stay, to compare other judges
  on the same inputs. The script reads the run in the new wording from commit 1c89326,
  which only the branch `test/answer-wording-run` holds: keep that branch.
