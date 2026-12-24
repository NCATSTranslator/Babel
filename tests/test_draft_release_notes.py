"""Tests for the release-note drafting script (``releases/scripts/draft_release_notes.py``).

Covers the two parts that are easy to get quietly wrong: which PRs are folded away as routine, and
the number formatting in the `Summary of changes` table (a dropped `\\-` escape or a mis-shaped
from-zero row is invisible until the published note renders).
"""

import http.client
import importlib.util
import json
import subprocess
import sys

import pytest

from src.util import get_repo_root

_SCRIPT = get_repo_root() / "releases" / "scripts" / "draft_release_notes.py"


def _load_module():
    """Import the script by path: `releases/` is deliberately not a package under `src/`."""
    spec = importlib.util.spec_from_file_location("draft_release_notes", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


drn = _load_module()


def _pr(title, author="gaurav", number=1, title_known=True):
    return drn.PullRequest("Babel", "NCATSTranslator/Babel", number, title, author, title_known)


@pytest.mark.unit
@pytest.mark.parametrize(
    "title,author,expected",
    [
        # Real changes a consumer should read about.
        ("Add MP, kept disjoint from HP, with an xref allowlist and HP/MP taxa", "gaurav", False),
        ("Type DrugBank foods as biolink:Food, extracts as ComplexMolecularMixture (#828)", "gaurav", False),
        # "Update" alone is substantive; only "Update <dep> requirement from ..." is routine.
        ("Update node_normalizer/server.py to return a 400", "gaurav", False),
        # Routine: version increments, dependency bumps, merge commits, and anything from a bot.
        ("Increment version to Babel v1.17", "gaurav", True),
        ("Incremented version to v1.6.2", "gaurav", True),
        ("build(deps-dev): bump snakefmt from 2.0.2 to 2.0.3", "dependabot[bot]", True),
        ("Update setuptools requirement from >=64 to >=83.0.0", "gaurav", True),
        ("Upgraded packages using `uv sync --upgrade`", "gaurav", True),
        ("Merge pull request #123 from NCATSTranslator/some-branch", "gaurav", True),
        ("Something a bot did that we cannot pattern-match", "dependabot[bot]", True),
    ],
)
def test_routine_classification(title, author, expected):
    assert _pr(title, author).is_routine is expected


@pytest.mark.unit
def test_a_pr_with_no_known_title_is_never_routine():
    """A merge commit's subject matches ROUTINE_TITLE_PATTERNS, but it describes how the PR was
    merged, not what it did.

    Babel squash-merges, so every PR arrives with its real title; NodeNorm and NameRes need not, and
    folding a substantive service change into the collapsed "routine" section is how it gets skipped
    during triage. Unknown is a reason to look, not to fold away -- but a bot's merge commit is
    still a bot's.
    """
    merge_subject = "Merge pull request #472 from TranslatorSRI/remove-redundant-ensembl-id-code"
    assert _pr(merge_subject, title_known=False).is_routine is False
    assert _pr(merge_subject, title_known=True).is_routine is True
    assert _pr(merge_subject, author="dependabot[bot]", title_known=False).is_routine is True


@pytest.mark.unit
def test_a_repository_with_no_baseline_version_gets_a_visible_todo():
    """A repository whose PR range can't be derived must say so, not vanish from the checklist.

    The manifest entries from 2025mar31 back predate the practice of recording NodeNorm/NameRes
    versions, so drafting against one of those leaves a repository with no baseline. An omitted
    section reads as "nothing changed there", which is exactly what this checklist exists to stop.
    """
    reason = "`releases/releases.yaml` records no baseline NameRes version for the previous release."
    lines = drn.pull_request_sections({"Babel": [_pr("Something real")], "NameRes": reason})
    text = "\n".join(lines)

    assert "### NameRes (range unknown)" in text
    assert f"_TODO: {reason}_" in text
    assert "### Babel (1 PRs)" in text


@pytest.mark.unit
def test_version_bumps_flag_a_key_the_baseline_config_lacks():
    """A version key added since the baseline (mesh_year, #1144) must not silently drop out of the note."""
    bullets = drn.version_bump_bullets(
        {"umls_version": "2025AB", "rxnorm_version": "01062025"},
        {"umls_version": "2026AA", "rxnorm_version": "01062025", "mesh_year": "2026"},
        "babel-1.18",
    )
    assert bullets[0] == "- Updated UMLS from 2025AB to 2026AA."
    assert len(bullets) == 2
    assert "MeSH 2026" in bullets[1] and "`babel-1.18` has no `mesh_year`" in bullets[1]


@pytest.mark.unit
@pytest.mark.parametrize(
    "current, expected",
    [
        ("v4.4.3", []),
        ("v4.6.0", ["- Updated the Biolink Model from v4.4.3 to v4.6.0."]),
    ],
)
def test_version_bumps_read_a_bare_baseline_biolink_version_as_its_tag(current, expected):
    """config.yaml at the 2026jul22 tag and earlier has biolink_version without its v."""
    previous = drn.read_config_versions('biolink_version: "4.4.3"\n')
    assert drn.version_bump_bullets(previous, {"biolink_version": current}, "2026jul22") == expected


@pytest.mark.unit
def test_read_config_versions_leaves_a_biolink_commit_alone():
    sha = "1" * 40
    assert drn.read_config_versions(f'biolink_version: "{sha}"\n') == {"biolink_version": sha}


@pytest.mark.unit
def test_pull_request_markdown_is_an_unchecked_checklist_item():
    line = _pr("Add MP, kept disjoint from HP", number=886).as_markdown()
    assert line == (
        "- [ ] [Babel #886](https://github.com/NCATSTranslator/Babel/pull/886) — Add MP, kept disjoint from HP (@gaurav)"
    )


@pytest.mark.unit
def test_summary_of_changes_formats_every_kind_of_row(tmp_path):
    """A growing row, a shrinking row, an unchanged row and a from-zero row."""
    tables = tmp_path / "reports" / "tables"
    tables.mkdir(parents=True)
    (tables / "prefix_comparison_overall.csv").write_text(
        "Metric,Previous,Current,Absolute change,Percent change\n"
        "All CURIEs,688983999,605864191,-83119808,-12.1%\n"
        "All cliques (approx),490293340,388490111,-101803229,-20.8%\n"
        "AnatomicalEntity CURIEs,249584,252287,2703,+1.1%\n"
        "CellLine CURIEs,38810,38810,0,+0.0%\n"
        "Food CURIEs,0,932,932,NEW\n"
    )

    table = drn.summary_of_changes(tmp_path, "2025sep1", "2026jul22")
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in table.splitlines()]

    assert rows[0] == ["Filename", "2025sep1", "2026jul22", "Diff", "% Diff"]
    # "All CURIEs"/"All cliques" are renamed to the labels the published notes have always used.
    assert rows[2] == ["Count of CURIEs in all files", "688,983,999", "605,864,191", "\\-83,119,808", "\\-12.1%"]
    # The source metric is `All cliques (approx)` -- a HyperLogLog estimate, ~2% out. 2026jul22's
    # table says 388,490,111 where the exact `clique_count` in its summary JSON is 398,671,998, so
    # the label has to keep saying so.
    assert rows[3][0] == "Count of cliques in all files (approx)"
    assert rows[4] == ["AnatomicalEntity", "249,584", "252,287", "+2,703", "+1.1%"]
    # An unchanged row is a bare "0", not "+0".
    assert rows[5] == ["CellLine", "38,810", "38,810", "0", "+0.0%"]
    # A compendium that did not exist before reads as Infinity%, matching 2025mar31.md's CellLine row.
    assert rows[6] == ["Food", "0", "932", "+932", "Infinity%"]


