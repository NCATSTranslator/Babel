"""Tests for src/utils/snakemake_summary.py, and for the whole seeding approach on a miniature workflow."""

import os
import subprocess
import sys

import pytest

from src.utils.seed_tree import seed_tree
from src.utils.snakemake_summary import fetch_outputs_pending_after_forcerun, parse_summary, pending_outputs

SUMMARY = (
    "output_file\tdate\trule\tlog-file(s)\tstatus\tplan\n"
    "outputs/dep.txt\tSat Dec  5 18:50:18 2026\tdep\t\tok\tupdate pending\n"
    "downloads/UMLS/MRCONSO.RRF\tSat Dec  5 18:50:16 2026\tdownload_umls\t\tok\tupdate pending\n"
    "downloads/CHEBI/labels\tSat Dec  5 18:50:15 2026\tdownload_other\t\tok\tno update\n"
)


@pytest.mark.unit
def test_parse_summary_and_pending_outputs():
    rows = parse_summary(SUMMARY)

    assert [row["rule"] for row in rows] == ["dep", "download_umls", "download_other"]
    assert pending_outputs(rows, ["download_umls"]) == {"outputs/dep.txt", "downloads/UMLS/MRCONSO.RRF"}


@pytest.mark.unit
def test_parse_summary_raises_without_a_header():
    with pytest.raises(ValueError, match="No `output_file` header"):
        parse_summary("MissingRuleException: something went wrong\n")


@pytest.mark.unit
def test_pending_outputs_raises_when_a_forced_rule_has_nothing_to_rebuild():
    # An empty answer would be read as "nothing depends on it", and everything would be inherited.
    with pytest.raises(ValueError, match="download_umlz"):
        pending_outputs(parse_summary(SUMMARY), ["download_umlz"])


# A workflow with the shape that matters: a download whose content differs between the two builds, a download
# that doesn't, one rule downstream of only the shared download, and one downstream of both. The directories and
# the "subset" come from the VARIANT environment variable, standing in for a config overlay. Both `run:` rules
# write with open(..., "w"), which truncates in place: the case a hard-linked output has to survive.
#
# The two tests that use it run Snakemake for real, two or three times each, so they take several seconds apiece:
# slow for unit tests, but they are the only check that Snakemake treats a seeded tree the way
# babel-seed-variant assumes, and a Snakemake upgrade is exactly when that could change.
MINI_SNAKEFILE = """
import os

V = os.environ.get("VARIANT", "")
DL, OUT = "downloads" + V, "outputs" + V

rule all:
    input: OUT + "/dep.txt", OUT + "/indep.txt"
    output: OUT + "/all_done"
    shell: "echo done > {output}"

rule download_umls:
    output: DL + "/UMLS/MRCONSO.RRF"
    params: subset="level-0" if V else "full"
    shell: "echo {params.subset} > {output}"

rule download_other:
    output: DL + "/CHEBI/labels"
    shell: "echo chebi > {output}"

rule indep:
    input: DL + "/CHEBI/labels"
    output: OUT + "/indep.txt"
    run:
        with open(output[0], "w") as f:
            f.write(open(input[0]).read())

rule dep:
    input: DL + "/UMLS/MRCONSO.RRF", OUT + "/indep.txt"
    output: OUT + "/dep.txt"
    run:
        with open(output[0], "w") as f:
            f.write("".join(open(i).read() for i in input))
"""


def snakemake(workdir, *args, variant=""):
    env = {**os.environ, "VARIANT": variant}
    command = [sys.executable, "-m", "snakemake", "--cores", "1", "--scheduler", "greedy", *args]
    return subprocess.run(command, cwd=workdir, env=env, capture_output=True, text=True, check=True)


def seed_variant(workdir, pending):
    """Seed the variant's two directories, leaving out `pending` (paths relative to workdir) and UMLS/."""
    for directory, extra_skip in (("downloads", ["UMLS"]), ("outputs", [])):
        skip = extra_skip + [p.split("/", 1)[1] for p in pending if p.startswith(directory + "/")]
        seed_tree(workdir / directory, workdir / (directory + "_v"), skip=skip, link_min_bytes=0)


@pytest.mark.unit
def test_a_seeded_variant_rebuilds_what_is_downstream_and_leaves_the_base_build_alone(tmp_path):
    (tmp_path / "Snakefile").write_text(MINI_SNAKEFILE)
    snakemake(tmp_path)
    assert (tmp_path / "outputs" / "dep.txt").read_text() == "full\nchebi\n"
    base_mtimes = {path: path.stat().st_mtime_ns for path in tmp_path.rglob("*") if path.is_file()}

    pending = fetch_outputs_pending_after_forcerun(["download_umls"], tmp_path)
    assert pending == {"downloads/UMLS/MRCONSO.RRF", "outputs/dep.txt", "outputs/all_done"}
    seed_variant(tmp_path, pending)

    snakemake(tmp_path, variant="_v")

    # The variant built its own download and everything downstream of it...
    assert (tmp_path / "outputs_v" / "dep.txt").read_text() == "level-0\nchebi\n"
    # ...kept what was not downstream, still as the base build's own file...
    assert (tmp_path / "outputs_v" / "indep.txt").samefile(tmp_path / "outputs" / "indep.txt")
    assert (tmp_path / "downloads_v" / "CHEBI" / "labels").samefile(tmp_path / "downloads" / "CHEBI" / "labels")
    # ...and left every one of the base build's files as it was, unwritten.
    assert (tmp_path / "outputs" / "dep.txt").read_text() == "full\nchebi\n"
    assert {path: path.stat().st_mtime_ns for path in base_mtimes} == base_mtimes


@pytest.mark.unit
def test_a_variant_seeded_with_everything_rebuilds_nothing(tmp_path):
    # Why babel-seed-variant leaves the downstream outputs out rather than seeding them and counting on the
    # variant's newer download: Snakemake does not rebuild an output because an input of it is missing. A variant
    # seeded with every output, and only the UMLS download left out, is "up to date" -- and is the base build.
    (tmp_path / "Snakefile").write_text(MINI_SNAKEFILE)
    snakemake(tmp_path)
    seed_variant(tmp_path, pending=set())

    result = snakemake(tmp_path, "-n", variant="_v")

    assert "Nothing to be done" in result.stdout + result.stderr
    assert (tmp_path / "outputs_v" / "dep.txt").read_text() == "full\nchebi\n"
    assert not (tmp_path / "downloads_v" / "UMLS").exists()
