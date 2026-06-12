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
from swarm.textutil import summarize_payload


def print_trail(ledger: Ledger, out=sys.stdout) -> None:
    for env in ledger.trail():
        out.write(
            f"{env.seq:>3}  {env.kind:<18} {env.artifact_id}  {summarize_payload(env.payload)}\n"
        )


def _select_runner(name: str):
    docker = DockerRunner()
    if name == "docker":
        if not docker.available():
            sys.exit("docker runner requested but no Docker daemon is available")
        return docker
    if name == "subprocess":
        return SubprocessRunner()
    return docker if docker.available() else SubprocessRunner()


def _select_provider(name: str, model: str | None):
    """Resolve (provider, provider_name, model_name) via the registry."""
    from swarm.providers.base import ProviderRefusal
    from swarm.providers.registry import PRESETS, build_provider, resolve_auto

    try:
        resolved = resolve_auto() if name == "auto" else name
        provider = build_provider(resolved, model)
    except ProviderRefusal as refusal:
        sys.exit(str(refusal))
    return provider, resolved, model or PRESETS[resolved].default_model


def _run_loop(args, provider, target_repo: Path, ledger: Ledger,
              provider_name: str = "scripted", model: str = "scripted") -> int:
    from swarm.metrics import BudgetExceeded, MeteredProvider, RunMeter

    runner = _select_runner(args.runner)
    env = EnvSpec(runner=runner.name, timeout_s=args.timeout)
    meter = RunMeter(
        ledger.path / "metrics.jsonl",
        max_usd=getattr(args, "budget_usd", None),
        max_tokens=getattr(args, "budget_tokens", None),
    )
    metered = MeteredProvider(provider, meter, provider_name=provider_name, model=model)
    mandate_id = file_mandate(ledger, args.goal, target_repo)
    graph = build_loop(ledger, metered, runner, ledger.signer(), target_repo, env)
    try:
        state = graph.invoke(
            initial_state(ledger, mandate_id, max_iterations=args.max_iterations),
            config={"recursion_limit": 100},
        )
        verdict = state.get("verdict") or "no verdict"
    except BudgetExceeded as exceeded:
        state = {}
        verdict = f"halted: {exceeded}"
    print_trail(ledger)
    totals = meter.totals()
    cost = f"${totals['cost_usd']}" + ("" if totals["cost_complete"] else " (partial)")
    print(
        f"\ntokens:  {totals['total_tokens']} across {totals['calls']} call(s)"
        f"  (in {totals['input_tokens']}, out {totals['output_tokens']}, "
        f"cache-read {totals['cache_read_tokens']})  cost {cost}"
    )
    print(f"verdict: {verdict}")
    if state.get("claim_id"):
        print(f"claim:   {state['claim_id']} (canonized into {target_repo})")
    return 0 if verdict == "canonized" else 1


def cmd_run(args) -> int:
    target = Path(args.repo).resolve()
    if not (target / ".git").exists():
        sys.exit(f"{target} is not a git repository")
    ledger = Ledger(Path(args.ledger) if args.ledger else target / ".swarm-ledger")
    provider, provider_name, model = _select_provider(args.provider, args.model)
    return _run_loop(args, provider, target, ledger, provider_name, model)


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


def cmd_providers(args) -> int:
    from swarm.providers.registry import provider_status

    for name, info in sorted(provider_status().items()):
        if not info["needs_key"]:
            ready = "ready (local)" if info["local"] else "ready"
        else:
            ready = f"key set ({info['key_hint']})" if info["key_set"] else f"needs {info['key_env']}"
        model = info["default_model"] or "(pass --model)"
        print(f"{name:<10} {ready:<28} default model: {model}")
    return 0


def cmd_serve(args) -> int:
    try:
        import uvicorn

        from swarm.server.app import create_app
    except ImportError:
        sys.exit(
            "the dashboard needs the server extra: pip install 'swarm[server]' "
            "(or: pip install fastapi uvicorn)"
        )
    if args.host not in ("127.0.0.1", "localhost"):
        print(
            "warning: binding beyond localhost — the settings endpoint writes "
            "API keys and has no auth; only do this on a trusted network",
            file=sys.stderr,
        )
    print(f"swarm dashboard: http://{args.host}:{args.port}")
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning")
    return 0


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

    from swarm.providers.registry import PRESETS

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--runner", choices=["auto", "subprocess", "docker"], default="auto")
    common.add_argument("--max-iterations", type=int, default=3)
    common.add_argument("--timeout", type=int, default=120)
    common.add_argument("--budget-usd", type=float, default=None,
                        help="hard dollar budget; the loop halts when exceeded")
    common.add_argument("--budget-tokens", type=int, default=None,
                        help="hard token budget; the loop halts when exceeded")

    run = sub.add_parser("run", parents=[common], help="run the loop against a repo")
    run.add_argument("goal", help="the mandate: what should be true when we're done")
    run.add_argument("--repo", required=True, help="path to the target git repository")
    run.add_argument("--provider", choices=["auto", *sorted(PRESETS)], default="auto")
    run.add_argument("--model", default=None,
                     help="model name (default: the provider's default model)")
    run.add_argument("--ledger", default=None, help="ledger directory (default: <repo>/.swarm-ledger)")
    run.set_defaults(fn=cmd_run)

    demo = sub.add_parser("demo", parents=[common], help="offline end-to-end demo")
    demo.add_argument("--keep", action="store_true", help="keep the demo workdir")
    demo.set_defaults(fn=cmd_demo)

    providers = sub.add_parser("providers", help="list providers and key status")
    providers.set_defaults(fn=cmd_providers)

    serve = sub.add_parser("serve", help="start the web dashboard")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(fn=cmd_serve)

    ledger = sub.add_parser("ledger", help="ledger utilities")
    ledger_sub = ledger.add_subparsers(dest="ledger_command", required=True)
    show = ledger_sub.add_parser("show", help="print and verify a ledger trail")
    show.add_argument("dir")
    show.set_defaults(fn=cmd_ledger_show)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