@pytest.mark.unit
def test_summary_of_changes_labels_the_baseline_the_build_actually_used(tmp_path, capsys):
    """The baseline column must name the release the *numbers* came from.

    The caller passes the manifest's nearest earlier deployed release, but the CSV was produced
    against whatever `previous_release` was pinned in config.yaml at build time. Those agree today
    and nothing enforces it: a build pinned to 2025mar31 would publish 2025mar31's numbers under a
    2025sep1 heading, with no way to tell from the note.
    """
    tables = tmp_path / "reports" / "tables"
    tables.mkdir(parents=True)
    (tables / "prefix_comparison_overall.csv").write_text(
        "Metric,Previous,Current,Absolute change,Percent change\nAll CURIEs,100,200,100,+100.0%\n"
    )
    (tables / "prefix_comparison.md").write_text(
        "# Prefix comparison: 2026jul22 vs 2025mar31\n\n"
        "Compared release `2026jul22` against baseline `2025mar31` "
        "(`releases/2025mar31/reports/duckdb/prefix_report.json`).\n"
    )

    table = drn.summary_of_changes(tmp_path, "2025sep1", "2026jul22")

    assert [cell.strip() for cell in table.splitlines()[0].strip("|").split("|")][:3] == [
        "Filename",
        "2025mar31",
        "2026jul22",
    ]
    assert "comparison is against 2025mar31, not the manifest's previous release 2025sep1" in capsys.readouterr().err


@pytest.mark.unit
def test_the_committed_archive_works_as_a_build_dir():
    """`releases/<build>/` mirrors the build directory, so every build-dir reader must accept it.

    This is the whole reason the archive is not flattened by kind: a note stays re-draftable from the
    repository alone, years after the build directory is gone. A layout change that breaks it would
    otherwise only show up the next time someone needed an old note.
    """
    archive = get_repo_root() / "releases" / "2026jul22"

    assert drn.comparison_baseline(archive) == "2025sep1"
    assert drn.notable_changes(archive)
    table = drn.summary_of_changes(archive, "2025sep1", "2026jul22")
    assert "Count of CURIEs in all files" in table
    assert drn.unexplained_movers(archive)


@pytest.mark.unit
def test_a_note_drafts_from_the_archive_with_no_build_dir(monkeypatch, capsys):
    """Omitting `--build-dir` falls back to `releases/<build>/`, so an old note needs only the repo.

    The four build-dir readers degrade to TODOs when they get nothing, so a broken fallback does not
    fail -- it quietly produces a note with an empty count table, which is the failure mode the whole
    archive exists to prevent. Assert the real numbers arrive.
    """
    monkeypatch.setattr(drn, "fetch_pull_requests", lambda *_args: [])
    entry = {"id": "2026jul22", "title": "Babel 2026jul22", "build": "2026jul22"}
    previous = {"id": "2025sep1", "title": "Babel 2025sep1", "build": "2025sep1"}
    monkeypatch.setattr(drn, "find_release", lambda *_args: (entry, previous))

    assert drn.main(["2026jul22", "--offline"]) == 0
    captured = capsys.readouterr()

    assert "Reading build reports from the archived release" in captured.err
    assert "Count of cliques in all files (approx)" in captured.out
    assert "605,864,191" in captured.out  # the real CURIE total, not a TODO
    assert "no `prefix_comparison_overall.csv` found" not in captured.out


@pytest.mark.unit
def test_an_older_note_drafts_despite_a_malformed_unreleased_file(tmp_path, monkeypatch, capsys):
    """Should not read releases/unreleased/ for any release but the newest, which is the only one that uses it.

    The newest release still reads it, and so fails on the malformed file rather than drafting
    without it.
    """
    (tmp_path / "unreleased").mkdir()
    (tmp_path / "unreleased" / "1300.md").write_text(
        "# Pull request 1300\n\n## Changes consumers will notice\n\nA paragraph.\n"
    )
    manifest = tmp_path / "releases.yaml"
    manifest.write_text("releases:\n  - id: new\n    title: Babel new\n  - id: old\n    title: Babel old\n")
    monkeypatch.setattr(drn, "fetch_pull_requests", lambda *_args: [])

    assert drn.main(["old", "--offline", "--manifest", str(manifest)]) == 0
    assert "Babel old" in capsys.readouterr().out
    with pytest.raises(ValueError, match="1300.md"):
        drn.main(["new", "--offline", "--manifest", str(manifest)])


@pytest.mark.unit
def test_summary_of_changes_is_none_without_a_report(tmp_path):
    assert drn.summary_of_changes(tmp_path, "2025sep1", "2026jul22") is None


@pytest.mark.unit
def test_summary_of_changes_renders_a_header_only_report(tmp_path):
    """A comparison that ran and produced no rows should still render a table, not crash the draft.

    The column-width calculation reduces over the data rows, so an empty set used to raise
    `TypeError` from `max()` and take the whole note with it.
    """
    tables = tmp_path / "reports" / "tables"
    tables.mkdir(parents=True)
    (tables / "prefix_comparison_overall.csv").write_text("Metric,Previous,Current,Absolute change,Percent change\n")

    table = drn.summary_of_changes(tmp_path, "2025sep1", "2026jul22")

    lines = table.splitlines()
    assert len(lines) == 2  # header and separator, no data rows
    assert [cell.strip() for cell in lines[0].strip("|").split("|")] == [
        "Filename",
        "2025sep1",
        "2026jul22",
        "Diff",
        "% Diff",
    ]


@pytest.mark.unit
def test_baseline_skips_releases_that_were_never_deployed():
    """v1.11 sits between 2025sep1 and 2025mar31 but never shipped, so it cannot be a baseline."""
    manifest = drn.load_manifest(get_repo_root() / "releases" / "releases.yaml")
    entry, previous = drn.find_release(manifest, "2025sep1")
    assert entry["id"] == "2025sep1"
    assert previous["id"] == "2025mar31"


@pytest.mark.unit
def test_ranges_use_the_last_service_version_deployed_against_each_build():
    """NameRes v1.5.2 shipped after v1.6.2, so the baseline is what was deployed, not what sorts highest."""
    manifest = drn.load_manifest(get_repo_root() / "releases" / "releases.yaml")
    entry, previous = drn.find_release(manifest, "2026jul22")
    assert drn._range_for("Babel", entry, previous) == ("2025sep1", "2026jul22")
    assert drn._range_for("NodeNorm", entry, previous) == ("v2.4.1", "v2.5.1")
    assert drn._range_for("NameRes", entry, previous) == ("v1.5.2", "v1.7.0")


@pytest.mark.unit
def test_every_release_note_is_listed_in_the_manifest():
    """Drift guard: a new note in releases/ must be added to releases.yaml or the tooling won't see it."""
    releases_dir = get_repo_root() / "releases"
    # A note is `releases/<build>/README.md`, keyed by the directory it sits in. The one exception is
    # v1.11, which has no build of its own and is filed under 2025sep1 as `v1.11.md`, so a note that
    # is not a README is keyed by its own stem instead. Top-level `*.md` is deliberately out of
    # scope: README.md and ARTIFACTS.md are not notes, and the transitional redirect stubs left
    # behind by https://github.com/NCATSTranslator/Babel/issues/1021 are not either.
    # `releases/unreleased/` is not a build either: its files are what pull requests leave for the
    # *next* note, one file each.
    on_disk = {
        p.parent.name if p.stem == "README" else p.stem
        for p in releases_dir.glob("*/*.md")
        if p.parent.name != "unreleased"
    }
    # Keyed by build, because that is what the directory is named; entries with no build (v1.11) are
    # keyed by id, which is the name their note file carries.
    in_manifest = {entry.get("build") or entry["id"] for entry in drn.load_manifest(releases_dir / "releases.yaml")}
    assert on_disk == in_manifest


