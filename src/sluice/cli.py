"""The ``sluice`` command line.

``schedule`` is the container's process; ``run`` and ``checks`` do one pass by hand.
All three validate the registry first and do the work in a supervised child process.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
from collections.abc import Sequence

from sluice import __version__
from sluice.config import settings
from sluice.logging_config import configure_logging
from sluice.runner.compare import compare_roots
from sluice.runner.mirror import log_stream
from sluice.runner.registry import Registry
from sluice.runner.run import UnknownTable, bind_run_id, execute, new_run_id, select
from sluice.runner.schedule import run_schedule
from sluice.runner.supervise import child_argv, supervise

EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2


def load_registry() -> Registry:
    """The real registry. Imported late so building it never slows ``version``."""
    from sluice.catalog import REGISTRY

    return REGISTRY


def git_sha() -> str:
    return os.environ.get("SLUICE_GIT_SHA") or "unknown"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sluice", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")
    sub.add_parser("schedule", help="run every day at 07:05 UTC (the container's process)")
    run = sub.add_parser("run", help="one run now: build tables, then run checks")
    run.add_argument(
        "--only",
        nargs="+",
        metavar="TABLE",
        help="build these tables and everything downstream of them",
    )
    sub.add_parser("checks", help="run every check; build nothing")
    compare = sub.add_parser("compare", help="compare two layer roots file by file")
    compare.add_argument("left")
    compare.add_argument("right")
    sub.add_parser("healthcheck", help="exit 0 when the three lake roots are usable")
    sub.add_parser("version", help="print the package version and git SHA")

    # The supervised child. Not for hand use.
    child = sub.add_parser("_child")
    child.add_argument("child_command", choices=["run", "checks"])
    child.add_argument("--trigger", required=True)
    child.add_argument("--run-id", required=True)
    child.add_argument("--only", nargs="+")
    return parser


# @spec RUNNER-REG-008
def _valid_registry() -> Registry | None:
    """The registry, or ``None`` after naming every violation on standard error."""
    registry = load_registry()
    violations = registry.violations()
    if violations:
        print("sluice: invalid registry:", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        return None
    return registry


def _stop_on_signals() -> threading.Event:
    """An event that is set when the process is asked to stop (SIGTERM or SIGINT)."""
    stop = threading.Event()
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
    return stop


# @spec RUNNER-SUP-001, RUNNER-SUP-007, RUNNER-RUN-003
def _run_or_checks(command: str, only: Sequence[str] | None) -> int:
    registry = _valid_registry()
    if registry is None:
        return EXIT_USAGE
    try:
        select(registry, only=only, checks_only=command == "checks")
    except UnknownTable as exc:
        print(f"sluice: {exc}", file=sys.stderr)
        return EXIT_USAGE
    run_id = new_run_id()
    outcome = supervise(
        child_argv(command, only=only, trigger="manual", run_id=run_id),
        run_id=run_id,
        stop=_stop_on_signals(),
        trigger="manual",
    )
    return EXIT_OK if outcome.status == "succeeded" else EXIT_FAILED


def _schedule() -> int:
    registry = _valid_registry()
    if registry is None:
        return EXIT_USAGE
    stop = _stop_on_signals()
    # The last gold table in build order is the last file a successful run writes.
    marker = [t for t in registry.build_order() if t.layer == "gold"][-1]

    def start_run(trigger: str) -> str:
        run_id = new_run_id()
        argv = child_argv("run", only=None, trigger=trigger, run_id=run_id)
        return supervise(argv, run_id=run_id, stop=stop, trigger=trigger).status

    return run_schedule(start_run=start_run, marker_path=marker.path, stop=stop)


def _child(command: str, *, trigger: str, run_id: str, only: Sequence[str] | None) -> int:
    """One run's work, inside the supervised child process."""
    bind_run_id(run_id, trigger)
    registry = load_registry()
    selection = select(registry, only=only, checks_only=command == "checks")
    report = execute(registry, selection, trigger=trigger, command=command, version=git_sha())
    return report.exit_status


# @spec RUNNER-CMD-001
def _healthcheck() -> int:
    problems = []
    for name, path, writable in (
        ("BRONZE_ROOT", settings.bronze_root, False),
        ("SILVER_ROOT", settings.silver_root, True),
        ("GOLD_ROOT", settings.gold_root, True),
    ):
        if not os.path.isdir(path):
            problems.append(f"{name} is not a directory: {path}")
        elif not os.access(path, os.R_OK | os.X_OK):
            problems.append(f"{name} is not readable: {path}")
        elif writable and not os.access(path, os.W_OK):
            problems.append(f"{name} is not writable: {path}")
    for problem in problems:
        print(f"sluice: {problem}", file=sys.stderr)
    return EXIT_FAILED if problems else EXIT_OK


# @spec RUNNER-COMPARE-002, RUNNER-COMPARE-004
def _compare(left: str, right: str) -> int:
    try:
        diffs = compare_roots(left, right)
    except FileNotFoundError as exc:
        print(f"sluice: not a directory: {exc}", file=sys.stderr)
        return EXIT_USAGE
    for d in diffs:
        if not d.in_left or not d.in_right:
            detail = f"only in {'left' if d.in_left else 'right'}"
        elif not d.schema_equal:
            detail = f"schemas differ (rows {d.rows_left} vs {d.rows_right})"
        else:
            detail = (
                f"rows {d.rows_left} vs {d.rows_right}, "
                f"{d.only_left} only in left, {d.only_right} only in right"
            )
        print(f"{'MATCH ' if d.matches else 'DIFFER'}  {d.path}  {detail}")
    different = sum(1 for d in diffs if not d.matches)
    print(f"{len(diffs)} files compared, {different} differ")
    return EXIT_FAILED if different else EXIT_OK


# @spec RUNNER-CMD-002, RUNNER-CMD-003
def main(argv: Sequence[str] | None = None) -> int:
    """Run one ``sluice`` command and return its exit status."""
    args = _parser().parse_args(argv)  # exits with status 2 on a usage error
    if args.command == "version":
        print(f"sluice {__version__} ({git_sha()})")
        return EXIT_OK
    if args.command == "healthcheck":
        return _healthcheck()
    if args.command == "compare":
        return _compare(args.left, args.right)

    # A command started by hand (docker exec) also writes its lines to the container's log.
    configure_logging(settings.log_level, settings.environment, stream=log_stream())
    if args.command == "schedule":
        return _schedule()
    if args.command == "_child":
        return _child(
            args.child_command, trigger=args.trigger, run_id=args.run_id, only=args.only
        )
    return _run_or_checks(args.command, getattr(args, "only", None))


def entry() -> None:
    sys.exit(main())
