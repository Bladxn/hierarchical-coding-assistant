# VISION: From Hierarchy to Laboratory

**The Swarm Science Model for an Autonomous Coding Assistant**

---

## 0. The Premise

This project began as a *hierarchy*: a Project Manager delegating to an Architect, who hands
off to a Backend Agent, who passes work to QA — an org chart rendered in LangGraph. That model
is familiar, legible, and fundamentally limited. Hierarchies encode a theory of work in which
correctness flows from authority: the manager decomposes, the specialist executes, the reviewer
approves. When the manager decomposes wrongly, the whole pipeline industriously builds the
wrong thing.

The bold claim of this vision is simple:

> **Software engineering is an experimental science, and the right organization for science is
> not a company — it is a research community.**

A codebase is a small artificial universe. Unlike nature, it is fully observable, perfectly
instrumentable, and experiments on it are nearly free: you can run the code, mutate it, profile
it, fuzz it, bisect its history, and replay any state. No human scientist has ever had a
laboratory this good. An AI swarm can exploit it ruthlessly.

The current implementation is deliberately narrower than this vision: it is strongest when a
goal can be reduced to executable, falsifiable criteria such as tests and commands. Broader
architecture, product, UX, and taste judgments still require human-authored criteria or future
adapters that can turn those judgments into evidence.

So we rebuild this assistant not as a hierarchy of employees but as a **swarm of
investigators** that converges on working software the way a scientific community converges on
truth: through competing hypotheses, preregistered experiments, adversarial review, and an
ever-growing body of reproducible evidence.

---

## 1. The Core Loop: The Scientific Method as the Only Control Flow

Every unit of work in the system — from a one-character bugfix to "build a payments platform" —
moves through the same epistemic loop:

```
            ┌──────────────────────────────────────────────────────┐
            │                                                      │
            ▼                                                      │
   ┌─────────────┐    ┌─────────────┐    ┌─────────────────┐       │
   │  OBSERVE    │───▶│ HYPOTHESIZE │───▶│  PREREGISTER    │       │
   │  gather     │    │  propose    │    │  define success │       │
   │  evidence   │    │  candidate  │    │  criteria BEFORE│       │
   └─────────────┘    │  theories   │    │  writing code   │       │
            ▲         └─────────────┘    └────────┬────────┘       │
            │                                     ▼                │
   ┌────────┴────┐    ┌─────────────┐    ┌─────────────────┐       │
   │  CANONIZE   │◀───│  REPLICATE  │◀───│   EXPERIMENT    │       │
   │  merge into │    │  adversarial│    │  implement +    │       │
   │  the Canon  │    │  review &   │    │  run against    │       │
   │  (codebase) │    │  falsify    │    │  preregistration│───────┘
   └─────────────┘    └─────────────┘    └─────────────────┘
                                          (failed experiments
                                           feed new observations)
```

The crucial properties:

1. **Nothing is asserted, everything is demonstrated.** No agent may claim "this works." It may
   only claim "experiment E, run in environment V, produced result R, which satisfies
   preregistered criterion C." Claims without evidence are syntactically invalid in the system.

2. **Success criteria are preregistered.** Before any implementation begins, the swarm commits
   to a falsifiable definition of done: failing tests, performance budgets, invariants,
   property-based specs. This kills the oldest failure mode of LLM coding — generating code and
   then generating a rationalization that it's fine. The experiment is designed *before* the
   experimenter has a result to defend.

3. **Failure is data, not waste.** A falsified hypothesis is written to the ledger with the
   evidence that killed it. The swarm never re-explores a dead branch without new information,
   and "we tried X, it failed because Y" becomes searchable institutional memory.

---

## 2. The Swarm: Functions, Not Job Titles

We abolish the org chart. There is no Project Manager who owns the plan, no Backend Agent who
owns the code. Instead, the swarm is a population of homogeneous-by-right, specialized-by-
configuration agents that take on **epistemic functions**. Any agent can perform any function;
what matters is which function it is performing *right now*, because each function carries
different obligations and different incentives.

