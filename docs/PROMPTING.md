# Prompting Guide: Getting the Most Out of the Swarm

This system is not a chat assistant, and prompting it is not a conversation.
You write **one prompt** — the *Mandate* — and a community of agents then
observes, theorizes, preregisters, attacks, implements, experiments,
replicates, and (only if the evidence holds) merges. Your words are the axiom
the whole investigation is built on, and the standard your own red team
enforces. This guide explains exactly where your words go, what makes them
work, and how to read what comes back.

Everything in this guide describes the current implementation. Where the
vision (`VISION.md`) goes further than the code, that is marked explicitly.

---

## 1. The one prompt that matters

```bash
swarm run "<YOUR MANDATE>" --repo /path/to/repo
```

The goal string becomes a `Mandate` artifact — the root of the ledger and the
only artifact the swarm may interpret but never falsify or overrule. Every
other artifact in the run is *derived from it and checked against it*:

- Hypotheses must explain observations gathered in its service.
- Preregistered success criteria must `serve` it (the field is literally
  called `serves`).
- The Adversary attacks the criteria *using your mandate as the standard*.
- The final Claim is only as meaningful as the goal it traces to.

This inverts the usual prompting dynamic. With a chat assistant, a weak
prompt gets you a weak answer you can immediately correct. Here, a weak
mandate silently weakens every safeguard downstream — most dangerously the
Adversary, which can only catch criteria that "pass while violating the
goal" if the goal is concrete enough to be violated.

**The single most important rule: write a mandate whose satisfaction is
observable by running code.** The system can only verify two kinds of
criteria — a pytest node that must pass (`TestCriterion`) and a command
whose exit code must match (`CommandCriterion`). If no set of passing tests
and exit codes could demonstrate your goal, the swarm cannot demonstrate it
either, and the run will fail honestly rather than pretend.

Today the project helpers assume Python/pytest. They own baseline evidence,
criterion evaluation, and implementation context selection.

---

## 2. Where your words go

The mandate's `stated_goal` is injected verbatim into four different
prompts. Knowing each consumer tells you what to optimize for:

| Consumer | Sees your goal as... | Weak mandate failure mode |
|---|---|---|
| **Scout** (`functions/scout.py`) | "Goal under investigation: …" framing the evidence summary | Scout summarizes the wrong symptoms; hypotheses start off-target |
| **Theorist** (`functions/theorist.py`) | "Goal: …" steering which rival explanations are proposed | Rivals are generic instead of discriminating |
| **Experimentalist** (`functions/experimentalist.py`) | "Goal (mandate): …" — the thing the criteria must serve | Criteria test something adjacent to what you wanted |
| **Adversary** (`functions/adversary.py`) | "Mandate: …" — **the standard criteria are attacked against** | Your red team has nothing concrete to enforce |

Two mechanical consumers also matter:

- The **Scout gathers evidence before any LLM is involved**: it runs the
  full pytest suite, captures `git log -1`, and lists every `.py` file. If
  your goal concerns a failing test, that failure *will* be in the evidence
  — you don't need to paste tracebacks into the mandate.
- The **Adversary's vacuity check runs every criterion against the
  unpatched tree**. A criterion that already passes is blocked as proving
  nothing. Consequence: a mandate that is *already satisfied* produces
  criteria that all pass pre-implementation, and the run halts `blocked`.
  That is the system telling you there is nothing falsifiable to do.

---

## 3. Writing a strong mandate

### Principle 1 — State the symptom, not your suspected cause

The Theorist must produce **at least two rival hypotheses** (the schema
rejects fewer). If your mandate pre-announces the cause, you collapse the
rivalry into an echo chamber and lose the system's main defense against
your own wrong guess.

| ✗ Weak | ✓ Strong |
|---|---|
| `"fix the off-by-one in mean()'s denominator"` | `"fix the failing test: mean([2, 4, 6]) returns 6.0 where 4 was expected"` |
| `"the cache key is missing the locale, fix it"` | `"users with locale fr-FR intermittently receive en-US pages; make the locale tests pass for both locales"` |

