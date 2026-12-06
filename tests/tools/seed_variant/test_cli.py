"""Tests for babel-seed-variant (src/tools/seed_variant/cli.py)."""

import re

import pytest
import yaml

from src.datahandlers.umls import UMLS_DERIVED_DOWNLOAD_DIRECTORIES
from src.tools.seed_variant import cli
from src.util import get_repo_root

BASE_CONFIG = {
    "download_directory": "babel_downloads",
    "intermediate_directory": "babel_outputs/intermediate",
    "output_directory": "babel_outputs",
    "tmp_directory": "babel_downloads/tmp",
    "umls": {"subset": "full"},
}
OVERLAY = {
    "download_directory": "babel_downloads_level0",
    "intermediate_directory": "babel_outputs_level0/intermediate",
    "output_directory": "babel_outputs_level0",
    "tmp_directory": "babel_downloads_level0/tmp",
    "umls": {"subset": "level-0"},
}

# What Snakemake would rebuild if the UMLS download changed, as it prints them: relative to the repository root.
PENDING = {
    "babel_downloads/UMLS/MRCONSO.RRF",
    "babel_downloads/SNOMEDCT/labels",
    "babel_outputs/intermediate/anatomy/ids/UMLS",
    "babel_outputs/compendia/Cell.txt",
    "babel_outputs/reports/all_done",
    "babel_outputs/compendia/NotBuiltYet.txt",
}

