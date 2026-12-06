"""``babel-seed-variant`` — start a variant build from a finished build's files, so it rebuilds only what differs.

A variant build is ``config.yaml`` with an overlay laid over it (``src/utils/config_overlay.py``); the UMLS Level 0
build, ``config/level-0.yaml``, is the one that exists. It has its own download and output directories, and built
from nothing it would repeat every download and every rule of the build it is a variant of. This tool fills those
directories from the base build's instead::

    uv run babel-seed-variant --overlay config/level-0.yaml --dry-run
    uv run babel-seed-variant --overlay config/level-0.yaml
    BABEL_CONFIG_OVERLAY=config/level-0.yaml uv run snakemake -n      # what will be rebuilt
    BABEL_CONFIG_OVERLAY=config/level-0.yaml uv run snakemake --cores N

The base build's files that depend on what the overlay changes are left out, so the variant never holds a file
built from the base build's UMLS. Which files those are is Snakemake's answer, not a list kept here:
``snakemake --forcerun download_umls --summary`` names every output it would rebuild if the UMLS download changed
(``src/utils/snakemake_summary.py``). The UMLS-derived download directories are left out whole. With those files
missing, an ordinary Snakemake run of the variant has to download its own UMLS and rebuild everything downstream
of it, and reuses the rest. Everything else is hard-linked if large and copied if small, with its modification
time kept (``src/utils/seed_tree.py`` says why).

Leaving the files out, rather than seeding everything and relying on the new download being newer, matters:
Snakemake does not rebuild an output merely because one of its inputs is missing, so a variant seeded with the base
build's compendia would report "Nothing to be done" and be the base build under another name.
"""

import argparse
import sys
from pathlib import Path

import yaml

from src.datahandlers.umls import UMLS_DERIVED_DOWNLOAD_DIRECTORIES
from src.util import get_repo_root
from src.utils.config_overlay import CONFIG_OVERLAY_ENV, deep_merge
from src.utils.seed_tree import DEFAULT_LINK_MIN_BYTES, SeedStats, check_seed_target, seed_tree
from src.utils.snakemake_summary import fetch_outputs_pending_after_forcerun

# The rules whose output the Level 0 overlay changes: umls.subset is read only by rule download_umls. Everything
# downstream of them is rebuilt in the variant. An overlay that changes another setting needs the rules that read
# that setting named with --rerun-from.
DEFAULT_RERUN_FROM = ["download_umls"]

# Paths under the output directory that describe one run rather than being built from its inputs, so a variant
# must not inherit them: SLURM logs and efficiency reports, per-rule benchmarks (which would otherwise report the
# base build's timings for the variant), and the copies of the configuration that rule all writes.
OUTPUT_SKIP = ["logs", "benchmarks", "reports/slurm", "config.yaml", "config.effective.yaml"]

# The marker rule all writes last. Its absence means the base build is unfinished or still running, and a file
# being written while it is linked would be shared half-written.
BASE_BUILD_FINISHED_MARKER = "reports/all_done"


def read_base_and_variant_configs(overlay_path: Path, repo_root: Path) -> tuple[dict, dict]:
    """``config.yaml`` as checked in, and the same with the overlay laid over it.

    Reads the files directly rather than through ``get_config()``, which would already have merged whatever
    ``BABEL_CONFIG_OVERLAY`` names into the base.
    """
    with open(repo_root / "config.yaml") as f:
        base = yaml.safe_load(f)
    with open(overlay_path) as f:
        overlay = yaml.safe_load(f)
    if not isinstance(overlay, dict):
        raise ValueError(f"Overlay {overlay_path} must be a YAML mapping.")
    return base, deep_merge(base, overlay)


def relative_inside(child: str, parent: str) -> str | None:
    """``child`` as a POSIX path relative to ``parent`` if it is inside it, else None. Both are config paths."""
    try:
        return Path(child).relative_to(Path(parent)).as_posix()
    except ValueError:
        return None