If you genuinely *know* the cause, prescribing it is fine — you're trading
the rival-hypothesis defense for speed, knowingly. Just understand the
trade: the wrong-cause case is exactly when the rivalry would have saved
you. (The bundled demo dramatizes this: the swarm's first, wrong hypothesis
is falsified by execution, and the rival lands the fix.)

### Principle 2 — Make "done" observable

Phrase the goal so that concrete criteria fall out of it. The strongest
mandates name the exact observable:

- `"make tests/test_auth.py::test_token_refresh pass without breaking the rest of the suite"`
- `"the CLI must exit 0 on 'mytool validate examples/ok.yaml' and exit 1 on examples/bad.yaml"`
- `"eliminate the DeprecationWarning emitted when importing mypkg (python -W error::DeprecationWarning -c 'import mypkg' must exit 0)"`

Vague quality goals — `"clean up the parser"`, `"make it more robust"`,
`"improve performance"` — give the Experimentalist nothing to preregister
and the Adversary nothing to enforce. For performance specifically, state a
budget a command can check:
`"make the benchmark pass: python scripts/bench.py --assert-under 200ms must exit 0"`.

### Principle 3 — For new features, commit a failing acceptance test first

This is the single highest-leverage workflow pattern. The system's
epistemology is built around criteria that **fail before the change and
pass after**. A feature request like `"add a median() function"` forces the
LLM to invent its own acceptance criteria — possible, but you've delegated
the definition of done. Instead:

1. Write the acceptance test yourself and commit it failing:
   ```python
   def test_median_of_odd_length():
       assert median([3, 1, 2]) == 2
   ```
2. Mandate: `"make tests/test_stats.py::test_median_of_odd_length pass
   without breaking the existing suite"`.

Now *you* authored the definition of done, the vacuity check confirms it
can fail, and the preregistration is anchored to your intent — which is
exactly the "user-ratified criteria" discipline from VISION.md §7, done
manually until the interactive flow exists.

### Principle 4 — One investigation per mandate

A ledger holds one mandate, and the loop drives toward one canonized claim.
`"fix the date parsing bug and add CSV export and update the docs"` will
scatter observations and produce criteria that serve only a slice of the
goal — which the Adversary will then rightly flag as untraceable to the
rest. Run three investigations with three ledgers instead. Scope is also
your rigor dial: a narrow mandate converges in one or two hypotheses; a
broad one needs a bigger `--max-iterations` budget.

### Principle 5 — Put constraints inside the goal

The Adversary asks: *"what could pass these criteria while violating the
mandate?"* Constraints stated in the mandate become enforceable; unstated
expectations don't exist.

- `"…without changing the public signature of mean()"`
- `"…without adding new dependencies"`
- `"…the fix must live in the parser, not in callers working around it"`

### Principle 6 — Give the why when it disambiguates

Intent helps every consumer choose well: `"make test_export_unicode pass —
customers in the JP region get mojibake in CSV exports, so correctness for
non-ASCII matters more than export speed"` produces better hypotheses,
better criteria, and a sharper attack than the bare test name.

### Worked examples

| Situation | Mandate |
|---|---|
| CI is red | `"fix the failing test tests/test_stats.py::test_mean_of_known_values; the full suite must end green"` |
| Regression | `"git bisect shows behavior changed after commit 3f9a2: list_users() now drops suspended accounts; restore inclusion of suspended accounts and make tests/test_users.py pass"` |
| Behavior bug, no test yet | commit a failing repro test, then `"make tests/test_repro.py::test_issue_482 pass without breaking the suite"` |
| New feature | commit failing acceptance tests, then `"make tests/test_export.py pass: it specifies CSV export for the report module; don't break the suite; no new dependencies"` |
| Flaky test | `"tests/test_queue.py::test_drain fails roughly 1 run in 10; make 'python -m pytest tests/test_queue.py -q --count… ' exit 0"` — note: nondeterminism may surface as a `retracted` verdict; see §7 |
| Warning hygiene | `"importing mypkg must be silent: 'python -W error -c \"import mypkg\"' exits 0"` |