@pytest.mark.unit
@pytest.mark.parametrize(
    "message,expected",
    [
        # Squash merges, the normal case across all three repos.
        ("Add MP, kept disjoint from HP (#886)", (886, "Add MP, kept disjoint from HP")),
        # A title that itself cites an issue number must not be mistaken for the PR number.
        ("Type DrugBank foods as biolink:Food (#828) (#918)", (918, "Type DrugBank foods as biolink:Food (#828)")),
        # Older merge commits name the PR but carry no title.
        ("Merge pull request #472 from TranslatorSRI/remove-redundant-ensembl-id-code", (472, None)),
        # Direct commits with no PR reference are skipped, not guessed at.
        ("Fixed a typo", None),
        ("Refs #123 but not a squash merge", None),
    ],
)
def test_commit_message_pr_extraction(message, expected):
    squash = drn._SQUASH_RE.match(message)
    merge = drn._MERGE_RE.match(message)
    if expected is None:
        assert squash is None and merge is None
        return
    number, title = expected
    if title is None:
        assert squash is None
        assert int(merge.group("number")) == number
    else:
        assert int(squash.group("number")) == number
        assert squash.group("title") == title


@pytest.mark.unit
def test_provenance_block_records_the_deployed_service_versions():
    """The whole point of releases.yaml: a note must say which NodeNorm/NameRes shipped with it."""
    manifest = drn.load_manifest(get_repo_root() / "releases" / "releases.yaml")
    entry, previous = drn.find_release(manifest, "2026jul22")
    block = "\n".join(drn.provenance_block(entry, previous))

    assert "https://stars.renci.org/var/babel_outputs/2026jul22/" in block
    assert "branch `babel-1.18.1`" in block
    assert "Biolink Model v4.4.3" in block
    # Both NodeNorm versions deployed against this build are listed, not just the latest.
    assert "NodeNorm: [v2.5.0]" in block and "[v2.5.1]" in block
    assert "NameRes: [v1.7.0]" in block
    # The note is written to `releases/2026jul22/README.md`, so the archive is a sibling of the note
    # and the previous release is one directory over.
    assert "Previous release: [Babel 2025sep1](../2025sep1/README.md)" in block
    # 2026jul22 is a real tag, so the tag link is emitted.
    assert "[tagged 2026jul22](https://github.com/NCATSTranslator/Babel/releases/tag/2026jul22)" in block
    assert "[Summary tables](./reports/tables/)" in block
    assert "[Prefix report](./reports/duckdb/prefix_report.json)" in block


@pytest.mark.unit
def test_a_sibling_note_is_linked_by_build_not_release_id():
    """Release directories are named by build, and for the older releases that is not the id.

    `TranslatorFuguJuly2024`'s note and archive both live under `2024jul13`, so a link written from
    the release id points at a path that never existed -- which is what the archive links used to
    do, uncaught because the four notes carrying them are historical. The archive is now a sibling
    of the note and needs no name at all; the cross-note link is where the distinction still bites.
    """
    manifest = drn.load_manifest(get_repo_root() / "releases" / "releases.yaml")
    entry, previous = drn.find_release(manifest, "TranslatorGuppyAugust2024")
    block = "\n".join(drn.provenance_block(entry, previous, get_repo_root()))

    assert 'Previous release: [Translator "Fugu" July 2024](../2024jul13/README.md)' in block
    assert "TranslatorFuguJuly2024" not in block
    # And the files both links point at are really there.
    assert (get_repo_root() / "releases" / "2024jul13" / "README.md").exists()
    assert (get_repo_root() / "releases" / "2024aug18" / "reports" / "content" / "compendia_report.json").exists()


@pytest.mark.unit
def test_provenance_does_not_link_a_build_that_was_never_tagged():
    """`build` names the output directory, which is usually -- not always -- also a git tag.

    `releases.yaml` carries three builds that were never tagged in this repo (2024aug18, 2024mar24,
    2023nov5), and rendering them as `[tagged X](.../releases/tag/X)` publishes a 404 as the note's
    provenance.
    """
    manifest = drn.load_manifest(get_repo_root() / "releases" / "releases.yaml")
    entry, previous = drn.find_release(manifest, "TranslatorGuppyAugust2024")
    block = "\n".join(drn.provenance_block(entry, previous, get_repo_root()))

    assert "releases/tag/2024aug18" not in block
    assert "untagged in this repository as of drafting (`2024aug18`)" in block
    # The build's own output directory is still linked: the drafter links every build, and a
    # note whose build is later deleted from Stars is edited by hand (releases/README.md).
    assert "https://stars.renci.org/var/babel_outputs/2024aug18/" in block


@pytest.mark.unit
def test_provenance_block_hedges_an_approximate_babel_version():
    """The 2024 notes say "approx"; a manifest entry marked approx must not imply precision."""
    manifest = drn.load_manifest(get_repo_root() / "releases" / "releases.yaml")
    entry, _ = drn.find_release(manifest, "TranslatorGuppyAugust2024")
    assert "approx [Babel v1.8.0]" in "\n".join(drn.provenance_block(entry, None))


# STATUS ENDPOINTS

# Trimmed from the real responses, so the shapes are the ones actually served:
#   https://nodenormalization-exp.apps.renci.org/status
#   https://name-resolution-sri.renci.org/status
NODENORM_STATUS = {
    "status": "running",
    "version": "2.5.1",
    "babel_version": "2026jul22",
    "databases": {
        "eq_id_to_id_db": {"dbname": "id-id", "count": 605837726, "used_memory_rss_human": "53.78G"},
        "chemical_drug_db": {"dbname": "chemical-drug-db", "count": 104863, "used_memory_rss_human": "210.54M"},
        "id_to_eqids_db": {"dbname": "id-eq-id", "count": 398664426, "used_memory_rss_human": "94.61G"},
    },
}
# NameRes v1.5.2 (Dev at the time of writing) nests the Solr counters under "solr"...
NAMERES_STATUS = {
    "status": "ok",
    "babel_version": "2025sep1",
    "nameres_version": "v1.5.2",
    "solr": {"numDocs": 425583002, "maxDoc": 425586610, "size": "142.17 GB"},
}
# ...while v1.7.0 (Exp, serving 2026jul22) promotes them to the top level. Trimmed verbatim from
# https://name-resolution-exp.apps.renci.org/status -- both shapes are live simultaneously, and
# reading only the nested one yields a blank Solr row rather than an error.
NAMERES_STATUS_V17 = {
    "status": "ok",
    "message": "Reporting results from primary core.",
    "babel_version": "2026jul22",
    "nameres_version": "v1.7.0",
    "numDocs": 331513708,
    "maxDoc": 331516999,
    "deletedDocs": 3291,
    "size": "109.75 GB",
}


@pytest.mark.unit
def test_summary_table_uses_the_published_row_order_not_the_json_order():
    """NodeNorm returns its databases in whatever order it likes; the note's order is fixed."""
    rows = [line for line in drn.summary_table(NODENORM_STATUS, NAMERES_STATUS) if line.startswith("| ")]
    ids = [row.split("|")[2].strip() for row in rows[1:]]
    assert ids == ["eq_id_to_id_db", "id_to_eqids_db", "chemical_drug_db", "name_lookup"]
    assert "605,837,726" in rows[1] and "53.78G" in rows[1]
    # The Solr row comes from NameRes, not NodeNorm.
    assert "425,583,002" in rows[-1] and "142.17 GB" in rows[-1]


