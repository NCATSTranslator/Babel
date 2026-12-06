"""Start one directory tree from another without copying its large files: the mechanics behind babel-seed-variant.

``seed_tree()`` recreates a source tree at a target, hard-linking the large files and copying the small ones, and
leaving out any paths it is told to skip. Modification times are kept, so a Snakemake run over the target sees
the files it inherited as exactly as up to date as they were in the source, and does not rebuild them.

The caller decides what to skip, and for a variant build that must be every file that would differ: Snakemake
rebuilds an output that is missing when something asks for it, or older than an input, but not one whose input is
merely missing. A tree seeded with stale outputs and without their inputs is, to Snakemake, already built.

Why large files are linked and small ones copied:

- A hard link costs no disk and no time, and a variant build shares hundreds of gigabytes of downloads and
  intermediates with the build it starts from.
- A hard link is also the same file. Snakemake deletes a rule's declared outputs before rerunning it, which unlinks
  the target's name and leaves the source's intact, so a declared output is safe to link. A file that a rule
  rewrites in place *without* declaring it (a side metadata file, a marker, a log) would be truncated in both
  trees. Those are small, so everything under ``link_min_bytes`` is copied instead.

Making the linked files read-only would turn the remaining risk into a loud error, but Snakemake treats an existing
read-only output as ``protected()`` and refuses to rerun the rule that writes it, so that isn't done.
"""

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

# Files at least this large are hard-linked; smaller ones are copied (see the module docstring for why). 64 MiB is
# far above any metadata, marker or log file a rule writes on the side, and far below the downloads, concords and
# compendia that make a copy expensive.
DEFAULT_LINK_MIN_BYTES = 64 * 1024 * 1024


@dataclass
class SeedStats:
    """What one ``seed_tree()`` call did, or with ``dry_run`` would do."""

    linked_files: int = 0
    linked_bytes: int = 0
    copied_files: int = 0
    copied_bytes: int = 0
    symlinks: int = 0
    # Skip paths that were found in the source, relative to it. A skip path that isn't here matched nothing.
    skipped: list[str] = field(default_factory=list)


def check_seed_target(source: Path, target: Path, *, copy_all: bool = False) -> None:
    """Raise unless ``target`` is somewhere ``seed_tree()`` can safely fill from ``source``.

    - ``source`` must be a directory.
    - ``target`` must not exist, or be an empty directory: seeding over an existing tree would mix two builds.
    - Neither may be inside the other.
    - Unless ``copy_all``, both must be on one filesystem, since a hard link cannot cross filesystems.
    """
    if not source.is_dir():
        raise FileNotFoundError(f"Source directory {source} does not exist.")
    source_resolved, target_resolved = source.resolve(), target.resolve()
    if source_resolved == target_resolved or source_resolved in target_resolved.parents:
        raise ValueError(f"Target {target} is inside the source {source}.")
    if target_resolved in source_resolved.parents:
        raise ValueError(f"Source {source} is inside the target {target}.")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise FileExistsError(f"Target {target} already exists and is not an empty directory; refusing to seed it.")

    if not copy_all:
        # The target may not exist yet, so compare against its nearest existing ancestor.
        existing = target_resolved
        while not existing.exists():
            existing = existing.parent
        if existing.stat().st_dev != source_resolved.stat().st_dev:
            raise OSError(
                f"{source} and {target} are on different filesystems, so files cannot be hard-linked between them. "
                "Put the target on the same filesystem, or copy everything instead."
            )


def seed_tree(
    source: Path,
    target: Path,
    *,
    skip: tuple[str, ...] | list[str] = (),
    link_min_bytes: int = DEFAULT_LINK_MIN_BYTES,
    copy_all: bool = False,
    dry_run: bool = False,
) -> SeedStats:
    """Recreate ``source`` at ``target``, hard-linking large files, copying small ones, and omitting ``skip``.

    :param source: The tree to start from.
    :param target: Where to recreate it. Checked with ``check_seed_target()``.
    :param skip: Paths relative to ``source``, as POSIX strings (``"UMLS"``, ``"reports/slurm"``), to leave out.
        A directory is left out with everything under it.
    :param link_min_bytes: Files at least this large are hard-linked; smaller ones are copied.
    :param copy_all: Copy every file. For a target on another filesystem.
    :param dry_run: Count what would be done without creating anything.
    :return: Counts of what was linked, copied and skipped.
    """
    source, target = Path(source), Path(target)
    check_seed_target(source, target, copy_all=copy_all)
    skip_paths = {Path(s) for s in skip}
    stats = SeedStats()
    # Directory times are set after the walk: creating entries in a directory updates its mtime, and Snakemake
    # reads a directory() output's mtime.
    directories = []

    for dirpath, dirnames, filenames in os.walk(source):
        relative_dir = Path(dirpath).relative_to(source)
        target_dir = target / relative_dir
        if not dry_run:
            target_dir.mkdir(parents=True, exist_ok=True)
        directories.append((Path(dirpath), target_dir))

        kept_dirnames = []
        for name in sorted(dirnames):
            relative = relative_dir / name
            if relative in skip_paths:
                stats.skipped.append(relative.as_posix())
            elif (Path(dirpath) / name).is_symlink():
                # os.walk lists a symlink to a directory here and doesn't descend into it. Recreate the link.
                _copy_symlink(Path(dirpath) / name, target_dir / name, stats, dry_run)
            else:
                kept_dirnames.append(name)
        dirnames[:] = kept_dirnames

        for name in sorted(filenames):
            relative = relative_dir / name
            source_file = Path(dirpath) / name
            if relative in skip_paths:
                stats.skipped.append(relative.as_posix())
            elif source_file.is_symlink():
                _copy_symlink(source_file, target_dir / name, stats, dry_run)
            else:
                size = source_file.stat().st_size
                if copy_all or size < link_min_bytes:
                    stats.copied_files += 1
                    stats.copied_bytes += size
                    if not dry_run:
                        shutil.copy2(source_file, target_dir / name)  # copy2 keeps the modification time.
                else:
                    stats.linked_files += 1
                    stats.linked_bytes += size
                    if not dry_run:
                        os.link(source_file, target_dir / name)

    if not dry_run:
        for source_dir, target_dir in reversed(directories):
            shutil.copystat(source_dir, target_dir)
    stats.skipped.sort()
    return stats


def _copy_symlink(source_link: Path, target_link: Path, stats: SeedStats, dry_run: bool) -> None:
    """Recreate a symlink with the same target text, rather than following it."""
    stats.symlinks += 1
    if not dry_run:
        os.symlink(os.readlink(source_link), target_link)