---

## 4. Preparing the target repo (prompting the environment)

The swarm experiments on your repo in *fresh clones with a scrubbed
environment*. Most "the swarm can't do X" problems are environment
problems. Checklist:

- **It must be a git repository with your work committed.** Experiments run
  against `HEAD` at mandate time (`base_ref`); uncommitted changes are
  invisible to every clone. Canonization also refuses if `HEAD` moves
  during the run ("stale" — see §7).
- **With the default helpers, tests must run as `python -m pytest` from the
  repo root with `PYTHONPATH=<repo root>`.** Flat layouts (package dir at the
  root) work out of the box; src-layouts need the package importable some other
  way (e.g. installed into the interpreter).
- **The child environment is an allowlist**: `PATH`, home/temp variables,
  Windows process basics such as `SystemRoot`, plus `PYTHONDONTWRITEBYTECODE=1`
  and the pinned `PYTHONPATH`.
  Anything else your tests need from the environment will be absent.
  Dependencies must be installed in the same Python environment that runs
  `swarm` (the runner uses `sys.executable`).
- **Size `--timeout` (default 120s) to your suite.** A timeout is not a
  failure — it's an *infrastructure error*, and the whole experiment is
  ruled `inconclusive` rather than falsified. If your suite takes 90s,
  leave headroom.
- **`python` in a `CommandCriterion` means the orchestrating interpreter**
  — `argv[0] == "python"` is rewritten to `sys.executable`, so criteria
  behave identically inside the scrubbed env.

---

## 5. Configuration is epistemic policy

| Flag | Default | What it really controls |
|---|---|---|
| `--max-iterations` | 3 | The hypothesis budget. Each falsified hypothesis consumes one iteration; the standing rival is tried before fresh theory is requested. Raise it for gnarly problems; lowering it is a cost cap. This is the blast-radius dial. |
| `--timeout` | 120 | Per-criterion wall clock, in seconds. Timeouts → `inconclusive`, never `falsified`. |
| `--runner` | `auto` | `subprocess` (always available; scrubbed-env, fresh-clone) or `docker` (fully hermetic, network-less, image cached by EnvSpec hash). `auto` prefers Docker when a daemon exists. |
| `--provider` | `auto` | `anthropic` (real work; needs `ANTHROPIC_API_KEY`, model `claude-opus-4-8` with structured outputs + adaptive thinking) or `scripted` (deterministic canned responses). **`scripted` only makes sense against the bundled demo target** — on any other repo its canned script is irrelevant and the run will exhaust. |
| `--ledger` | `<repo>/.swarm-ledger` | Where the evidence lives. One mandate per ledger: use a fresh directory per investigation. |

Programmatic-only knobs (Python API, not CLI yet): extra env vars per
experiment via `EnvSpec(env={...})`; a different model via
`AnthropicProvider(model=...)`; the prereg retry budget via
`initial_state(..., max_prereg_attempts=...)`.

Exit code: `0` only when a claim is canonized. Anything else exits `1` with
a verdict explaining why — designed for CI use.

---

## 6. Reading the trail

`swarm ledger show <dir>` prints the append-only, hash-chained record. A
healthy run (this is real `swarm demo` output; ids vary per run):

