"""Tests for seed_tree() (src/utils/seed_tree.py), which starts one build's directory from another's."""

import os

import pytest

from src.utils.seed_tree import check_seed_target, seed_tree

# A small threshold so the tests can make a "large" file out of a few bytes.
LINK_MIN = 10


@pytest.fixture
def source(tmp_path):
    """A tree with a large file, a small file, nested directories, a symlink, and paths to skip."""
    root = tmp_path / "source"
    (root / "CHEBI").mkdir(parents=True)
    (root / "CHEBI" / "labels").write_text("x" * 100)  # large: hard-linked
    (root / "CHEBI" / "metadata.yaml").write_text("small")  # small: copied
    (root / "UMLS" / "2026AA").mkdir(parents=True)
    (root / "UMLS" / "MRCONSO.RRF").write_text("y" * 100)
    (root / "UMLS" / "2026AA" / "MRSAB.RRF").write_text("z" * 100)
    (root / "reports" / "slurm").mkdir(parents=True)
    (root / "reports" / "slurm" / "efficiency.csv").write_text("e" * 100)
    (root / "reports" / "kept.txt").write_text("k" * 100)
    (root / "config.yaml").write_text("c" * 100)
    os.symlink("CHEBI/labels", root / "latest-labels")
    os.symlink("CHEBI", root / "CHEBI-link")
    # An old modification time, so the test can tell a kept time from "now".
    for path in [root / "CHEBI" / "labels", root / "CHEBI" / "metadata.yaml", root / "CHEBI"]:
        os.utime(path, (1_000_000_000, 1_000_000_000))
    return root


@pytest.mark.unit
def test_seed_tree_links_large_files_copies_small_ones_and_skips(source, tmp_path):
    target = tmp_path / "target"

    stats = seed_tree(source, target, skip=["UMLS", "reports/slurm", "config.yaml"], link_min_bytes=LINK_MIN)

    # A large file is the same inode in both trees; a small one is a separate copy with the same content.
    assert (target / "CHEBI" / "labels").samefile(source / "CHEBI" / "labels")
    assert not (target / "CHEBI" / "metadata.yaml").samefile(source / "CHEBI" / "metadata.yaml")
    assert (target / "CHEBI" / "metadata.yaml").read_text() == "small"
    # Skipped paths are absent: a directory with everything under it, a nested directory, and a file.
    assert not (target / "UMLS").exists()
    assert not (target / "reports" / "slurm").exists()
    assert not (target / "config.yaml").exists()
    assert (target / "reports" / "kept.txt").exists()
    assert stats.skipped == ["UMLS", "config.yaml", "reports/slurm"]
    assert (stats.linked_files, stats.copied_files, stats.symlinks) == (2, 1, 2)
    assert stats.linked_bytes == 200


@pytest.mark.unit
def test_seed_tree_keeps_modification_times(source, tmp_path):
    # Snakemake decides what to rerun from these, so a seeded file must not look newer than it is.
    target = tmp_path / "target"
    seed_tree(source, target, link_min_bytes=LINK_MIN)

    for relative in ["CHEBI/labels", "CHEBI/metadata.yaml", "CHEBI"]:
        assert (target / relative).stat().st_mtime == 1_000_000_000, relative


@pytest.mark.unit
def test_seed_tree_recreates_symlinks_rather_than_following_them(source, tmp_path):
    target = tmp_path / "target"
    seed_tree(source, target, link_min_bytes=LINK_MIN)

    assert (target / "latest-labels").is_symlink()
    assert os.readlink(target / "latest-labels") == "CHEBI/labels"
    assert (target / "CHEBI-link").is_symlink()
    assert os.readlink(target / "CHEBI-link") == "CHEBI"


@pytest.mark.unit
def test_rewriting_a_linked_file_the_way_snakemake_does_leaves_the_source_alone(source, tmp_path):
    # Snakemake deletes a rule's declared outputs before rerunning it. Deleting the target's name and writing
    # the file again must not change the source's copy, which is what makes hard-linking outputs safe.
    target = tmp_path / "target"
    seed_tree(source, target, link_min_bytes=LINK_MIN)

    (target / "CHEBI" / "labels").unlink()
    (target / "CHEBI" / "labels").write_text("rebuilt")

    assert (source / "CHEBI" / "labels").read_text() == "x" * 100


@pytest.mark.unit
def test_seed_tree_copy_all_links_nothing(source, tmp_path):
    target = tmp_path / "target"
    stats = seed_tree(source, target, link_min_bytes=LINK_MIN, copy_all=True)

    assert stats.linked_files == 0
    assert not (target / "CHEBI" / "labels").samefile(source / "CHEBI" / "labels")
    assert (target / "CHEBI" / "labels").read_text() == "x" * 100


@pytest.mark.unit
def test_seed_tree_dry_run_counts_without_creating_anything(source, tmp_path):
    target = tmp_path / "target"
    stats = seed_tree(source, target, skip=["UMLS"], link_min_bytes=LINK_MIN, dry_run=True)

    assert not target.exists()
    assert stats.skipped == ["UMLS"]
    assert stats.linked_files == 4


@pytest.mark.unit
def test_check_seed_target_refuses_a_non_empty_target(source, tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    check_seed_target(source, target)  # An empty directory is fine.
    (target / "existing").write_text("from another build")

    with pytest.raises(FileExistsError, match="refusing to seed"):
        seed_tree(source, target)
    assert sorted(p.name for p in target.iterdir()) == ["existing"]


@pytest.mark.unit
def test_check_seed_target_refuses_nesting_and_a_missing_source(source, tmp_path):
    with pytest.raises(ValueError, match="inside the source"):
        check_seed_target(source, source / "CHEBI" / "variant")
    with pytest.raises(ValueError, match="inside the target"):
        check_seed_target(source / "CHEBI", source)
    with pytest.raises(FileNotFoundError):
        check_seed_target(tmp_path / "missing", tmp_path / "target")


@pytest.mark.unit
def test_check_seed_target_refuses_another_filesystem_unless_copying(source, tmp_path, monkeypatch):
    # A hard link cannot cross filesystems. Simulated by giving the source's stat a different device number.
    real_stat = type(source).stat
    source_resolved = source.resolve()

    def fake_stat(self, **kwargs):
        result = real_stat(self, **kwargs)
        if self == source_resolved:
            return os.stat_result((*result[:2], result.st_dev + 1, *result[3:]))
        return result

    monkeypatch.setattr(type(source), "stat", fake_stat)

    with pytest.raises(OSError, match="different filesystems"):
        check_seed_target(source, tmp_path / "target")
    check_seed_target(source, tmp_path / "target", copy_all=True)