@pytest.mark.unit
def test_summary_table_reads_solr_counters_from_either_nameres_shape():
    """v1.5.2 nests them under `solr`, v1.7.0 puts them at the top level; both must populate the row.

    Reading only one shape leaves the Solr row *blank* rather than erroring, so the note would ship
    with a missing number that nothing flags.
    """
    for status, docs, size in (
        (NAMERES_STATUS, "425,583,002", "142.17 GB"),
        (NAMERES_STATUS_V17, "331,513,708", "109.75 GB"),
    ):
        row = [line for line in drn.summary_table(NODENORM_STATUS, status) if line.startswith("| ")][-1]
        assert row.split("|")[2].strip() == "name_lookup"
        assert docs in row and size in row


@pytest.mark.unit
def test_summary_table_keeps_a_database_it_has_never_seen():
    """A new Redis database must be appended, not silently dropped for being unrecognised."""
    status = {"databases": dict(NODENORM_STATUS["databases"])}
    status["databases"]["brand_new_db"] = {"dbname": "new-thing", "count": 7, "used_memory_rss_human": "1M"}
    rows = [line for line in drn.summary_table(status, None) if line.startswith("| ")]
    assert rows[-2].split("|")[2].strip() == "brand_new_db"


@pytest.mark.unit
def test_summary_table_falls_back_to_a_blank_skeleton_when_nodenorm_is_unreachable():
    rows = [line for line in drn.summary_table(None, None) if line.startswith("| ")]
    ids = [row.split("|")[2].strip() for row in rows[1:]]
    assert ids == drn.SUMMARY_DB_ORDER + ["name_lookup"]
    assert all(row.split("|")[3].strip() == "" for row in rows[1:])


@pytest.mark.unit
def test_deployed_version_check_warns_only_on_a_mismatch():
    """NameRes was still serving 2025sep1 when 2026jul22's note was written; copying its Solr
    numbers in unremarked would have described the previous release."""
    assert drn.check_deployed_version(NODENORM_STATUS, "NodeNorm", "2026jul22") == []
    warning = drn.check_deployed_version(NAMERES_STATUS, "NameRes", "2026jul22")
    assert len(warning) == 1
    assert "serving Babel 2025sep1, not 2026jul22" in warning[0]
    # An unreachable service is not a mismatch; the blank table already says the numbers are missing.
    assert drn.check_deployed_version(None, "NameRes", "2026jul22") == []


@pytest.mark.unit
def test_fetch_status_returns_none_instead_of_raising(capsys):
    """A note is worth drafting when the services are down or not yet deployed."""
    assert drn.fetch_status("http://127.0.0.1:1/status") is None
    assert "warning: could not read" in capsys.readouterr().err


@pytest.mark.unit
@pytest.mark.parametrize(
    "error",
    [
        # urllib wraps what happens while *opening* the connection, but these are raised out of
        # `response.read()` and reach the caller unwrapped: a RemoteDisconnected is an OSError and an
        # IncompleteRead is an HTTPException, so neither is caught by `except urllib.error.URLError`.
        http.client.RemoteDisconnected("Remote end closed connection without response"),
        http.client.IncompleteRead(b'{"databases"'),
        ValueError("Expecting value: line 1 column 1 (char 0)"),
    ],
)
def test_fetch_status_survives_a_connection_dropped_mid_read(monkeypatch, capsys, error):
    """A service restarted mid-draft must degrade to the blank table, not abort the whole note."""

    class _Dying:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self):
            raise error

    monkeypatch.setattr(drn.urllib.request, "urlopen", lambda *_a, **_kw: _Dying())

    assert drn.fetch_status("https://nodenormalization-exp.apps.renci.org/status") is None
    assert "warning: could not read" in capsys.readouterr().err


@pytest.mark.unit
def test_fetch_pull_requests_surfaces_ghs_own_error(monkeypatch):
    """A failing `gh api` must report *why*, not just that it exited non-zero.

    `capture_output=True` hides gh's stderr, and that message -- an unknown tag, an expired token, a
    rate limit -- is the entire diagnosis. Unlike a missing tag, none of these is guessable from the
    exit code.
    """
    import subprocess

    def fake_run(*_args, **_kwargs):
        raise subprocess.CalledProcessError(1, "gh", stderr="gh: Not Found (HTTP 404)\n")

    monkeypatch.setattr(drn.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="Not Found"):
        drn.fetch_pull_requests("Babel", "NCATSTranslator/Babel", "2025sep1", "2026jul22")


@pytest.mark.unit
def test_a_failed_compare_degrades_like_a_missing_baseline(monkeypatch, capsys):
    """A build name GitHub can't resolve must cost one section, not the whole note.

    `releases.yaml` records three build names that were never tagged in this repo (2024aug18,
    2024mar24, 2023nov5), so drafting against one of them raises out of `fetch_pull_requests()` --
    where the sibling case, a repository with no recorded baseline version, already degrades to a
    visible TODO.
    """

    def fake_fetch(repo_key, *_args):
        if repo_key == "Babel":
            raise RuntimeError("`gh api` failed comparing 2024aug18...2026jul22: gh: Not Found (HTTP 404)")
        return []

    monkeypatch.setattr(drn, "fetch_pull_requests", fake_fetch)
    entry = {"id": "2026jul22", "title": "Babel 2026jul22", "build": "2026jul22", "nodenorm": ["v1.1.0"]}
    previous = {"id": "2024aug18", "title": "Old", "build": "2024aug18", "nodenorm": ["v1.0.0"]}

    text = drn.draft(entry, previous, None, drn.REPO_ROOT)

    assert "### Babel (range unknown)" in text
    assert "Could not list Babel pull requests: `gh api` failed" in text
    assert "Not Found (HTTP 404)" in capsys.readouterr().err
    # The repositories that did resolve are still listed.
    assert "### NodeNorm (0 PRs)" in text


# SECTION STRUCTURE


@pytest.mark.unit
def test_draft_emits_the_house_section_order():
    """The skeleton must match the structure `releases/2026jul22.md` converged on.

    That note was hand-reorganized twice (c22e83b4, 5ac3dff0) away from the Bugfixes/Updates/New
    features skeleton the script used to emit, and both passes moved the same direction. Pinning the
    order here is what stops the next release being hand-rebuilt a third time.

    Two orderings are load-bearing rather than cosmetic:

    - `## Bugfixes` leads, so the section a consumer must act on is the first thing they see.
    - `## Areas that changed substantially` follows it, above the per-repository notes: after "what
      must I act on", "what moved" is what a consumer reads next. It is deliberately far from the
      two tables it explains, which a reader who wants the numbers can scroll to.

    The section is only emitted when there is a build directory to draw movements from, so the
    second case below passes the committed 2026jul22 archive.
    """
    entry = {"id": "2026jul22", "title": "Babel 2026jul22", "build": "2026jul22"}
    text = drn.draft(entry, None, None, drn.REPO_ROOT)
    headings = [line for line in text.splitlines() if line.startswith("#")]

    assert headings == [
        "# Babel 2026jul22",
        "## Bugfixes",
        "## Babel changes",
        "### Updates",
        "### New features and identifier/mapping additions",
        "### Improvements to Babel's output",
        "### Development and infrastructure",
        "### Minor changes and fixes",
        "### Known issues and caveats",
        "## NodeNorm Redis",
        "## NameRes Solr",
        "## All changes in this release",
        "## Deployed database sizes",
        "## Compendium size comparison",
    ]

    with_build = drn.draft(entry, None, drn.REPO_ROOT / "releases" / "2026jul22", drn.REPO_ROOT)
    with_headings = [line for line in with_build.splitlines() if line.startswith("## ")]

    assert with_headings[:3] == [
        "## Bugfixes",
        "## Areas that changed substantially",
        "## Babel changes",
    ]