```
  0  mandate            mnd-106da87d67839cdf  stated_goal='fix the failing test in buggy_calc'
  1  observation        obs-114420c84e90121b  statement='tests/…::test_mean_of_known_values fails: …'
  2  observation        obs-07f512df28adc6ad  statement='tests/…::test_total passes'
  3  hypothesis         hyp-4e4cf7c9f724d46c  claim='total() accumulates incorrectly, …'
  4  hypothesis         hyp-35f6bc796164be80  claim='mean() divides by len(xs) - 1 …'
  5  preregistration    pre-a6556345a999d019
  6  attack             att-599cb58c76b523be  verdict='survived'
  7  patch              pat-8f3a5cadd075d91d
  8  experiment_result  res-7a6f902d601e356b  verdict='falsified'
  9  preregistration    pre-8cac99a0d7ed1577
 10  attack             att-722a16ee1db26bee  verdict='survived'
 11  patch              pat-cf5d2fc9e4bcd591
 12  experiment_result  res-92a89527778b4208  verdict='corroborated'
 13  experiment_result  res-bcc7492936227636  verdict='corroborated'   ← the replication
 14  claim              clm-5b656572a7e5a10a  status='satisfied'
```

How to read it:

- **Two hypotheses before anything is tried** (seq 3–4): the rivalry is on
  the record. Later hypotheses cite earlier ones as `rivals`.
- **Preregistration always precedes its patch** (5 < 7, 9 < 11), and the
  **attack sits between them** (6, 10): criteria were committed and
  red-teamed before a line of implementation existed. This ordering is
  structural — it cannot be faked after the fact.
- **A `falsified` result mid-trail is the method working**, not the run
  failing. Seq 8 is a wrong idea dying cheaply, by execution. The system
  then tried the standing rival rather than re-asking the LLM.
- **The second `corroborated` result** (seq 13) is the independent
  replication: fresh clone, patch re-applied, pinned tree hash verified,
  criteria re-run — performed by a function that never saw the original
  run's reasoning.
- **The claim** (seq 14) exists only because every gate passed. The fix is
  now a commit on your repo's main line whose message names the claim id —
  evidence is greppable from `git log`.

Every artifact is inspectable: the ledger is JSONL under the ledger
directory, and `Ledger`/`LedgerView` (`src/swarm/ledger.py`) give you typed
programmatic access. Chain verification (`swarm ledger show` does it
automatically) fails loudly if the file was edited.

---

## 7. Every way a run can end, and what to do

| Verdict | What happened | Your move |
|---|---|---|
| `canonized` | All gates passed; the fix is committed to your repo's main line. | Review the commit like any other — the system proved the criteria, and the criteria are only as good as the mandate. |
| `blocked: no preregistration survived attack` | Every proposed criterion was killed — most often the **vacuity check**: criteria already pass on the unpatched tree. | Usually means the mandate is already satisfied, or isn't observable. Check: does the failing thing actually fail at `HEAD`? Sharpen the mandate per §3. |
| `inconclusive: … (metaphysics queue)` | An experiment hit an infrastructure error: timeout, pytest crash, missing test node, collection failure. The system refuses to count this as evidence either way. | Fix the environment (§4): raise `--timeout`, install missing deps, check the test node id exists at `HEAD`. |
| `exhausted: no surviving hypothesis` | Every hypothesis within the iteration budget was falsified by real execution. | This is information: the obvious explanations are *provably wrong*. Raise `--max-iterations`, narrow the mandate, or add a committed repro test that better isolates the behavior. |
| `retracted: replication contradicted the result` | The same patch, same criteria, fresh clone — different outcome. The original result was auto-retracted. | You have nondeterminism in the target (timing, ordering, randomness, network). That flake is the real finding; chase it before re-running. |
| `refused: …` | Corroborated but the canon gate said no; the reasons are printed verbatim (no replication, hash mismatch, blocked attack on record, **stale target**). | `stale` means you committed to the repo mid-run — re-run at the new HEAD. Other reasons indicate a partial trail; re-run, and if they persist, inspect the ledger. |

Common errors before the loop starts:

- `no ANTHROPIC_API_KEY available…` — set the key, or you're limited to
  `swarm demo` / `--provider scripted`.
- `<path> is not a git repository` — `git init && git add -A && git commit` first.
- `docker runner requested but no Docker daemon` — use `--runner subprocess`.

---

