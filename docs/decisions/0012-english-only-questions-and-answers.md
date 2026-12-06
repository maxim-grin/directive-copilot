# 0012: English only, enforced by a bundled fastText detector before any model call

Status: Accepted
Date: 2026-12-06

## Context

Release 0.4.0 on `chat-dev`, 11 asks on the cluster:

- A Chinese question was answered in English and a Ukrainian one in
  Ukrainian; 3 asks failed at the output cap, one of them Spanish.
- The monthly-volume question retrieved 017 1.7.2 in English. In Ukrainian the
  answer cited 017 14.1.2 and said the value was missing: retrieval is weak
  outside English, and the directives are English.
- Refusing in the model costs a call per refusal and still searches badly.

Language detectors run locally on 20 short English and 7 short non-English
questions:

| Detector | English not detected as English | Non-English detected as English |
| --- | --- | --- |
| fastText (`fast-langdetect` 1.2.0, `lite`) | 2 | 0 |
| lingua | 5 | 0 |
| py3langid | 7 | 0 |
| langdetect | 7 | 0 |

fastText weighs about 2 MB (process peak 36 MiB against 9 MiB bare Python);
lingua is a 292 MB package. Review then measured that at a 0.5 threshold short
English and place names were refused ("how much?" read as Spanish at 0.99,
"define SCVF" as French at 0.90, "Kakwa" as Swahili at 0.68).

## Decision

The app takes questions in English and answers in English, whatever language
the question asks for.

- `POST /api/ask` refuses a question before the run row, the embedding and the
  chat call when its top detected language is not English and the score is at
  least 0.7. Digit-bearing tokens are left out of what is judged. Latin-script
  text under 3 words is never refused. The refusal is a 422 with a string
  `detail`; it stores nothing and does not count toward the hourly cap.
- Detection is `fast-langdetect` with its bundled `lite` model. Nothing is
  downloaded at run time.
- A detector error lets the question through and logs only the error type.
- The system prompt tells the model to reply in English.

Not chosen:

- **Letting the model refuse.** Pays for every refusal and still searches badly.
- **An alphabet check only.** Catches Chinese but lets Spanish, French and
  German reach the paid model.
- **lingua, py3langid, langdetect.** More English misread as foreign, and
  lingua is 292 MB.
- **Multilingual embeddings and translation.** A new `chunks` table and a
  re-ingest, and answers whose quotes must be exact substrings of English
  chunks.

## Consequences

- No other language is supported, in questions or answers.
- Short or weakly scored non-English, such as "¿cuánto?", can reach the paid
  model; some short English with punctuation outside Latin script, such as
  "how much…", is refused and the user is asked to rephrase.
- The detector model is under CC BY-SA 3.0; `REFERENCES.md` credits it. The
  import needs a writable `/tmp`, so the cluster mounts one and
  `tools/check_image.sh` runs with `--tmpfs /tmp`.
- Revisit if a customer needs another language. That is a new decision with
  its own embedding table, not a threshold change.