def plan_seeds(base: dict, variant: dict, pending_outputs: set[str]) -> list[tuple[str, str, list[str]]]:
    """The ``(source, target, skip)`` trees to seed for ``variant`` from ``base``.

    :param pending_outputs: The base build's output files that must not be inherited, as paths relative to the
        repository root: what ``fetch_outputs_pending_after_forcerun()`` returns.

    Raises if the variant shares a directory with the base (there would be nothing to seed, and the variant would
    overwrite the base), or if either keeps its intermediate directory outside its output directory, which this
    tool does not seed separately.
    """
    for key in ("download_directory", "output_directory"):
        if base[key] == variant[key]:
            raise ValueError(f"The overlay does not change {key} ({base[key]!r}); a variant needs its own.")
    for config, name in ((base, "config.yaml"), (variant, "the overlay")):
        if relative_inside(config["intermediate_directory"], config["output_directory"]) is None:
            raise ValueError(
                f"intermediate_directory ({config['intermediate_directory']!r}) in {name} is not inside "
                f"output_directory ({config['output_directory']!r}); babel-seed-variant seeds it as part of that."
            )

    # The UMLS-derived directories whole, not only the files Snakemake knows about: UMLS/ also holds the
    # downloaded zip and the unpacked release, which no rule declares.
    download_skip = list(UMLS_DERIVED_DOWNLOAD_DIRECTORIES)
    # Scratch space, usually inside the download directory: nothing in it outlives the rule that wrote it.
    tmp_inside_downloads = relative_inside(base["tmp_directory"], base["download_directory"])
    if tmp_inside_downloads is not None:
        download_skip.append(tmp_inside_downloads)
    output_skip = list(OUTPUT_SKIP)

    for path in sorted(pending_outputs):
        # The output directory is tried first: the intermediate directory is inside it, and so could a download
        # directory be.
        for directory, skip in ((base["output_directory"], output_skip), (base["download_directory"], download_skip)):
            relative = relative_inside(path, directory)
            if relative is not None:
                skip.append(relative)
                break

    return [
        (base["download_directory"], variant["download_directory"], download_skip),
        (base["output_directory"], variant["output_directory"], output_skip),
    ]


def describe(stats: SeedStats, source: str, target: str, dry_run: bool) -> str:
    gib = 1024**3
    verb = "Would seed" if dry_run else "Seeded"
    return (
        f"{verb} {target} from {source}: "
        f"{stats.linked_files} files hard-linked ({stats.linked_bytes / gib:.1f} GiB), "
        f"{stats.copied_files} copied ({stats.copied_bytes / gib:.1f} GiB), "
        f"{stats.symlinks} symlinks recreated; "
        f"{len(stats.skipped)} paths left out for the variant to build itself."
    )


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="babel-seed-variant", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--overlay", required=True, type=Path, help="The variant's overlay file, e.g. config/level-0.yaml."
    )
    parser.add_argument("--dry-run", action="store_true", help="Report what would be seeded without creating anything.")
    parser.add_argument(
        "--copy",
        action="store_true",
        help="Copy every file rather than hard-linking the large ones. Needed when the variant's directories "
        "are on another filesystem; costs the disk and the time of a full copy.",
    )
    parser.add_argument(
        "--link-min-mb",
        type=int,
        default=DEFAULT_LINK_MIN_BYTES // (1024 * 1024),
        help="Hard-link files at least this many MiB and copy smaller ones (default: %(default)s).",
    )
    parser.add_argument(
        "--allow-unfinished",
        action="store_true",
        help=f"Seed from a base build that has no {BASE_BUILD_FINISHED_MARKER}. Only safe when nothing is "
        "writing to the base build's directories.",
    )
    parser.add_argument(
        "--rerun-from",
        nargs="+",
        default=DEFAULT_RERUN_FROM,
        metavar="RULE",
        help="The rules whose output the overlay changes. The base build's outputs of these rules, and of "
        "everything downstream of them, are left out (default: %(default)s, for a UMLS subset).",
    )
    parser.add_argument(
        "--list-left-out",
        action="store_true",
        help="Also print every path left out, one per line.",
    )
    args = parser.parse_args(argv)

    repo_root = get_repo_root()
    base, variant = read_base_and_variant_configs(args.overlay, repo_root)
    seeds = plan_seeds(base, variant, fetch_outputs_pending_after_forcerun(args.rerun_from, repo_root))

    finished_marker = repo_root / base["output_directory"] / BASE_BUILD_FINISHED_MARKER
    if not args.allow_unfinished and not finished_marker.exists():
        raise SystemExit(
            f"{finished_marker} does not exist, so the base build is unfinished or still running. Seeding from a "
            "build that is still writing files would share half-written ones. Wait for it, or pass "
            "--allow-unfinished if nothing is writing to its directories."
        )

    # Check every target before touching any, so a refusal never leaves one tree seeded and the other not.
    for source, target, _ in seeds:
        check_seed_target(repo_root / source, repo_root / target, copy_all=args.copy)

    for source, target, skip in seeds:
        stats = seed_tree(
            repo_root / source,
            repo_root / target,
            skip=skip,
            link_min_bytes=args.link_min_mb * 1024 * 1024,
            copy_all=args.copy,
            dry_run=args.dry_run,
        )
        print(describe(stats, source, target, args.dry_run))
        if args.list_left_out:
            for path in stats.skipped:
                print(f"  left out: {source}/{path}")

    if not args.dry_run:
        print(
            "\nNext, see what the variant build will run, then run it:\n"
            f"  {CONFIG_OVERLAY_ENV}={args.overlay} uv run snakemake -n\n"
            f"  {CONFIG_OVERLAY_ENV}={args.overlay} uv run snakemake --cores N"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
