# Swarm: a scientific agent swarm for programming problems

Swarm tackles programming problems the way a research community converges on
truth: competing hypotheses, preregistered experiments, adversarial review,
and an append-only ledger of reproducible evidence. **`VISION.md`** (repo
root) is the authoritative spec; this is the implementation of its Phase A
and Phase B, plus the Phase C seed.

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
  the runner re-records the hash and canonization re-checks it.
- **Two hypotheses minimum.** The theorist's output schema rejects a lone
  hypothesis.
- **Adversary attacks the criteria before the code.** Every criterion is
  executed against the unpatched tree; one that already passes is vacuous
  and blocks the preregistration ("a test that cannot fail proves nothing").
- **Independent replication.** The replicator receives only the
  preregistration and the patch — never the original reasoning — re-applies
  the edits in a fresh clone, asserts the pinned tree sha is reproduced, and
  re-runs. A contradicting replication auto-retracts the result.
- **Authority merges nothing.** `canonize()` is the single merge choke
  point: corroborated verdict ∧ intact prereg hash ∧ corroborating
  replication ∧ survived attack ∧ target still at the preregistered base ref
  — or `CanonRefused`.

## Quick start

```bash
pip install -r requirements.txt
pip install -e . --no-build-isolation

# offline end-to-end demo: planted bug, scripted swarm, full trail
swarm demo

# against a real repo with the Anthropic API (needs ANTHROPIC_API_KEY)
swarm run "fix the failing test" --repo /path/to/repo

# inspect and verify any ledger
swarm ledger show /path/to/repo/.swarm-ledger
```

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
  providers/         LLMProvider protocol; Anthropic (structured outputs,
                     claude-opus-4-8, adaptive thinking) + deterministic scripted
  functions/         epistemic functions: scout, theorist, experimentalist,
                     adversary, replicator
  execution/         EnvSpec (content-hashed), workspaces (fresh clones),
                     provenance (trusted scopes + HMAC), subprocess & docker runners
  graph/             the LangGraph loop; state is ids-only over the ledger
  demo.py, cli.py    bundled offline scenario; `swarm` CLI
examples/buggy_calc/ demo target with a planted off-by-one bug
tests/               75 offline tests pinning every invariant above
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
(pre-implementation adversary + mechanical canonization). Future work, per
the vision: the full swarm (concurrent cells, expeditions, bounty-driven
adversaries) and the attention economy (stakes, calibration, the Allocator).