## 8. Anti-patterns

1. **The already-green mandate.** `"make sure the tests pass"` when they
   already do → vacuous criteria → `blocked`. The system refuses to take
   credit for the status quo.
2. **The unfalsifiable mandate.** `"make the code cleaner"` — no pytest
   node or exit code can witness it. Translate taste into checks (lint
   command exits 0, complexity budget script passes) or don't mandate it.
3. **The kitchen sink.** Three goals in one mandate → criteria serve one of
   them → adversary flags the gap or, worse, you canonize a third of what
   you meant. One ledger, one goal.
4. **Prescribing the implementation.** You lose rival hypotheses — the one
   mechanism that protects you from your own wrong diagnosis (§3.1).
5. **The uncommitted repro.** You wrote a failing test but didn't commit it
   — clones are made from `HEAD`, so the swarm never sees it.
6. **Committing to the target mid-run.** Canonization pins the
   preregistered base ref; advancing `HEAD` during a run guarantees a
   `stale` refusal. Let a run finish (or run on a quiet branch).
7. **Starving the clock.** A 30s timeout on a 60s suite converts every
   experiment into `inconclusive` — the swarm will correctly refuse to
   conclude anything, all the way to the end.
8. **Reusing a ledger for a new goal.** The view returns the *first*
   mandate; your new goal would be ignored. Fresh ledger per investigation.

---

## 9. Advanced use

**Deterministic pipelines.** `ScriptedProvider`
(`src/swarm/providers/scripted.py`) replays canned, schema-keyed responses
— see `scripted_scenario()` in `src/swarm/demo.py` for the shape. Writing
a scenario for your own repo gives you a fully reproducible regression
harness for the *swarm itself*: pin the exact hypotheses/criteria/patches,
and the loop's behavior becomes a unit test (this is how `tests/test_loop.py`
works).

**Auditing programmatically.**

```python
from swarm.ledger import Ledger
view = Ledger("repo/.swarm-ledger").view()
result = view.results_for(prereg_id)[0]
print(result.proof.runner, result.proof.env_hash, result.verdict)
print(view.replications_of(result.artifact_id))
```

Every claim is one hop from its raw evidence — `Observation.evidence`
entries carry the literal command, exit code, and output excerpt that were
actually captured.

**What the mandate fields don't do yet** (honesty section): `Mandate`
carries `clarifications` (question/answer exchanges with you) and
`ratified_criteria` (criteria you approved), but no interactive flow
populates them — today, Principle 3's commit-a-failing-test workflow is the
manual equivalent of ratification. Also not yet built, per `VISION.md`:
concurrent cells/expeditions, non-Python project support, independent
solution replication, bounty-driven adversaries, and the staking economy. The
single-cell loop you're prompting is Phase A+B plus the adversary seed.

---

## 10. Quick reference

**Mandate checklist** — before you press enter:

- [ ] Could a pytest node or an exit code witness success? (If not, rewrite.)
- [ ] Does the failing thing actually fail at committed `HEAD`?
- [ ] Symptom stated, cause left open (unless you accept the trade)?
- [ ] One goal, not three?
- [ ] Constraints ("without …") stated inside the mandate?
- [ ] For features: failing acceptance test committed first?

**CLI cheat sheet**

```bash
swarm demo [--keep]                          # offline end-to-end proof of life
swarm run "GOAL" --repo PATH                 # real run (needs ANTHROPIC_API_KEY)
          [--max-iterations 5]               # hypothesis budget
          [--timeout 300]                    # per-criterion seconds
          [--runner subprocess|docker|auto]
          [--ledger DIR]                     # fresh dir per investigation
swarm ledger show DIR                        # print + verify the evidence trail
# exit code 0 ⇔ a claim was canonized
```

**The three sentences to remember:** State the symptom and let hypotheses
compete. Commit a failing test to author your own definition of done. If
the run halts, the verdict names which of *your* inputs to fix — the
mandate, the repo, or the budget.
