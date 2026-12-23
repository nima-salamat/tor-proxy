"""Early command-line diagnostics for source-checkout launches.

Usage:
    python main.py --no-cache
    python main.py --profile-imports
    python main.py --no-cache --profile-imports

--no-cache redirects Python's bytecode cache to a new temporary directory for
this process. It bypasses existing on-disk .pyc files but does not flush the
operating-system file cache or clear application/package data.

--profile-imports restarts the source launcher with CPython's built-in
-X importtime option so each imported module's self and cumulative time is
reported to stderr. The two options can be combined.
"""
from __future__ import annotations

import sys


def _diagnostic_message(message: str) -> None:
    """Print an optional diagnostic without making startup depend on stderr."""
    stream = sys.stderr
    if stream is None:
        return
    try:
        print(message, file=stream)
    except (OSError, ValueError):
        pass


def _enable_temporary_bytecode_cache() -> None:
    """Use an empty per-run .pyc namespace instead of persistent cache files."""
    if getattr(sys, "frozen", False):
        _diagnostic_message(
            "TorProxy: --no-cache only bypasses filesystem .pyc files in a "
            "source checkout; PyInstaller's bundled Python modules are unchanged."
        )
        return

    import atexit
    from pathlib import Path
    import shutil
    import tempfile

    try:
        cache_directory = Path(tempfile.mkdtemp(prefix="torproxy-pycache-"))
    except OSError as exc:
        _diagnostic_message(
            f"TorProxy: could not create a temporary bytecode cache ({exc}); "
            "continuing with the normal Python cache."
        )
        return

    # Setting this before importing TorProxy/Qt/dependencies makes Python
    # ignore the normal __pycache__ tree for all subsequent imports. The new
    # location starts empty and is removed when the process exits.
    sys.pycache_prefix = str(cache_directory)
    atexit.register(shutil.rmtree, cache_directory, ignore_errors=True)
    _diagnostic_message(
        "TorProxy: --no-cache enabled; existing .pyc files are bypassed for "
        f"this run. Temporary cache: {cache_directory}"
    )


def _run_with_import_profiler(script_path: str, arguments: list[str]) -> int:
    """Re-execute the source launcher with CPython's import-time profiler."""
    from pathlib import Path
    import subprocess

    command = [
        sys.executable,
        "-X",
        "importtime",
        str(Path(script_path).resolve()),
        *arguments,
    ]
    _diagnostic_message(
        "TorProxy: restarting with CPython import-time profiling; "
        "per-module timings will be written to stderr."
    )
    try:
        completed = subprocess.run(command, check=False)
    except OSError as exc:
        _diagnostic_message(f"TorProxy: could not start import profiling: {exc}")
        return 1
    return int(completed.returncode)


def configure_cli_options(script_path: str) -> int | None:
    """Consume supported diagnostic flags before importing application code.

    Returns a child-process exit code when import profiling re-executes the
    launcher. Otherwise returns None and allows normal startup to continue.
    Unrecognized arguments are preserved unchanged.
    """
    arguments = sys.argv[1:]
    profile_requested = "--profile-imports" in arguments
    no_cache_requested = "--no-cache" in arguments
    if not profile_requested and not no_cache_requested:
        # Keep the ordinary startup path free of optional diagnostic imports
        # and avoid mutating argv when no diagnostic mode was requested.
        return None

    if profile_requested and not getattr(sys, "frozen", False):
        # Keep --no-cache for the child process: the restarted interpreter must
        # enable its temporary bytecode prefix before importing application code.
        profiled_arguments = [
            argument for argument in arguments if argument != "--profile-imports"
        ]
        sys.argv[:] = [sys.argv[0], *profiled_arguments]
        return _run_with_import_profiler(str(script_path), profiled_arguments)

    remaining_arguments = [
        argument
        for argument in arguments
        if argument not in {"--profile-imports", "--no-cache"}
    ]
    sys.argv[:] = [sys.argv[0], *remaining_arguments]

    if profile_requested:
        _diagnostic_message(
            "TorProxy: --profile-imports requires a source launch "
            "(python main.py); continuing without the import profiler."
        )

    if no_cache_requested:
        _enable_temporary_bytecode_cache()

    return None