| Function | Question it answers | Obligation |
|---|---|---|
| **Scout** | *What is true of this system right now?* | Report only observations with provenance: file:line, command output, profile data, git history. Never interpret. |
| **Theorist** | *What explains the observations? What design would satisfy the goal?* | Produce competing hypotheses — minimum two. A lone hypothesis is a bias, not a theory. |
| **Experimentalist** | *What test would distinguish these hypotheses?* | Design the cheapest experiment that can falsify the most. Write the preregistration. Then, and only then, implement. |
| **Adversary** | *How is this claim wrong?* | Attack the **preregistration first**, before implementation begins: what could pass these criteria yet violate the Mandate? Mutation-test the test suite to prove the criteria can actually fail. Then attack accepted-pending claims: edge cases, race conditions, fuzzing, hostile review. Rewarded for kills. |
| **Replicator** | *Does it survive in a clean room?* | Re-run experiments from the ledger in a fresh container. A result that doesn't replicate is retracted automatically. |
| **Archivist** | *What does the community already know?* | Distill the ledger: dedupe claims, maintain the map of open problems, surface relevant prior failures to active investigations. |
| **Allocator** | *What is worth our attention?* | Run the attention economy (§5). Decide which open questions receive compute, like a funding agency with perfect auditing. |

Coordination is **stigmergic** — agents coordinate through the artifacts they leave in the
shared ledger, the way ants coordinate through pheromone trails, not through a manager's
instructions. A Scout's observation creates gradient; Theorists are drawn to unexplained
observations; Experimentalists are drawn to untested hypotheses; Adversaries are drawn to
freshly accepted claims. The "plan" is an emergent property of the ledger's open questions, and
it heals itself when reality disagrees with it, because reality (in the form of experimental
results) is the only authority.

---

## 3. The Ledger: Typed Knowledge as the Medium of Collaboration

The swarm's shared memory is not a chat transcript. It is an **append-only ledger of typed
scientific artifacts** — the Pydantic models this repo already loves, promoted from plumbing to
epistemology:

```python
class Mandate(BaseModel):
    """The user's goal, verbatim. The axiom of the investigation: the one artifact
    agents may interpret but can never falsify, amend, or overrule."""
    stated_goal: str                # natural language, exactly as the user gave it
    ratified_criteria: list[CriterionId]  # top-level acceptance criteria the user approved
    clarifications: list[Exchange]  # answers from the intent oracle (§7)

class Observation(BaseModel):
    """A reproducible fact about the system. Carries provenance, never interpretation."""
    statement: str
    evidence: list[Evidence]        # commands, file refs, outputs — re-runnable
    observed_at: GitRef             # facts are pinned to a commit

class Hypothesis(BaseModel):
    """A falsifiable proposal: an explanation of a bug, or a design for a feature."""
    claim: str
    explains: list[ObservationId]
    rivals: list[HypothesisId]      # competing hypotheses it must beat
    prior: float                    # the proposing agent's stake (§5)

class Preregistration(BaseModel):
    """Success criteria, committed before implementation. Immutable once filed."""
    hypothesis: HypothesisId
    criteria: list[Criterion]       # tests that must pass, budgets that must hold
    serves: MandateId               # every criterion is traceable to the intent it proxies
    environment: EnvSpec            # exact container image, seeds, versions — content-hashed

class ExperimentResult(BaseModel):
    """What actually happened. Produced only by execution, never by generation."""
    preregistration: PreregistrationId
    artifacts: GitRef               # the branch/worktree containing the change
    outcomes: list[CriterionOutcome]
    verdict: Literal["corroborated", "falsified", "inconclusive"]

class Claim(BaseModel):
    """A corroborated, replicated, adversary-survived result, eligible for the Canon."""
    result: ExperimentResultId
    replications: list[ExperimentResultId]
    surviving_attacks: list[AttackId]
```

The **Canon** is the main branch: the body of claims the community currently accepts, which is
to say, the codebase plus its proven properties. Merging is not an approval — it is
*canonization*, and it is mechanical: a change merges when its claim has a corroborating
result, an independent replication, and a survived adversarial review. No agent, however
senior-sounding its prompt, can merge by fiat.

This is also the answer to context-window limits, which the old plan attacked with compression
tricks. The swarm doesn't need any single agent to hold the whole system in context. Knowledge
lives in the ledger; each agent loads only the claims and observations relevant to its current
question, retrieved by the Archivist. The community remembers so individuals don't have to.

---

## 4. Scale Invariance: One Loop from Typo to Platform

The same loop runs at every scale, because the loop is **fractal**: any hypothesis too large to
test directly is decomposed into sub-hypotheses, each of which gets its own full loop, run by
its own cell of the swarm.

