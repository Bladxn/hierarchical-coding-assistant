"""Command-line interface.

    swarm run "<goal>" --repo PATH [--provider auto|anthropic|scripted] ...
    swarm demo [--keep]
    swarm ledger show DIR
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from swarm.execution.envspec import EnvSpec
from swarm.execution.docker_runner import DockerRunner
from swarm.execution.subprocess_runner import SubprocessRunner
from swarm.graph.loop import build_loop, file_mandate, initial_state
from swarm.ledger import Ledger

_SUMMARY_FIELDS = (
    "stated_goal",
    "statement",
    "claim",
    "verdict",
    "status",
    "reason",
)


def _summarize(payload: dict) -> str:
    parts = []
    for field in _SUMMARY_FIELDS:
        if field in payload and payload[field]:
            parts.append(f"{field}={str(payload[field])[:80]!r}")
    return "  ".join(parts)


def print_trail(ledger: Ledger, out=sys.stdout) -> None:
    for env in ledger.trail():
        out.write(f"{env.seq:>3}  {env.kind:<18} {env.artifact_id}  {_summarize(env.payload)}\n")


def _select_runner(name: str):
    docker = DockerRunner()
    if name == "docker":
        if not docker.available():
            sys.exit("docker runner requested but no Docker daemon is available")
        return docker
    if name == "subprocess":
        return SubprocessRunner()
    return docker if docker.available() else SubprocessRunner()


def _select_provider(name: str):
    if name == "scripted":
        from swarm.demo import scripted_scenario

        return scripted_scenario()
    from swarm.providers.anthropic_provider import AnthropicProvider
    from swarm.providers.base import ProviderRefusal

    try:
        return AnthropicProvider()
    except ProviderRefusal as refusal:
        if name == "anthropic":
            sys.exit(str(refusal))
        sys.exit(f"{refusal}\n(use `swarm demo` or --provider scripted to run offline)")


def _run_loop(args, provider, target_repo: Path, ledger: Ledger) -> int:
    runner = _select_runner(args.runner)
    env = EnvSpec(runner=runner.name, timeout_s=args.timeout)
    mandate_id = file_mandate(ledger, args.goal, target_repo)
    graph = build_loop(ledger, provider, runner, ledger.signer(), target_repo, env)
    state = graph.invoke(
        initial_state(ledger, mandate_id, max_iterations=args.max_iterations),
        config={"recursion_limit": 100},
    )
    print_trail(ledger)
    verdict = state.get("verdict") or "no verdict"
    print(f"\nverdict: {verdict}")
    if state.get("claim_id"):
        print(f"claim:   {state['claim_id']} (canonized into {target_repo})")
    return 0 if verdict == "canonized" else 1


def cmd_run(args) -> int:
    target = Path(args.repo).resolve()
    if not (target / ".git").exists():
        sys.exit(f"{target} is not a git repository")
    ledger = Ledger(Path(args.ledger) if args.ledger else target / ".swarm-ledger")
    provider = _select_provider(args.provider)
    return _run_loop(args, provider, target, ledger)


def cmd_demo(args) -> int:
    from swarm.demo import materialize_target, scripted_scenario

    workdir = Path(tempfile.mkdtemp(prefix="swarm-demo-"))
    try:
        target, base_sha = materialize_target(workdir)
        print(f"demo target: {target} @ {base_sha[:12]}\n")
        ledger = Ledger(workdir / "ledger")
        args.goal = "fix the failing test in buggy_calc"
        rc = _run_loop(args, scripted_scenario(), target, ledger)
        if args.keep:
            print(f"\nkept demo workdir: {workdir}")
        return rc
    finally:
        if not args.keep:
            shutil.rmtree(workdir, ignore_errors=True)


def cmd_ledger_show(args) -> int:
    ledger = Ledger(Path(args.dir))
    ledger.verify_chain()
    print_trail(ledger)
    print(f"\n{len(ledger.trail())} artifact(s); chain verified")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="swarm",
        description="A scientific agent swarm for programming problems (see VISION.md)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--runner", choices=["auto", "subprocess", "docker"], default="auto")
    common.add_argument("--max-iterations", type=int, default=3)
    common.add_argument("--timeout", type=int, default=120)

    run = sub.add_parser("run", parents=[common], help="run the loop against a repo")
    run.add_argument("goal", help="the mandate: what should be true when we're done")
    run.add_argument("--repo", required=True, help="path to the target git repository")
    run.add_argument("--provider", choices=["auto", "anthropic", "scripted"], default="auto")
    run.add_argument("--ledger", default=None, help="ledger directory (default: <repo>/.swarm-ledger)")
    run.set_defaults(fn=cmd_run)

    demo = sub.add_parser("demo", parents=[common], help="offline end-to-end demo")
    demo.add_argument("--keep", action="store_true", help="keep the demo workdir")
    demo.set_defaults(fn=cmd_demo)

    ledger = sub.add_parser("ledger", help="ledger utilities")
    ledger_sub = ledger.add_subparsers(dest="ledger_command", required=True)
    show = ledger_sub.add_parser("show", help="print and verify a ledger trail")
    show.add_argument("dir")
    show.set_defaults(fn=cmd_ledger_show)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