@pytest.mark.unit
def test_unexplained_movers_flags_every_large_compendium_move(tmp_path):
    """A compendium that moved a lot but is explained nowhere must surface as an unchecked item.

    Nothing flagged these before: the build's own comparison warns per *prefix*, while the note is
    written per *compendium*. Polypeptide fell 97% in 2026jul22 and reached review unmentioned.
    """
    tables = tmp_path / "reports" / "tables"
    tables.mkdir(parents=True)
    (tables / "prefix_comparison_overall.csv").write_text(
        "Metric,Previous,Current,Absolute change,Percent change\n"
        "All CURIEs,688983999,605864191,-83119808,-12.1%\n"  # aggregate: never a mover
        "Polypeptide CURIEs,166,5,-161,-97.0%\n"
        "Food CURIEs,0,932,932,NEW\n"
        "Disease CURIEs,632330,639398,7068,1.1%\n"  # below threshold
    )

    movers = drn.unexplained_movers(tmp_path)

    assert "- [ ] **Polypeptide** (-97.0%, \\-161 CURIEs)" in movers
    assert "- [ ] **Food** (new this release)" in movers
    assert not [line for line in movers if "Disease" in line]
    assert not [line for line in movers if "All CURIEs" in line]


@pytest.mark.unit
def test_unexplained_movers_is_silent_without_a_build(tmp_path):
    """No CSV means no claim either way, rather than an empty checklist that reads as 'all clear'."""
    assert drn.unexplained_movers(tmp_path) == []


@pytest.mark.unit
def test_umls_mesh_skew_bullet_reports_the_build_count(tmp_path):
    """The build's UMLS/MeSH skew count should be drafted as a bullet naming both versions."""
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "umls_mesh_skew.json").write_text(
        json.dumps(
            {
                "umls_version": "2026AA",
                "mesh_year": "2026",
                "umls_msh_codes_missing_from_mesh_excluding_categories": 1234,
            }
        )
    )
    bullet = drn.umls_mesh_skew_bullet(tmp_path)
    assert bullet.startswith("- 1,234 MeSH codes in UMLS 2026AA have no record in MeSH 2026")


@pytest.mark.unit
def test_unmatched_manual_overrides_lists_only_unmatched_rows_in_a_comment(tmp_path):
    """Each unmatched manual-override row should be drafted as an unchecked item, inside an HTML comment so it never
    reaches the published note; matched rows should not be listed."""
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "manual_overrides.tsv").write_text(
        "override_file\trow\tstatus\tmatched\tpipeline\n"
        "input_data/mondo_badxrefs.txt\tMONDO:0003280 SNOMEDCT:61960001\tunmatched\t0\tdisease\n"
        "input_data/anatomy_badxrefs.txt\tUBERON:0001236 MESH:D019439\tmatched\t1\tanatomy\n"
    )

    lines = drn.unmatched_manual_overrides(tmp_path)

    assert "- [ ] `input_data/mondo_badxrefs.txt` (disease): `MONDO:0003280 SNOMEDCT:61960001`" in lines
    assert not [line for line in lines if "anatomy_badxrefs" in line]
    assert lines[1].startswith("<!--") and lines[-1] == "-->"


@pytest.mark.unit
@pytest.mark.parametrize("contents", [None, "override_file\trow\tstatus\tmatched\tpipeline\n"])
def test_unmatched_manual_overrides_is_silent_without_unmatched_rows(tmp_path, contents):
    """A build older than the report, or one where every row matched, should add nothing to the draft."""
    if contents is not None:
        (tmp_path / "reports").mkdir()
        (tmp_path / "reports" / "manual_overrides.tsv").write_text(contents)

    assert drn.unmatched_manual_overrides(tmp_path) == []


@pytest.mark.unit
def test_umls_mesh_skew_bullet_is_silent_for_an_older_build(tmp_path):
    """A build from before the report existed should get no bullet rather than a broken one."""
    assert drn.umls_mesh_skew_bullet(tmp_path) is None


@pytest.mark.unit
def test_completeness_bullets_name_each_pipeline_with_missing_identifiers(tmp_path):
    """Each pipeline with identifiers that reached no compendium should get one bullet listing its counts by
    prefix; a pipeline with nothing missing should get none. The rows are 2026jul22's."""
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "completeness_summary.tsv").write_text(
        "pipeline\tprefix\tmissing\texamples\n"
        "anatomy\t\t0\t\n"
        "disease\tDOID\t22\tDOID:0050424 DOID:11086\n"
        "disease\tOMIM\t16\tOMIM:126300 OMIM:131500\n"
        "process\tUMLS\t379\tUMLS:C0597663 UMLS:C1325955\n"
    )
    bullets = drn.completeness_bullets(tmp_path)
    assert len(bullets) == 2
    assert bullets[0].startswith("- disease: 22 DOID, 16 OMIM identifiers are in its ids files but in none of")
    assert bullets[1].startswith("- process: 379 UMLS identifiers")


@pytest.mark.unit
def test_completeness_bullets_are_silent_for_an_older_build(tmp_path):
    """A build from before the summary existed should get no bullets rather than an error."""
    assert drn.completeness_bullets(tmp_path) == []


@pytest.mark.unit
def test_draft_lists_missing_identifiers_under_known_issues():
    """A draft made from a build with a completeness summary should carry its bullets in "Known issues and
    caveats", before the next top-level section. 2026jul22's archived summary has the process pipeline's 379
    UMLS identifiers (#1285)."""
    entry = {"id": "2026jul22", "title": "Babel 2026jul22", "build": "2026jul22"}
    text = drn.draft(entry, None, drn.REPO_ROOT / "releases" / "2026jul22", drn.REPO_ROOT)
    known_issues = text.split("### Known issues and caveats", 1)[1].split("\n## ", 1)[0]
    assert "- process: 379 UMLS identifiers are in its ids files but in none of its compendia" in known_issues


# UNRELEASED CHANGES (releases/unreleased/)

_UNRELEASED = """\
# Pull request 1110

## Changes consumers will notice

- Three malformed identifiers stop normalizing (#1109):
  `UniProtKB:P0DP24|P0DP23|P0DP25` and two more.

## To check on the next build

- [ ] The BabelTests on #1109 pass.
- [x] A check already confirmed.
"""


def _unreleased_file(tmp_path, text=_UNRELEASED, name="1110.md"):
    directory = tmp_path / drn.UNRELEASED_DIR
    directory.mkdir(exist_ok=True)
    path = directory / name
    path.write_text(text)
    return path


@pytest.mark.unit
def test_unreleased_file_is_read_into_changes_and_checks(tmp_path):
    """Should join an item's wrapped lines, and keep each check's box so a ticked one stays ticked."""
    entry = drn.read_unreleased_file(_unreleased_file(tmp_path))
    assert entry.number == 1110
    assert entry.changes == (
        "Three malformed identifiers stop normalizing (#1109): `UniProtKB:P0DP24|P0DP23|P0DP25` and two more.",
    )
    assert entry.checks == ("[ ] The BabelTests on #1109 pass.", "[x] A check already confirmed.")