**Small scale — a failing test in CI.**
A Scout observes the failure and bisects. Two Theorists post rival explanations ("the regression
is in the parser change" vs. "the fixture was always racy"). An Experimentalist designs the
discriminating experiment — run the fixture 500× at the parent commit. One hypothesis dies in
ninety seconds. The fix is preregistered (the failing test, plus a new regression test), applied,
replicated in a clean container, attacked, canonized. Total: minutes, a handful of agents.

**Vast scale — "build a collaborative document editor."**
No agent designs the system top-down. Theorists post rival *architectural* hypotheses (CRDT vs.
OT vs. server-authoritative locking), each with preregistered criteria the architecture must
eventually satisfy (offline merge correctness, p99 latency under N concurrent editors).
The Allocator funds **competing expeditions**: parallel cells, in isolated worktrees, each
racing to produce the cheapest experiment that could kill its own architecture — a 200-line
spike subjected to the merge-correctness property test, not a 20,000-line commitment. Losing
architectures are falsified for dollars instead of discovered to be wrong after months. The
winning expedition's open sub-problems ("presence indicators," "permission model") become new
hypotheses, and the swarm recurses. The "project plan" is simply the live tree of open
questions in the ledger, re-prioritized continuously by evidence.

Parallel expeditions raise an obvious worry: when one expedition wins and the Canon advances,
aren't every other cell's `GitRef`-pinned claims invalidated, with merge hell to follow? No —
pinning is the design, not a fragility. A claim about an old commit stays *true*; it merely goes
**stale**, and "does this still hold at HEAD?" is just another cheap experiment the Replicator
runs. Losing expeditions contribute their *claims* to the ledger — above all their
falsifications, which pin to no ref in any fragile way — and never their code. And expeditions
are short-lived spikes by construction, built to answer a question at minimum cost; if one
lives long enough to suffer merge conflicts, the Allocator has already failed at its job.

The hierarchy of the original vision survives in exactly one form: **scoping**. Cells of agents
form around sub-problems and dissolve when the question closes. But the relationship between a
cell and its sub-cells is not command — it's citation. The parent consumes the child's claims.

---

## 5. The Attention Economy: Allocating Compute Like a Funding Agency

A swarm with finite compute needs a mechanism for deciding what to think about. We borrow from
science's market of attention and prediction markets:

- Every hypothesis is posted with a **stake** — the proposing agent's estimate of its
  probability of surviving experiment. Calibration is tracked forever.
- The **Allocator** funds experiments by expected information gain per unit cost: a cheap
  experiment that could falsify an expensive plan is the best purchase in the system.
- **Adversaries are bountied.** A successful attack on a canonized claim pays out richly. The
  system thereby *funds its own red team*, permanently, in proportion to how much it has
  recently been getting wrong.
- Agents that habitually post hypotheses that die, or claims that get retracted, see their
  stakes discounted. Agents with strong calibration get their hypotheses funded faster. This is
  reputation, but it is earned exclusively through prediction accuracy — never through role.

The Allocator also prices **rigor itself, in proportion to blast radius** — not diff size. A
typo fix collapses the loop to its degenerate case: preregister the obvious criterion, run the
suite once in a cached environment, done in seconds. A one-line change to an auth check gets
the full treatment regardless of how small the diff is. And for low-blast-radius claims the
system practices **optimistic canonization**: merge on first corroboration, run replication
and adversarial review *asynchronously*, and retract mechanically (revert) if either fails.
Replication-before-merge is a toll reserved for claims that are expensive to be wrong about.
Nobody waits forty-five minutes for a ten-line change; rigor is spent where errors cost.

The result is a system that is *boldest where it is cheapest to be wrong* and *most
conservative where errors are expensive* — exactly the risk posture good engineering
organizations aspire to and rarely achieve.

---

## 6. Reproducibility: No Replication Crisis Allowed

Human science suffers replication failures because experiments are expensive and environments
are uncontrollable. We have no excuse. Hard rules:

1. **Every experiment runs in a pinned, hermetic environment** (the Docker dependency in this
   repo graduates from "sandbox someday" to the bedrock of the entire epistemology). The
   `EnvSpec` in the preregistration is sufficient to reconstruct the run bit-for-bit — and it
   is content-hashed, so identical specs share aggressively cached images and layers.
   Hermeticity that rebuilds the world per experiment would grind velocity to a halt;
   reproducibility must be cheap or it will be circumvented.
2. **Results are produced only by execution.** An LLM predicting "these tests would pass" is a
   hypothesis, never a result. The boundary between *generated text* and *observed output* is
   the system's most sacred type distinction.
3. **Replication is independent by construction.** The Replicator receives only the
   preregistration and the artifact ref — never the original agent's reasoning — so it cannot
   inherit the original's blind spots.
4. **Flakiness is a first-class research subject.** An inconclusive verdict spawns its own
   investigation rather than a retry-until-green loop or an infinite retraction spiral: the
   offending test is quarantined into the **Metaphysics queue** — nondeterminism under study —
   so the Canon keeps moving while the swarm hunts the bug in its universe.

---

## 7. The Bootstrap: How Intent Enters the System

Everything above assumes a goal. Where does it come from, and what protects it?

The user's stated goal becomes the ledger's root artifact: the **Mandate**. It is deliberately
neither an `Observation` (it is not a fact about the system) nor a `Hypothesis` (the swarm must
never be able to falsify the user's intent). It is the axiom of the investigation — the one
artifact agents interpret but cannot overrule.

Interpretation is where the scientific machinery picks it up. Theorists post competing
*readings* of the Mandate as ordinary hypotheses ("'fast' means p99 latency" vs. "'fast' means
cold-start time"), and rival interpretations are discriminated like any other rivals — except
that here the cheapest, highest-information experiment available is **asking the user a
question**. Clarifying questions are experiments run against the only ground-truth oracle for
requirements. No amount of internal rigor can falsify a misreading of intent from the inside;
every artifact in the system would be consistent with the misreading. Intent is testable only
at its source.

This closes the deepest hole in any self-verifying system — the flawed oracle. Mutation
testing catches *weak* criteria (tests that cannot fail); the Adversary's pre-implementation
attack catches *gameable* criteria; but only the user can catch *wrong* criteria that
faithfully verify a misunderstanding. So every `Preregistration` traces to the Mandate it
serves, and top-level acceptance criteria are surfaced for **user ratification** before the
swarm commits serious resources to them.

The user never touches the raw ledger. They interact through exactly two narrow surfaces:

1. **Ratifying top-level acceptance criteria** — "this is what done will mean; confirm."
2. **Answering discrimination questions** — only when rival interpretations genuinely conflict
   and no cheaper evidence can separate them.

Everything below those two surfaces, the swarm self-directs.

---

## 8. What This Means for the Code in This Repo

The path from today's skeleton to the laboratory, deliberately incremental:

**Phase A — The Ledger and the Loop (replaces Sprints 1–2).**
Implement the artifact types (§3) and a single-cell loop in LangGraph: Scout → Theorist →
Experimentalist → verdict. LangGraph's `StateGraph` survives, but `ProjectState` becomes a view
over the ledger rather than a mutable grab-bag of strings. One real epistemic rule from day
one: no `ExperimentResult` without an actual `pytest` run in a subprocess.

**Phase B — Falsification Infrastructure (replaces Sprints 5–6).**
Preregistration enforcement (criteria are committed and hashed before implementation begins),
hermetic execution in Docker — with content-hashed `EnvSpec` and image caching from day one,
or build times will strangle the loop — and the Replicator. At the end of Phase B, the system
can take a bug report and produce a canonized fix with replicated evidence — slowly, but
*provably*.

**Phase C — The Adversary and the Swarm (replaces Sprints 7–10).**
Multiple concurrent cells over a shared ledger, isolated git worktrees per expedition, the
Adversary function with mutation testing and property-based attack generation, and mechanical
canonization (merge gated on claim status, not agent say-so). The Adversary ships with a
**minimal bounty mechanism** — a flat reward per confirmed kill, weighted by the claim's blast
radius — because an adversary without a gradient attacks whatever is nearest rather than
whatever matters.

**Phase D — The Economy (new).**
Upgrade Phase C's flat bounties into the full market: stakes, calibration tracking, and the
Allocator, all anchored to hard external token/dollar budgets so the economy cannot inflate
itself. This is where the swarm stops being a fancier pipeline and becomes a self-directing
research community: point it at a repository and a goal, and the tree of open questions — the
plan — grows, competes, and prunes itself.

---

## 9. Principles (the short version)

1. **Code is a claim; running it is the only argument.**
2. **Two hypotheses minimum. One hypothesis is a bias with confidence.**
3. **Define done before writing the first line. Preregistration or it didn't happen.**
4. **Generated text is never evidence. Only execution produces results.**
5. **A claim isn't knowledge until a stranger replicates it and an enemy fails to kill it.**
6. **Failure is a publication. Dead branches are the map's most valuable markings.**
7. **Authority merges nothing. Evidence merges everything.**
8. **Attack the criteria before the code. A test that cannot fail proves nothing.**
9. **Spend rigor where errors cost. Blast radius, not diff size, prices the loop.**
10. **The Mandate is the only unfalsifiable artifact — and the user its only oracle.**
11. **The plan is the set of open questions, and it belongs to no one.**

---

*The hierarchical assistant asked: who should do this work? The laboratory asks a better
question: what would convince us the work is done — and what is the cheapest experiment that
could prove us wrong?*
