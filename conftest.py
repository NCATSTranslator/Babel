"""Run-wide pytest hooks: the --network/--pipeline/--all/--regenerate/--build-dir options, mark-based skipping,
per-mark timeouts, the min_memory_gb guard, and xdist handling.

They live at the repository root rather than in tests/conftest.py because pytest loads a conftest.py
only for runs on a path inside its directory (unless --confcutdir points lower). One under tests/
would miss a run of only the tests beside the analysis scripts under docs/: `pytest docs/...` would
reject --network and skip nothing by mark. Fixtures and assertion helpers for the tests/ suite stay
in tests/conftest.py. Markers are registered in pyproject.toml, not here.
"""

import os

import pytest

# Per-mark timeout overrides (pytest-timeout); unit tests inherit the global timeout = 30.
# A test carrying several of these marks gets the longest of them (see max() in
# pytest_collection_modifyitems), so `slow` is how a pipeline test that really does need an hour
# asks for one -- the plain `pipeline` budget is deliberately tighter than that.
MARK_TIMEOUTS = {
    "network": 600,  # a download can stall on a slow mirror; 10 min before we call it hung.
    "slow": 3600,  # `slow` means genuinely long-running: a full-file scan, an hour to be safe.
    "pipeline": 900,  # most pipeline tests run in well under 15 min once the download is cached.
}


def _system_memory_gib() -> float | None:
    """Best-effort total physical RAM in GiB, or None if it can't be determined.

    Uses POSIX sysconf (available on Linux and macOS); returns None on platforms
    that don't expose it, in which case min_memory_gb-marked tests are NOT skipped.
    """
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / (1024**3)
    except (ValueError, AttributeError, OSError):
        return None


def pytest_addoption(parser):
    parser.addoption(
        "--network",
        action="store_true",
        default=False,
        help="Run tests that require live internet access",
    )
    parser.addoption(
        "--pipeline",
        action="store_true",
        default=False,
        help="Run tests that invoke Snakemake rules (requires babel_downloads/)",
    )
    parser.addoption(
        "--all",
        action="store_true",
        default=False,
        help="Run all tests (equivalent to --network --pipeline)",
    )
    parser.addoption(
        "--regenerate",
        action="store_true",
        default=False,
        help=(
            "By default, pipeline tests assume that intermediate files "
            "(in babel_outputs/intermediate/) are up-to-date and can be reused. "
            "Use --regenerate to force pipeline processing fixtures to re-run "
            "write_X_ids() even when their output files already exist."
        ),
    )
    # Pytest parses the command line once before it has loaded this file, and takes the value of an option it doesn't
    # know yet for a test path. So `--build-dir <path>` makes it load the conftest.py files above <path>, and if that is
    # inside another checkout of this repository, their options clash with these ("option names {'--network'} already
    # added"). With `=`, the value can't be mistaken for a path.
    parser.addoption(
        "--build-dir",
        default=None,
        help=(
            "A finished build directory (compendia/, reports/, ...) for pipeline tests that read a "
            "build's outputs rather than produce them. Defaults to config.yaml's output_directory; "
            "pass e.g. --build-dir=data/2026jul22, with the '=', to test a copy of a build's reports."
        ),
    )


def pytest_configure(config):
    # Auto-disable coverage when xdist workers are requested.
    # Markers are registered in pyproject.toml [tool.pytest.ini_options] — not here.
    # Combining pytest-cov with -n causes an OSError("cannot send (already closed?)")
    # from execnet during pytest_sessionfinish.  Setting no_cov here is equivalent to
    # passing --no-cov and takes effect before pytest-cov starts collecting data.
    try:
        n_workers = config.getoption("-n", default=None)
    except (ValueError, AttributeError):
        n_workers = None
    if n_workers is not None and str(n_workers) not in ("0", "no"):
        if hasattr(config.option, "no_cov") and not config.option.no_cov:
            config.option.no_cov = True
            print(  # noqa: T201
                "\nNOTE: coverage disabled automatically because -n was given "
                "(pytest-cov + pytest-xdist causes teardown errors; use --no-cov explicitly to suppress this message)."
            )


def pytest_collection_modifyitems(config, items):
    run_all = config.getoption("--all")
    skip_network = pytest.mark.skip(reason="pass --network (or --all) to run")
    skip_pipeline = pytest.mark.skip(reason="pass --pipeline (or --all) to run (and ensure babel_downloads/ exists)")
    # Check the marks themselves, not `name in item.keywords`: pytest also puts directory, module and
    # class names in keywords, so a keyword test would skip every test under tests/pipeline/ (or any
    # docs/ folder named `network` or `pipeline`) whatever its mark, unit tests included.
    # tests/meta/test_conftest_hooks.py checks this.
    for item in items:
        if item.get_closest_marker("network") and not run_all and not config.getoption("--network"):
            item.add_marker(skip_network)
        if item.get_closest_marker("pipeline") and not run_all and not config.getoption("--pipeline"):
            item.add_marker(skip_pipeline)

    # Skip tests that declare a minimum RAM requirement (@pytest.mark.min_memory_gb(n))
    # when this machine has less than that.  Prevents OOM/swap-thrash on small machines
    # (e.g. the ChEMBL pipeline tests bulk-load a ~17 GB TTL into an in-memory store).
    total_mem_gib = _system_memory_gib()
    if total_mem_gib is not None:
        for item in items:
            marker = item.get_closest_marker("min_memory_gb")
            if marker is None:
                continue
            required = marker.args[0] if marker.args else marker.kwargs.get("n")
            if required is None:
                raise ValueError(
                    f"{item.nodeid}: @pytest.mark.min_memory_gb requires an argument, e.g. min_memory_gb(128)"
                )

            if total_mem_gib < required:
                item.add_marker(
                    pytest.mark.skip(reason=f"needs >= {required} GiB RAM; this machine has {total_mem_gib:.1f} GiB")
                )

    for item in items:
        if item.get_closest_marker("timeout"):
            continue  # explicit override wins
        applicable = [seconds for mark_name, seconds in MARK_TIMEOUTS.items() if item.get_closest_marker(mark_name)]
        if applicable:
            item.add_marker(pytest.mark.timeout(max(applicable)))

    # When running with xdist, group all pipeline tests into one worker so that
    # large session-scoped fixtures (Mesh, UMLS, etc.) are only loaded once.
    # Each xdist worker has its own Python session, so without grouping N workers
    # would each load mesh.nt into RAM simultaneously, exhausting available memory.
    try:
        n_workers = config.getoption("-n", default=None)
    except (ValueError, AttributeError):
        n_workers = None
    if n_workers is not None and str(n_workers) not in ("0", "no"):
        pipeline_items = [item for item in items if item.get_closest_marker("pipeline")]
        if pipeline_items:
            for item in pipeline_items:
                item.add_marker(pytest.mark.xdist_group("pipeline"))
            print(  # noqa: T201
                f"\nNOTE: {len(pipeline_items)} pipeline test(s) grouped to a single xdist "
                "worker to prevent simultaneous mesh.nt loads (OOM risk with -n > 1)."
            )