# Big enough to be hard-linked at --link-min-mb 1.
LARGE = "x" * (1024 * 1024)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A stand-in repository root holding a config.yaml, an overlay, and a finished base build."""
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(BASE_CONFIG))
    (tmp_path / "level-0.yaml").write_text(yaml.safe_dump(OVERLAY))
    files = {
        "babel_downloads/CHEBI/labels": LARGE,
        "babel_downloads/UMLS/MRCONSO.RRF": LARGE,
        "babel_downloads/SNOMEDCT/labels": LARGE,
        "babel_downloads/tmp/scratch": LARGE,
        "babel_outputs/intermediate/chemicals/concords/UNICHEM": LARGE,
        "babel_outputs/compendia/Cell.txt": LARGE,
        "babel_outputs/compendia/CellLine.txt": LARGE,
        "babel_outputs/intermediate/anatomy/ids/UMLS": LARGE,
        "babel_downloads/MESH/labels": LARGE,
        "babel_outputs/benchmarks/chemical_compendia.tsv": "s\n",
        "babel_outputs/logs/job.err": "log\n",
        "babel_outputs/reports/slurm/efficiency.csv": "e\n",
        "babel_outputs/config.yaml": "copy\n",
        "babel_outputs/reports/all_done": "done\n",
    }
    for relative, content in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    monkeypatch.setattr(cli, "get_repo_root", lambda: tmp_path)
    # Stands in for `snakemake --forcerun download_umls --summary`, which needs the real workflow.
    monkeypatch.setattr(cli, "fetch_outputs_pending_after_forcerun", lambda rules, workdir: set(PENDING))
    return tmp_path


def run(repo, *extra):
    return cli.main(["--overlay", str(repo / "level-0.yaml"), "--link-min-mb", "1", *extra])


@pytest.mark.unit
def test_seeds_what_does_not_depend_on_umls_and_leaves_out_what_does(repo, capsys):
    assert run(repo, "--list-left-out") == 0

    downloads, outputs = repo / "babel_downloads_level0", repo / "babel_outputs_level0"
    # Not downstream of UMLS: shared with the base build, as one file.
    assert (downloads / "CHEBI" / "labels").samefile(repo / "babel_downloads" / "CHEBI" / "labels")
    assert (downloads / "MESH" / "labels").exists()
    assert (outputs / "intermediate/chemicals/concords/UNICHEM").samefile(
        repo / "babel_outputs/intermediate/chemicals/concords/UNICHEM"
    )
    assert (outputs / "compendia" / "CellLine.txt").exists()
    # Downstream of UMLS, by Snakemake's account: absent, so the variant has to build its own.
    assert not (outputs / "compendia" / "Cell.txt").exists()
    assert not (outputs / "intermediate/anatomy/ids/UMLS").exists()
    assert not (outputs / "reports" / "all_done").exists()
    # The UMLS-derived download directories whole, and scratch space.
    assert not (downloads / "UMLS").exists()
    assert not (downloads / "SNOMEDCT").exists()
    assert not (downloads / "tmp").exists()
    # Nothing that describes the base build's run.
    for relative in ["benchmarks", "logs", "reports/slurm", "config.yaml"]:
        assert not (outputs / relative).exists(), relative

    out = capsys.readouterr().out
    assert "  left out: babel_outputs/compendia/Cell.txt" in out
    assert "  left out: babel_downloads/UMLS\n" in out
    assert f"BABEL_CONFIG_OVERLAY={repo / 'level-0.yaml'} uv run snakemake -n" in out


@pytest.mark.unit
def test_dry_run_creates_nothing(repo, capsys):
    assert run(repo, "--dry-run") == 0

    assert not (repo / "babel_downloads_level0").exists()
    assert not (repo / "babel_outputs_level0").exists()
    assert "Would seed babel_downloads_level0 from babel_downloads" in capsys.readouterr().out


@pytest.mark.unit
def test_refuses_an_unfinished_base_build_unless_told(repo):
    (repo / "babel_outputs" / "reports" / "all_done").unlink()

    with pytest.raises(SystemExit, match="unfinished or still running"):
        run(repo)
    assert not (repo / "babel_downloads_level0").exists()

    assert run(repo, "--allow-unfinished") == 0
    assert (repo / "babel_downloads_level0" / "CHEBI" / "labels").exists()


@pytest.mark.unit
def test_refuses_before_seeding_anything_when_one_target_exists(repo):
    # The output directory is checked before the download directory is seeded, so a refusal leaves no half-seeded
    # pair behind.
    existing = repo / "babel_outputs_level0" / "compendia"
    existing.mkdir(parents=True)
    (existing / "Cell.txt").write_text("an earlier Level 0 build")

    with pytest.raises(FileExistsError):
        run(repo)
    assert not (repo / "babel_downloads_level0").exists()
    assert (existing / "Cell.txt").read_text() == "an earlier Level 0 build"


@pytest.mark.unit
def test_plan_seeds_refuses_an_overlay_that_shares_a_directory_with_the_base():
    variant = {**BASE_CONFIG, **OVERLAY, "download_directory": BASE_CONFIG["download_directory"]}
    with pytest.raises(ValueError, match="does not change download_directory"):
        cli.plan_seeds(BASE_CONFIG, variant, set())


@pytest.mark.unit
def test_plan_seeds_refuses_an_intermediate_directory_outside_the_output_directory():
    variant = {**BASE_CONFIG, **OVERLAY, "intermediate_directory": "elsewhere/intermediate"}
    with pytest.raises(ValueError, match="is not inside"):
        cli.plan_seeds(BASE_CONFIG, variant, set())


@pytest.mark.unit
def test_checked_in_level_0_overlay_plans_cleanly():
    base, variant = cli.read_base_and_variant_configs(get_repo_root() / "config" / "level-0.yaml", get_repo_root())
    pending = {"babel_outputs/intermediate/gene/ids/UMLS", "babel_downloads/UMLS/labels", "elsewhere/ignored"}
    seeds = cli.plan_seeds(base, variant, pending)

    assert [(source, target) for source, target, _ in seeds] == [
        ("babel_downloads", "babel_downloads_level0"),
        ("babel_outputs", "babel_outputs_level0"),
    ]
    assert seeds[0][2] == ["UMLS", "SNOMEDCT", "tmp", "UMLS/labels"]
    assert seeds[1][2] == [*cli.OUTPUT_SKIP, "intermediate/gene/ids/UMLS"]


@pytest.mark.unit
def test_umls_derived_download_directories_are_the_ones_the_umls_rules_write():
    # If rule download_umls or get_umls_labels_and_synonyms starts writing under another download directory,
    # that directory holds UMLS content too and babel-seed-variant must leave it out of a variant build.
    snakefile = (get_repo_root() / "src" / "snakefiles" / "datacollect.snakefile").read_text()
    written = set()
    for rule in ("download_umls", "get_umls_labels_and_synonyms"):
        body = re.search(rf"^rule {rule}:\n(.*?)(?=^rule |\Z)", snakefile, re.MULTILINE | re.DOTALL).group(1)
        outputs = body.split("output:", 1)[1].split("benchmark:", 1)[0]
        written.update(re.findall(r'config\["download_directory"\] \+ "/([^/"]+)/', outputs))

    assert written == set(UMLS_DERIVED_DOWNLOAD_DIRECTORIES)
