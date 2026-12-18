# Read the judge's replies that have a clear verdict

Goal: an answer is held because the judge said no, not because the app could not read a
plain "yes".

## Evidence

The replay of 2026-12-17 made 699 calls and the app could not read 33 of the replies:

| What the reply is | How many | Finish reason |
| --- | --- | --- |
| A verdict in bold, alone or before an explanation: `**Yes**`, `**No.** The cited text…` | 25 | `stop` |
| An explanation, then the verdict alone on the last line | 3 | `stop` |
| Empty | 5 | `length` |

The parser takes the first word and strips only `.,!:;`.

## What changes

1. Markdown marks (`*`, `_`, `` ` ``) around the first word are ignored, as punctuation
   already is.
2. If the first word is not a verdict, the last line counts if it is only a verdict.
   Not if the reply was cut off: "No" can be the start of "No limit applies".
3. Anything else is still unreadable and held.
4. The probability from the first token's logprobs is used only if the reply starts with
   the verdict. In `**Yes**` the first token is `**`. Today's judge sends no logprobs.

The first word wins over the last line: "**No.** … Yes" is a no.

The model that marks the eval answers is read by the same code, so it changes too.

**Check:** all 33 replies are test cases: 24 yes, 4 no, 5 unreadable. No eval run.

## The five empty replies

**What is known.** The app caps a judge reply at 500 tokens and asks for low reasoning
effort. Reasoning counts against the cap. OpenRouter's
[documentation](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens)
describes this exact case: if the model spends the whole cap on reasoning, the finish
reason is `length`, the text is empty, and the tokens are billed.

All five are on two kinds of question, `compare-volume-reporting` and
`notify-well-test-sweet`, with both wordings.

**What is not proven.** Nobody has seen the token counts of these five calls. The replay
saved each call's cost, and repeats of one input have the same input tokens, so the
difference in cost gives the output tokens. If the five come out near 500, the cause is
confirmed. This is free, and needs only the file on the owner's laptop.

**Suggested fix, not in this change until that is checked:** raise the cap. It changes
nothing for a reply that already fits, and unused tokens cost nothing. The same count
shows how long other replies get, which helps to choose the number. At 2,000 tokens the
worst call costs $0.001.

| Other way | Why not |
| --- | --- |
| Turn reasoning off (`none`; the model supports it) | It changes how the judge decides every answer, so it needs a paid comparison first |
| Ask again | Pays twice for the same likely result; [0027](../../decisions/0027-hold-when-the-judge-gives-no-verdict.md) decided against it |

Until then an empty reply is held for review, as today.