@pytest.mark.unit
@pytest.mark.parametrize(
    "text, name, expected",
    [
        (_UNRELEASED, "go-mappings.md", "must be named for its pull request or issue number"),
        (_UNRELEASED.replace("# Pull request 1110\n", ""), "1110.md", "must start with a title line"),
        (_UNRELEASED.replace("# Pull request 1110", "# Pull request 1111"), "1110.md", "must start with a title line"),
        (_UNRELEASED.replace("# Pull request 1110", "# PR 1110"), "1110.md", "must start with a title line"),
        (_UNRELEASED.replace("## To check on the next build", "## Checks"), "1110.md", "the only sections are"),
        (_UNRELEASED.replace("- [ ] The BabelTests", "- The BabelTests"), "1110.md", "a check is a checkbox item"),
        (_UNRELEASED + "\nA paragraph of explanation.\n", "1110.md", "expected a section heading or a list item"),
        ("# Pull request 1110\n\n## Changes consumers will notice\n", "1110.md", "has no entries"),
        (
            "# Pull request 1110\n\n- An item before any section.\n",
            "1110.md",
            "expected a section heading or a list item",
        ),
    ],
)
def test_malformed_unreleased_file_is_rejected(tmp_path, text, name, expected):
    """Should raise naming what doesn't fit, since anything the parser skipped would vanish from the note."""
    with pytest.raises(ValueError, match=expected):
        drn.read_unreleased_file(_unreleased_file(tmp_path, text, name))


@pytest.mark.unit
def test_unreleased_files_are_read_in_number_order_and_none_is_fine(tmp_path):
    """Should sort 986 before 1110, and return nothing for a directory git no longer has."""
    assert drn.read_unreleased(tmp_path) == []
    _unreleased_file(tmp_path)
    _unreleased_file(tmp_path, "# Pull request 986\n\n## To check on the next build\n\n- [ ] Memory.\n", "986.md")
    assert [entry.number for entry in drn.read_unreleased(tmp_path)] == [986, 1110]


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def tagged_build_repo(tmp_path, monkeypatch):
    """A repository whose newest release, 2027jan, is tagged with releases/unreleased/1110.md in it.

    A test then adds what merged after the tag. The drafter reads it as its own repository.
    """
    repo = tmp_path / "repo"
    releases = repo / "releases"
    releases.mkdir(parents=True)
    (repo / "config.yaml").write_text("{}\n")
    _unreleased_file(releases)
    (releases / "releases.yaml").write_text(
        "releases:\n  - id: 2027jan\n    title: Babel 2027jan\n    build: 2027jan\n"
    )
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.org")
    _git(repo, "config", "user.name", "Test")
    # A developer's global configuration may sign every commit through an agent that waits for approval.
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "config", "tag.gpgsign", "false")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "build")
    _git(repo, "tag", "2027jan")
    _unreleased_file(releases, "# Pull request 1500\n\n## To check on the next build\n\n- [ ] Later.\n", "1500.md")
    monkeypatch.setattr(drn, "REPO_ROOT", repo)
    monkeypatch.setattr(drn, "fetch_pull_requests", lambda *_args: [])
    return repo


@pytest.mark.unit
def test_the_newest_note_starts_from_the_unreleased_files_at_its_builds_tag(tagged_build_repo, capsys):
    """Should leave out a file added after the build was tagged, and name only the tagged files to delete.

    The content still comes from the working tree, so a check ticked while verifying the build stays
    ticked.
    """
    path = tagged_build_repo / "releases" / drn.UNRELEASED_DIR / "1110.md"
    path.write_text(path.read_text().replace("- [ ] The BabelTests", "- [x] The BabelTests"))

    assert drn.main(["2027jan", "--offline"]) == 0
    captured = capsys.readouterr()
    assert "- [x] #1110: The BabelTests on #1109 pass." in captured.out
    assert "git rm releases/unreleased/1110.md -->" in captured.out
    assert "1500" not in captured.out
    assert "#1500" in captured.err


@pytest.mark.unit
def test_a_file_changed_since_the_tag_is_drafted_as_it_was_and_left_for_a_person_to_trim(tagged_build_repo, capsys):
    """Should draft the tag's entries with today's ticks, and keep the file out of the `git rm`.

    A later pull request for the same issue may append a check the build doesn't contain; deleting
    the file with the note would lose that check before any build had run it.
    """
    path = tagged_build_repo / "releases" / drn.UNRELEASED_DIR / "1110.md"
    path.write_text(
        path.read_text().replace("- [ ] The BabelTests", "- [x] The BabelTests") + "- [ ] Added after the tag.\n"
    )

    assert drn.main(["2027jan", "--offline"]) == 0
    captured = capsys.readouterr()
    assert "- [x] #1110: The BabelTests on #1109 pass." in captured.out
    assert "Added after the tag" not in captured.out
    assert "     git rm " not in captured.out
    assert f"- releases/unreleased/1110.md: {drn.KEPT_CHANGED} -->" in captured.out
    assert "releases/unreleased/1110.md is changed since the tag" in captured.err


@pytest.mark.unit
def test_a_file_missing_from_the_checkout_is_read_from_the_tag(tagged_build_repo, capsys):
    """Should draft a file committed at the tag but absent here, as on a release branch drafted from main."""
    (tagged_build_repo / "releases" / drn.UNRELEASED_DIR / "1110.md").unlink()

    assert drn.main(["2027jan", "--offline"]) == 0
    out = capsys.readouterr().out
    assert "- [ ] #1110: The BabelTests on #1109 pass." in out
    assert "- #1110: Three malformed identifiers stop normalizing (#1109)" in out
    assert f"- releases/unreleased/1110.md: {drn.KEPT_ELSEWHERE} -->" in out


@pytest.mark.unit
def test_a_file_unreadable_at_the_tag_but_fixed_since_is_drafted_from_the_fix(tagged_build_repo, capsys):
    """Should draft the corrected copy rather than fail, and keep it for a person to check."""
    path = tagged_build_repo / "releases" / drn.UNRELEASED_DIR / "1110.md"
    fixed = path.read_text()
    path.write_text(fixed.replace("## To check on the next build", "## To check on next build"))
    _git(tagged_build_repo, "commit", "-q", "-am", "misspelt heading")
    _git(tagged_build_repo, "tag", "-f", "2027jan")
    path.write_text(fixed)

    assert drn.main(["2027jan", "--offline"]) == 0
    out = capsys.readouterr().out
    assert "- [ ] #1110: The BabelTests on #1109 pass." in out
    assert f"- releases/unreleased/1110.md: {drn.KEPT_FIXED} -->" in out


def _tag_next_build(repo, extra=""):
    """Tag 2027feb after 2027jan, with 1110.md as it was at 2027jan plus ``extra``, as main had it then.

    The tag comes before 2027jan's note is committed, so 1110.md is still there for 2027feb's tag.
    """
    releases = repo / "releases"
    (releases / "releases.yaml").write_text(
        "releases:\n  - id: 2027feb\n    title: Babel 2027feb\n    build: 2027feb\n"
        "  - id: 2027jan\n    title: Babel 2027jan\n    build: 2027jan\n"
    )
    path = releases / drn.UNRELEASED_DIR / "1110.md"
    path.write_text(_UNRELEASED + extra)
    (releases / drn.UNRELEASED_DIR / "1500.md").unlink()
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "next build")
    _git(repo, "tag", "2027feb")
    return path


@pytest.mark.unit
def test_a_file_the_previous_note_deleted_is_not_drafted_again(tagged_build_repo, capsys):
    """Should leave out a file whose every entry was committed at the previous release's tag.

    2027feb was tagged before 2027jan's note deleted 1110.md, so the file is at 2027feb's tag but not
    here; read from the tag, it would repeat 2027jan's entries in 2027feb's note.
    """
    _tag_next_build(tagged_build_repo).unlink()

    assert drn.main(["2027feb", "--offline"]) == 0
    captured = capsys.readouterr()
    assert "#1110" not in captured.out
    assert "releases/unreleased/1110.md" not in captured.out
    assert "also committed at 2027jan, so its note covered them: #1110" in captured.err


