from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from .config import load_config
from .evaluation import DEMO_FIXTURES, compare_compression_methods, fixture_by_name, format_comparison
from .formatter import format_prompt, format_snapshot
from .server import serve as serve_http
from .snapshot import build_snapshot, collect_snapshot
from .strategies import SUPPORTED_COMPRESSION_STRATEGIES


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="prom-digest")
    subparsers = parser.add_subparsers(dest="command", required=True)

    snapshot_parser = subparsers.add_parser("snapshot", help="create an LLM-friendly metric snapshot")
    _add_common_snapshot_args(snapshot_parser)
    snapshot_parser.add_argument("--format", choices=["yaml", "json"], default="yaml")
    snapshot_parser.add_argument("--output", help="write output to a file")

    prompt_parser = subparsers.add_parser("prompt", help="create an incident-analysis prompt")
    _add_common_snapshot_args(prompt_parser)
    prompt_parser.add_argument("--output", help="write output to a file")

    serve_parser = subparsers.add_parser("serve", help="run a small HTTP API server")
    serve_parser.add_argument("--config", required=True)
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8080)

    compare_parser = subparsers.add_parser("compare-compression", help="compare compression methods on a synthetic incident")
    compare_parser.add_argument("--format", choices=["markdown", "yaml", "json"], default="markdown")
    compare_parser.add_argument("--token-budget", type=int, default=1200)
    compare_parser.add_argument("--fixture", choices=DEMO_FIXTURES, default="llm-gateway")

    args = parser.parse_args(argv)

    try:
        if args.command == "snapshot":
            snapshot = _snapshot_from_args(args)
            output = format_snapshot(snapshot, args.format)
            _write_or_print(output, args.output)
        elif args.command == "prompt":
            snapshot = _snapshot_from_args(args)
            output = format_prompt(snapshot)
            _write_or_print(output, args.output)
        elif args.command == "serve":
            serve_http(args.config, args.host, args.port)
        elif args.command == "compare-compression":
            comparison = compare_compression_methods(token_budget=args.token_budget, fixture_name=args.fixture)
            print(format_comparison(comparison, args.format), end="")
        else:  # pragma: no cover - argparse prevents this
            parser.error("missing command")
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _add_common_snapshot_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config")
    parser.add_argument("--demo-fixture", choices=DEMO_FIXTURES, help="use a deterministic local fixture instead of Prometheus")
    parser.add_argument("--prom-url", help="override prometheus.base_url")
    parser.add_argument("--profile", help="profile name from config.profiles")
    parser.add_argument("--service", help="override scope.service")
    parser.add_argument("--env", help="override scope.env")
    parser.add_argument("--window", help="override window.range, e.g. 1h")
    parser.add_argument("--step", help="override window.step, e.g. 1m")
    parser.add_argument("--compression", choices=SUPPORTED_COMPRESSION_STRATEGIES, help="compression strategy")
    parser.add_argument("--token-budget", type=int, help="approximate output token budget")


def _snapshot_from_args(args: argparse.Namespace) -> dict:
    if args.demo_fixture:
        return _demo_snapshot_from_args(args)
    if not args.config:
        raise ValueError("--config is required unless --demo-fixture is used")
    config = load_config(
        args.config,
        {
            "prom_url": args.prom_url,
            "profile": args.profile,
            "service": args.service,
            "env": args.env,
            "window": args.window,
            "step": args.step,
            "compression": args.compression,
            "token_budget": args.token_budget,
        },
    )
    return collect_snapshot(config)


def _demo_snapshot_from_args(args: argparse.Namespace) -> dict:
    fixture = fixture_by_name(args.demo_fixture)
    scope = dict(fixture.config.scope)
    if args.service:
        scope["service"] = args.service
    if args.env:
        scope["env"] = args.env

    config = replace(
        fixture.config,
        scope=scope,
        step=args.step or fixture.config.step,
        compression_strategy=args.compression or "hybrid",
        token_budget=args.token_budget if args.token_budget is not None else fixture.config.token_budget,
    )
    return build_snapshot(config, fixture.series, fixture.start, fixture.end, source=f"demo_fixture:{args.demo_fixture}")


def _write_or_print(output: str, path: str | None) -> None:
    if path:
        Path(path).write_text(output, encoding="utf-8")
    else:
        print(output, end="")


if __name__ == "__main__":
    raise SystemExit(main())
