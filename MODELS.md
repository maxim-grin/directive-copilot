# Model inventory

One row per model the app uses or plans to use. A row states only what is
true today; "not checked" means nobody has looked. `tests/test_models_doc.py`
fails when a priced model or a default alias has no row.

| Model | Purpose | Source | Version or digest | Format | License | Where it runs | Where data goes | How verified |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `chat` | Answers questions from retrieved chunks | `openrouter/openai/gpt-6-luna`, provider pinned to OpenAI | alias target; no version pin | hosted API | not checked (provider terms) | OpenAI, through OpenRouter | OpenRouter, then the provider; zero data retention is off (ADR 0008) | hosted API, not verified by us |
| `judge` | Judges whether an answer is supported | `openrouter/anthropic/claude-haiku-5.5`, provider pinned to Anthropic | alias target; no version pin | hosted API | not checked (provider terms) | Anthropic, through OpenRouter | OpenRouter, then the provider; zero data retention is off (ADR 0008) | hosted API, not verified by us |
| `chat-dev` | Free model for building only; evals refuse it | `openrouter/openrouter/free` (OpenRouter's free-model router) | rotating, no pin | hosted API | not checked (provider terms) | whichever provider OpenRouter routes to | OpenRouter, then the provider; zero data retention is off (ADR 0008) | hosted API, not verified by us |
| `embed` (`nomic-embed-text:v1.5`) | Embeds chunks and questions (768-dim) | `ollama/nomic-embed-text:v1.5`; Ollama image `0.40.19` | `sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f` (read from the prod cluster, equal to the registry's); weights `sha256:970aa74c0a90ef7482477cf803618e776e173c007bf957f635f1015bfcfef0e6` | Ollama model | not checked | Ollama in the homelab cluster, CPU | stays in the homelab | digest read from the prod cluster and compared with the registry; the init container `pull-model` checks the weights blob sha256 (`970aa74c0a90ef7482477cf803618e776e173c007bf957f635f1015bfcfef0e6`) at every start and fails if it differs; the model is still pulled by tag |
| fast-langdetect `lid.176.ftz` | Language check on questions (`copilot/language.py`) | fast-langdetect 1.2.0 wheel | file bundled in the wheel (938 KB) | fastText | CC BY-SA 3.0, per REFERENCES.md | in the app process | stays in the homelab | hash of the wheel in `uv.lock` |
| GLiNER2.5-Decide (**planned**, PLAN.md step 7) | Decision judge, in-cluster | Hugging Face, not yet chosen | not yet pinned | safetensors only | Apache 2.0, per REFERENCES.md | in-cluster service, not built | stays in the homelab | not yet: pinned commit hash, never `trust_remote_code`, pinned `gliner2` version, weights downloaded at image build, `HF_HUB_OFFLINE=1` at runtime |
