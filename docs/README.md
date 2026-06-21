# Swarm: a scientific agent swarm for programming problems

Swarm tackles executable, falsifiable programming problems the way a research
community converges on truth: competing hypotheses, preregistered experiments,
adversarial review, and an append-only ledger of reproducible evidence. It is
strongest when success can be witnessed by tests or commands; broader product,
UX, architecture, and taste judgments still need human-authored criteria.
**`VISION.md`** (repo root) is the long-range spec; this is the implementation
of its Phase A and Phase B, plus the Phase C seed.

## The epistemic loop

```
scout → theorist → preregister → adversary review
           ▲                          │
           │                  blocked │ (bounded retries)
           │                          ▼ survived
           │                      implement → run experiment
           │   falsified                          │ corroborated
           └──────────────────────────────────────┤
                                                  ▼
                                   replicate → canonize
```

Every run leaves a typed, hash-chained trail in the ledger: `Mandate` →
`Observation`s → rival `Hypothesis`es → `Preregistration` → `Attack` →
`PatchArtifact` → `ExperimentResult`s → `Claim`.

## The enforced invariants

- **Results come only from execution.** `ExperimentResult` cannot be
  constructed outside a runner's trusted scope, providers refuse to generate
  one, and the ledger rejects any result that isn't HMAC-signed by a runner
  holding the ledger's key. Generated text is never evidence.
- **Preregistration before implementation.** `implement()` loads criteria
  exclusively from the ledger and refuses to run until they are filed;
  artifact ids are content hashes, so criteria cannot be quietly amended —
  the runner re-records the hash and canonization re-checks it. The
  preregistration prompt is grounded in observations, evidence excerpts, prior
  falsifications, and a criterion-to-mandate rationale.
- **Two hypotheses minimum.** The theorist's output schema rejects a lone
  hypothesis.
- **Adversary attacks the criteria before the code.** Every criterion is
  executed against the unpatched tree; one that already passes is vacuous
  and blocks the preregistration ("a test that cannot fail proves nothing").
  The LLM critique also attacks whether each criterion is a faithful proxy for
  the user's mandate.
- **Independent replication.** The replicator receives only the
  preregistration and the patch — never the original reasoning — re-applies
  the edits in a fresh clone, asserts the pinned tree sha is reproduced, and
  re-runs. A contradicting first replication triggers further independent
  runs: unanimous contradiction retracts the result; *mixed* verdicts file a
  `MetaphysicsTicket` that quarantines it as nondeterministic (VISION §6) —
  flakiness is a research subject, not grounds for retraction or canonization.
- **Hard budgets.** Every run is metered (per-call token usage and estimated
  cost in `<ledger>/metrics.jsonl`); `--budget-usd` / `--budget-tokens` halt
  the loop *before* the next call once exhausted — VISION Phase D's
  external-budget anchor.
- **Authority merges nothing.** `canonize()` is the single merge choke
  point: corroborated verdict ∧ intact prereg hash ∧ corroborating
  replication ∧ survived attack ∧ target still at the preregistered base ref
  — or `CanonRefused`.

Canonization now verifies the accepted patch in a clean clone before touching
the target repo. If final application fails, edited paths and index entries are
restored.

## Quick start

```bash
pip install -r requirements.txt
pip install -e . --no-build-isolation

# offline end-to-end demo: planted bug, scripted swarm, full trail
swarm demo

# which providers are configured?
swarm providers

# against a real repo (auto-selects the first provider with a key)
swarm run "fix the failing test" --repo /path/to/repo

# pick a provider/model and cap the spend
swarm run "fix the failing test" --repo /path/to/repo \
  --provider deepseek --model deepseek-chat --budget-usd 0.50

# local models (Ollama / vLLM / LM Studio; no key needed)
swarm run "fix the failing test" --repo /path/to/repo \
  --provider ollama --model qwen3

# the web dashboard: live loop view, ledger browser, key management
swarm serve            # http://127.0.0.1:8000

# inspect and verify any ledger
swarm ledger show /path/to/repo/.swarm-ledger
```

### Providers

| `--provider` | needs | structured output |
|---|---|---|
| `anthropic` | `ANTHROPIC_API_KEY` | native (`messages.parse`, prompt caching, adaptive thinking) |
| `openai` | `OPENAI_API_KEY` | native json_schema |
| `gemini` | `GEMINI_API_KEY` | native json_schema (OpenAI-compat endpoint) |
| `deepseek` | `DEEPSEEK_API_KEY` | json_object + bounded repair loop |
| `ollama` / `vllm` / `lmstudio` | nothing (set `*_BASE_URL` to override the port) | native; pass `--model` |
| `scripted` | nothing | offline deterministic (tests/demo) |

Keys come from the environment, a project `.env`, or `~/.swarm/.env` — the
file the dashboard's Settings page writes (0600, atomic). Weak local models
handle scout/theorist fine but the preregistration and implementation steps
want a frontier model: `PreregDraft` carries a discriminated criterion union
that small models misformat (the repair loop catches most of it).

**Read [`PROMPTING.md`](PROMPTING.md) before your first real run** — in this
system your goal statement (the Mandate) is the axiom every safeguard checks
against, and the guide covers how to write one, prepare the target repo, and
read the evidence trail.

The demo deliberately tries a *wrong* hypothesis first: its patch is
falsified by real test execution, the rival hypothesis is then corroborated,
replicated in a clean room, and canonized onto the demo repo's main branch.
Exit code 0 means a canonized claim.

## Layout

```
src/swarm/
  artifacts.py       typed ledger artifacts (frozen; content-hash identity)
  ledger.py          append-only JSONL + tamper-evident hash chain; typed views
  canon.py           the mechanical canonization gate
  metrics.py         per-call usage records, cost estimation, hard budgets
  providers/         LLMProvider protocol; Anthropic (structured outputs,
                     prompt caching, adaptive thinking), OpenAI-compatible
                     (OpenAI/DeepSeek/Gemini/local), registry + retries,
                     deterministic scripted
  functions/         epistemic functions: scout, theorist, experimentalist,
                     adversary, replicator (with metaphysics quarantine)
  execution/         EnvSpec (content-hashed, env-var validated), workspaces
                     (fresh clones), provenance (trusted scopes + HMAC),
                     Python/pytest helpers, subprocess & docker runners
  graph/             the LangGraph loop; state is ids-only over the ledger
  server/            FastAPI dashboard: live SSE run view, ledger browser,
                     key settings (`swarm serve`)
  demo.py, cli.py    bundled offline scenario; `swarm` CLI
examples/buggy_calc/ demo target with a planted off-by-one bug
tests/               offline tests pinning every invariant above
```

## Tests

```bash
python -m pytest
```

Everything runs offline — no API key, no network, no Docker daemon needed
(the Docker runner is feature-detected; its integration test skips when no
daemon is present).

## Status

Phases A and B of `VISION.md` are implemented, plus the Phase C seed
(pre-implementation adversary + mechanical canonization) and Phase D's
anchor (hard external token/dollar budgets with full per-call metering).
Production hardening in place: multi-provider with retries and prompt
caching, flake quarantine (metaphysics queue), env-var validation on
EnvSpec, head+tail evidence truncation, targeted source context, ledger size
caps, safer canonization, clean fatal verdicts for runner failures, and a local
web dashboard. Today's project support is Python/pytest. Future work, per the
vision: the full swarm (concurrent cells, expeditions, bounty-driven
adversaries), user-ratified criteria, independent solution replication,
non-Python support, and the rest of the attention economy (stakes,
calibration, the Allocator).