@pytest.mark.unit
def test_a_file_with_entries_from_the_previous_release_drafts_only_the_new_ones(tagged_build_repo, capsys):
    """Should draft only what was added after the previous release's tag, and keep the file to trim.

    Read from the tag when the checkout lacks the file, too, as on a release branch drafted from main.
    """
    path = _tag_next_build(tagged_build_repo, "- [ ] Added for 2027feb.\n")

    assert drn.main(["2027feb", "--offline"]) == 0
    out = capsys.readouterr().out
    assert "- [ ] #1110: Added for 2027feb." in out
    assert "The BabelTests on #1109" not in out
    assert "Three malformed identifiers" not in out
    assert "     git rm " not in out
    assert f"- releases/unreleased/1110.md: {drn.KEPT_SHARED} -->" in out

    path.unlink()
    assert drn.main(["2027feb", "--offline"]) == 0
    out = capsys.readouterr().out
    assert "- [ ] #1110: Added for 2027feb." in out
    assert "The BabelTests on #1109" not in out
    assert f"- releases/unreleased/1110.md: {drn.KEPT_ELSEWHERE} -->" in out


@pytest.mark.unit
def test_a_file_the_previous_note_trimmed_is_deleted_by_this_one(tagged_build_repo, capsys):
    """Should put a file in the `git rm` once the previous note's entries are gone from it."""
    path = _tag_next_build(tagged_build_repo, "- [ ] Added for 2027feb.\n")
    path.write_text("# Pull request 1110\n\n## To check on the next build\n\n- [x] Added for 2027feb.\n")

    assert drn.main(["2027feb", "--offline"]) == 0
    out = capsys.readouterr().out
    assert "- [x] #1110: Added for 2027feb." in out
    assert "git rm releases/unreleased/1110.md -->" in out


def _babel_test_file(repo, number, purpose):
    directory = repo / "tests" / "babel_tests"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{number}.yaml").write_text(
        f"issue: {number}\npull_request: 1110\npurpose: {purpose}\njustification: Why {number} is here.\n"
        "babel_tests:\n  Resolves:\n    - CHEBI:15377\n"
    )


@pytest.mark.unit
def test_the_newest_note_deletes_post_build_babel_tests_and_asks_to_move_no_issue_ones(tagged_build_repo, capsys):
    """Should add the tag's post-build BabelTest files to the `git rm`, and a check for each one.

    The check is what has a post-build file run against the build before the `git rm` deletes it. A
    no-issue file gets a check to move its BabelTests onto an issue, and a long-term file a check
    that it still passes, since nothing else runs it; neither is deleted. A post-build file added
    after the tag is left alone.
    """
    _babel_test_file(tagged_build_repo, 1109, "post-build")
    _babel_test_file(tagged_build_repo, 1200, "no-issue")
    _babel_test_file(tagged_build_repo, 1300, "long-term")
    _git(tagged_build_repo, "add", "tests")
    _git(tagged_build_repo, "commit", "-q", "-m", "BabelTests")
    _git(tagged_build_repo, "tag", "-f", "2027jan")
    _babel_test_file(tagged_build_repo, 1500, "post-build")

    assert drn.main(["2027jan", "--offline"]) == 0
    out = capsys.readouterr().out
    assert "git rm releases/unreleased/1110.md tests/babel_tests/1109.yaml -->" in out
    assert "- [ ] `tests/babel_tests/1109.yaml` passes on this build (Why 1109 is here.)" in out
    assert out.index("## To check before this note is finished") < out.index("`tests/babel_tests/1109.yaml` passes")
    assert "- [ ] `tests/babel_tests/1200.yaml` has no issue: move its BabelTests onto one" in out
    assert "- [ ] `tests/babel_tests/1300.yaml` passes on this build, and stays (Why 1300 is here.)" in out
    assert "1500.yaml" not in out


@pytest.mark.unit
def test_a_post_build_file_changed_since_the_tag_is_left_for_a_person_to_trim(tagged_build_repo, capsys):
    """Should keep a post-build file that gained an assertion after the tag out of the `git rm`.

    The assertion may be one this build doesn't satisfy, so deleting the file would lose it untested.
    A post-build file deleted since the tag, as a failed one is, is named on stderr and left out.
    """
    _babel_test_file(tagged_build_repo, 1109, "post-build")
    _babel_test_file(tagged_build_repo, 1110, "post-build")
    _git(tagged_build_repo, "add", "tests")
    _git(tagged_build_repo, "commit", "-q", "-m", "BabelTests")
    _git(tagged_build_repo, "tag", "-f", "2027jan")
    path = tagged_build_repo / "tests" / "babel_tests" / "1109.yaml"
    path.write_text(path.read_text() + "    - MONDO:0005015\n")
    (tagged_build_repo / "tests" / "babel_tests" / "1110.yaml").unlink()

    assert drn.main(["2027jan", "--offline"]) == 0
    captured = capsys.readouterr()
    assert "git rm releases/unreleased/1110.md\n" in captured.out
    assert f"- tests/babel_tests/1109.yaml: {drn.KEPT_CHANGED_TESTS} -->" in captured.out
    assert "1110.yaml" not in captured.out
    assert "deleted since: tests/babel_tests/1110.yaml" in captured.err


@pytest.mark.unit
def test_a_long_term_file_changed_since_the_tag_says_so_in_its_check(tagged_build_repo, capsys):
    """Should say to check the tagged copy of a long-term file that gained an assertion after the tag.

    The build may not satisfy the new assertion, and without the note its failure reads as a bug in the
    build. The file stays whatever happens, so it isn't among those to edit by hand; an unchanged one
    gets no note.
    """
    _babel_test_file(tagged_build_repo, 1300, "long-term")
    _babel_test_file(tagged_build_repo, 1301, "long-term")
    _git(tagged_build_repo, "add", "tests")
    _git(tagged_build_repo, "commit", "-q", "-m", "BabelTests")
    _git(tagged_build_repo, "tag", "-f", "2027jan")
    path = tagged_build_repo / "tests" / "babel_tests" / "1300.yaml"
    path.write_text(path.read_text() + "    - MONDO:0005015\n")

    assert drn.main(["2027jan", "--offline"]) == 0
    captured = capsys.readouterr()
    stays = "passes on this build, and stays"
    assert f"`tests/babel_tests/1300.yaml` {stays} (Why 1300 is here.) Note: {drn.LONG_TERM_CHANGED}.\n" in captured.out
    assert f"`tests/babel_tests/1301.yaml` {stays} (Why 1301 is here.)\n" in captured.out
    assert f"tests/babel_tests/1300.yaml is {drn.LONG_TERM_CHANGED}" in captured.err
    assert "Edit these by hand" not in captured.out


@pytest.mark.unit
def test_an_untagged_builds_long_term_check_says_a_failure_may_not_be_the_builds(tagged_build_repo, capsys):
    """Should note on a long-term file's check that, with no tag, it may assert something the build doesn't contain."""
    _babel_test_file(tagged_build_repo, 1300, "long-term")
    _git(tagged_build_repo, "tag", "-d", "2027jan")

    assert drn.main(["2027jan", "--offline"]) == 0
    captured = capsys.readouterr()
    assert f"and stays (Why 1300 is here.) Note: {drn.LONG_TERM_UNTAGGED}.\n" in captured.out
    assert "- tests/babel_tests/1300.yaml:" not in captured.out
    assert "every post-build file and long-term file in tests/babel_tests/" in captured.err


def _replay(repo, source, name, text="run\tclique\tclique_size\tcurie\tlabel\n"):
    directory = repo / "docs" / "sources" / source / "bad-xref-replays"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(text)
    return directory / name


@pytest.mark.unit
def test_the_newest_note_deletes_the_bad_xref_replays_committed_at_its_builds_tag(tagged_build_repo, capsys):
    """Should add every bad-xref replay committed at the tag to the `git rm`, and nothing else from docs/sources/.

    The build contains those rows, so its output and their BabelTests now answer what each replay
    predicted. A replay added after the tag waits for the next release; one changed since the tag
    is kept for a person to check; a script beside the replays is never deleted. No replay gets a
    checklist item.
    """
    _replay(tagged_build_repo, "MONDO", "MONDO_0003280-SNOMEDCT_61960001.2026jul22.tsv")
    changed = _replay(tagged_build_repo, "EFO", "EFO_0803536-MONDO_0005301.2025dec11.tsv")
    script = tagged_build_repo / "docs" / "sources" / "MONDO" / "scripts" / "replay_bad_xref.py"
    script.parent.mkdir(parents=True)
    script.write_text("")
    _git(tagged_build_repo, "add", "docs")
    _git(tagged_build_repo, "commit", "-q", "-m", "replays")
    _git(tagged_build_repo, "tag", "-f", "2027jan")
    changed.write_text(changed.read_text() + "with_row\t1\t2\tEFO:0803536\t\n")
    _replay(tagged_build_repo, "MONDO", "MONDO_0004979-SNOMEDCT_31387002.2027feb-local.tsv")

    assert drn.main(["2027jan", "--offline"]) == 0
    captured = capsys.readouterr()
    replay = "docs/sources/MONDO/bad-xref-replays/MONDO_0003280-SNOMEDCT_61960001.2026jul22.tsv"
    assert f"git rm releases/unreleased/1110.md {replay}\n" in captured.out
    efo = "docs/sources/EFO/bad-xref-replays/EFO_0803536-MONDO_0005301.2025dec11.tsv"
    assert f"- {efo}: {drn.KEPT_CHANGED_REPLAY} -->" in captured.out
    assert "2027feb-local" not in captured.out
    assert "replay_bad_xref.py" not in captured.out
    assert "- [ ] `docs/sources" not in captured.out


@pytest.mark.unit
def test_the_newest_note_deletes_the_bad_xref_match_reports_committed_at_its_builds_tag(tagged_build_repo, capsys):
    """Should add each reconstructed match report committed at the tag to the `git rm`, but not its README or script.

    The report stands in for a `reports/manual_overrides.tsv` an older build never wrote; a build
    tagged with it committed wrote its own.
    """
    directory = tagged_build_repo / "docs" / "manual-overrides" / "bad-xref-matches"
    (directory / "scripts").mkdir(parents=True)
    for name in ("2026jul22.tsv", "README.md", "scripts/replay_bad_xref_matches.py"):
        (directory / name).write_text("override_file\trow\tstatus\tmatched\tpipeline\n")
    _git(tagged_build_repo, "add", "docs")
    _git(tagged_build_repo, "commit", "-q", "-m", "match report")
    _git(tagged_build_repo, "tag", "-f", "2027jan")

    assert drn.main(["2027jan", "--offline"]) == 0
    out = capsys.readouterr().out
    assert "git rm releases/unreleased/1110.md docs/manual-overrides/bad-xref-matches/2026jul22.tsv -->" in out
    assert "README.md" not in out
    assert "replay_bad_xref_matches.py" not in out


@pytest.mark.unit
def test_an_untagged_build_deletes_no_bad_xref_replay(tagged_build_repo, capsys):
    """Should keep every replay and match report out of the `git rm` when no tag says which the build has."""
    _replay(tagged_build_repo, "MONDO", "MONDO_0003280-SNOMEDCT_61960001.2026jul22.tsv")
    matches = tagged_build_repo / "docs" / "manual-overrides" / "bad-xref-matches"
    matches.mkdir(parents=True)
    (matches / "2026jul22.tsv").write_text("override_file\trow\tstatus\tmatched\tpipeline\n")
    (matches / "README.md").write_text("")
    _git(tagged_build_repo, "tag", "-d", "2027jan")

    assert drn.main(["2027jan", "--offline"]) == 0
    out = capsys.readouterr().out
    assert "     git rm " not in out
    replay = "docs/sources/MONDO/bad-xref-replays/MONDO_0003280-SNOMEDCT_61960001.2026jul22.tsv"
    assert f"- {replay}: {drn.KEPT_UNTAGGED}" in out
    assert f"- docs/manual-overrides/bad-xref-matches/2026jul22.tsv: {drn.KEPT_UNTAGGED}" in out
    assert "README.md" not in out


@pytest.mark.unit
def test_an_untagged_build_starts_from_every_file_and_deletes_none(tagged_build_repo, capsys):
    """Should read every file when the build has no tag to tell them apart by, and put none in the `git rm`.

    1500.md and the post-build 1501.yaml may be from pull requests merged after the build; deleted
    with this note, they would be lost from the next one, and 1501.yaml never run against a build.
    """
    _babel_test_file(tagged_build_repo, 1501, "post-build")
    _git(tagged_build_repo, "tag", "-d", "2027jan")

    assert drn.main(["2027jan", "--offline"]) == 0
    captured = capsys.readouterr()
    assert "- [ ] #1500: Later." in captured.out
    assert "- [ ] `tests/babel_tests/1501.yaml` passes on this build" in captured.out
    assert "     git rm " not in captured.out
    for path in ("releases/unreleased/1110.md", "releases/unreleased/1500.md", "tests/babel_tests/1501.yaml"):
        assert f"- {path}: {drn.KEPT_UNTAGGED}" in captured.out
    assert "is not a git tag here, so the draft starts from every file" in captured.err
    assert "is not a git tag here, so the draft checks every post-build file" in captured.err


@pytest.mark.unit
def test_committed_unreleased_files_parse():
    """Should read every releases/unreleased/*.md in the repository, however many there are just now."""
    releases_dir = get_repo_root() / "releases"
    entries = drn.read_unreleased(releases_dir)
    assert len(entries) == len(list((releases_dir / drn.UNRELEASED_DIR).glob("*.md")))
    others = [p.name for p in (releases_dir / drn.UNRELEASED_DIR).glob("*") if p.suffix != ".md"]
    assert others == [], "releases/unreleased/ holds only <number>.md files, which is all the drafter reads"


@pytest.mark.unit
def test_draft_starts_from_the_unreleased_files(tmp_path):
    """Should put the checks at the top as a checklist and the changes under Bugfixes, each naming its pull request."""
    entry = {"id": "x", "title": "Babel X", "build": "x", "babel": "v9"}
    unreleased = [drn.read_unreleased_file(_unreleased_file(tmp_path))]
    text = drn.draft(entry, None, None, drn.REPO_ROOT, unreleased=unreleased)
    assert "- [ ] #1110: The BabelTests on #1109 pass." in text
    assert "- [x] #1110: A check already confirmed." in text
    assert "- #1110: Three malformed identifiers stop normalizing (#1109)" in text
    assert (
        text.index("## To check before this note is finished")
        < text.index("## Bugfixes")
        < text.index("- #1110: Three")
    )
    assert text.index("- #1110: Three") < text.index("## Babel changes")

    without = drn.draft(entry, None, None, drn.REPO_ROOT)
    assert "To check before this note is finished" not in without
    assert "## Bugfixes" in without


@pytest.mark.unit
def test_unreleased_flag_prints_every_entry_without_a_release_id(capsys):
    """Should print both sections for the committed files and exit 0, with no release argument."""
    assert drn.main(["--unreleased"]) == 0
    printed = capsys.readouterr().out
    assert printed.index("## Changes consumers will notice") < printed.index("## To check on the next build")
    with pytest.raises(SystemExit):
        drn.main([])
