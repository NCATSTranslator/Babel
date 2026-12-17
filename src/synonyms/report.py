"""What `input_data/obsolete_synonyms.yaml` would remove from a finished build.

A build's log says which names the SynonymFilter matched, one warning at a time among thousands of
lines. This module answers the questions those lines can't: across a whole build, which names does
each entry remove, which cliques end up with a different preferred name, and which are left out of
the synonym files altogether because every label they have is a filtered one. Run it against the
last build before adding an entry, and read the names: a pattern that is a little too broad shows
up there ("cretin" matching "secretin") and nowhere else until someone misses a term.

It reads a build's DuckDB Parquet exports (`duckdb/parquet/filename=<Compendium>/`): `Synonyms` for
the names a synonym file holds, and `Node` joined through `Edge` for each clique's labels. It asks
the same `SynonymFilter` the build uses, so it can't drift from it, but it predicts rather than
replays: it reports the outcome `write_compendium()` would reach (see `clique_outcome()`), not the
new preferred name, which depends on label order the exports don't keep.

`babel-synonym-filter-report` (`src/tools/synonym_filter_report/cli.py`) is the command-line
frontend; `docs/tools/SynonymFilterReport.md` describes its output.
"""

import pathlib
from collections import defaultdict
from dataclasses import dataclass, field

from src.synonyms.filter import SynonymFilter
from src.util import get_logger, sql_str

logger = get_logger(__name__)

# Rows fetched from DuckDB at a time. Matching runs in Python, so the scan is streamed rather than
# loaded: Disease has 1.5 million names, and an entry with no type scope would scan every compendium.
FETCH_ROWS = 100_000


@dataclass(frozen=True)
class CliqueReport:
    """What the filter does to one clique. `entries` are the `term`s of the entries that matched."""

    compendium: str
    clique_leader: str
    biolink_type: str
    preferred_name: str
    outcome: str
    entries: tuple[str, ...]
    labels_removed: int
    labels_kept: int
    names_removed: int
    names_kept: int


@dataclass(frozen=True)
class RemovedName:
    """One name the filter takes out of a synonym file; `is_label` if an identifier's label is that name."""

    compendium: str
    clique_leader: str
    name: str
    entry: str
    is_label: bool


@dataclass
class FilterReport:
    """`skipped` maps each compendium that wasn't scanned to the reason."""

    cliques: list[CliqueReport] = field(default_factory=list)
    names: list[RemovedName] = field(default_factory=list)
    scanned: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)


def clique_outcome(preferred_name_removed: bool, labels_removed: int, labels_kept: int) -> str:
    """Return what the build does with a clique the filter touches.

    - ``hidden``: every label is a filtered one. The clique keeps its labels in the compendium and
      gets no synonym document (see SynonymFilter's docstring), whatever synonyms survive.
    - ``renamed``: its preferred name is filtered, and another label takes over.
    - ``names_removed``: it keeps its preferred name and loses other names.
    """
    if labels_removed > 0 and labels_kept == 0:
        return "hidden"
    if preferred_name_removed:
        return "renamed"
    return "names_removed"


def parquet_directory(build_dir) -> pathlib.Path:
    """Return where a build keeps its per-compendium Parquet exports (`filename=<Compendium>/`)."""
    return pathlib.Path(build_dir) / "duckdb" / "parquet"


def _stream(db, query):
    """Yield the rows of a query a batch at a time."""
    cursor = db.execute(query)
    while rows := cursor.fetchmany(FETCH_ROWS):
        yield from rows


def report_build(build_dir, synonym_filter: SynonymFilter, ancestors_of, db) -> FilterReport:
    """Report what synonym_filter removes from every compendium of a build it applies to.

    :param build_dir: A build directory: the one holding `duckdb/parquet/`.
    :param ancestors_of: Maps a Biolink type to its ancestor list, as NodeFactory.get_ancestors()
        does, since an entry's `only_for_types` is checked against a node's ancestors.
    :param db: An open DuckDB connection, used to read the Parquet files.
    :raises FileNotFoundError: if there are no synonym exports, or a compendium the filter applies
        to has no `Node` or `Edge` export beside its `Synonyms`.
    """
    parquet = parquet_directory(build_dir)
    synonym_files = sorted(parquet.glob("filename=*/Synonyms.parquet"))
    if not synonym_files:
        raise FileNotFoundError(f"No Synonyms.parquet under {parquet}/filename=*/: is {build_dir} a build directory?")

    report = FilterReport()
    for synonym_file in synonym_files:
        compendium = synonym_file.parent.name.removeprefix("filename=")
        types = [
            row[0]
            for row in db.execute(f"SELECT DISTINCT biolink_type FROM read_parquet({sql_str(synonym_file)})").fetchall()
        ]
        ancestors = {biolink_type: ancestors_of(biolink_type) for biolink_type in types}
        if not any(synonym_filter.applies_to(node_types) for node_types in ancestors.values()):
            report.skipped[compendium] = f"no filter entry applies to {', '.join(sorted(types))}"
            continue
        _report_compendium(report, compendium, synonym_file, synonym_filter, ancestors, ancestors_of, db)
        report.scanned.append(compendium)
    report.cliques.sort(key=lambda clique: (clique.compendium, clique.clique_leader))
    report.names.sort(key=lambda name: (name.compendium, name.clique_leader, name.name))
    return report


def _report_compendium(report, compendium, synonym_file, synonym_filter, ancestors, ancestors_of, db):
    """Add one compendium's touched cliques and removed names to report.

    ancestors holds the types found in the compendium's Synonyms export; a labelled clique can have a type
    with no synonym document at all (every clique of it nameless or hidden), so ancestors_of fills the rest.
    """
    directory = synonym_file.parent
    for needed in ("Node.parquet", "Edge.parquet"):
        if not (directory / needed).exists():
            raise FileNotFoundError(
                f"{directory / needed} is missing: the report needs each clique's labels to tell a renamed clique "
                f"from a hidden one. The build's DuckDB export writes it beside {synonym_file.name}."
            )
    synonyms = f"read_parquet({sql_str(synonym_file)})"
    labels = (
        f"(SELECT e.clique_leader, e.biolink_type, n.label FROM read_parquet({sql_str(directory / 'Edge.parquet')}) e "
        f"JOIN read_parquet({sql_str(directory / 'Node.parquet')}) n ON n.curie = e.curie WHERE n.label <> '')"
    )

    # (type, text) -> the term of the entry that removes it, or None. A name recurs across cliques
    # ("Mental Retardation" is in hundreds), so the regexes run once per distinct text.
    verdicts = {}

    def removing_entry(biolink_type, text):
        key = (biolink_type, text)
        if key not in verdicts:
            if biolink_type not in ancestors:
                ancestors[biolink_type] = ancestors_of(biolink_type)
            entry = synonym_filter.match(text, ancestors[biolink_type])
            verdicts[key] = entry.term if entry is not None and entry.action == "remove" else None
        return verdicts[key]

    removed_labels = defaultdict(set)  # clique leader -> its filtered labels
    removed_label_count = defaultdict(int)  # clique leader -> identifiers whose label is filtered
    entries = defaultdict(set)  # clique leader -> terms of the entries that matched
    leader_type = {}
    for leader, biolink_type, label in _stream(db, f"SELECT clique_leader, biolink_type, label FROM {labels}"):
        if term := removing_entry(biolink_type, label):
            removed_labels[leader].add(label)
            removed_label_count[leader] += 1
            entries[leader].add(term)
            leader_type[leader] = biolink_type
    removed_names = defaultdict(list)  # clique leader -> (name, term)
    for leader, biolink_type, name in _stream(db, f"SELECT clique_leader, biolink_type, label FROM {synonyms}"):
        if term := removing_entry(biolink_type, name):
            removed_names[leader].append((name, term))
            entries[leader].add(term)
            leader_type[leader] = biolink_type
    if not entries:
        return

    db.execute("CREATE OR REPLACE TEMP TABLE touched AS SELECT unnest($1::VARCHAR[]) AS clique_leader", [list(entries)])
    label_counts = dict(
        db.execute(
            f"SELECT clique_leader, count(*) FROM {labels} JOIN touched USING (clique_leader) GROUP BY 1"
        ).fetchall()
    )
    # A touched clique with labels and no row here has no synonym document in this build (no preferred
    # name, or a filter entry already hid it). It is reported all the same, with no preferred name.
    synonym_rows = {
        leader: (preferred_name, name_count)
        for leader, preferred_name, name_count in db.execute(
            f"SELECT clique_leader, any_value(preferred_name), count(*) FROM {synonyms} "
            f"JOIN touched USING (clique_leader) GROUP BY 1"
        ).fetchall()
    }
    db.execute("DROP TABLE touched")

    for leader, terms in entries.items():
        biolink_type = leader_type[leader]
        preferred_name, name_count = synonym_rows.get(leader, ("", 0))
        preferred_name = preferred_name or ""
        labels_removed = removed_label_count[leader]
        labels_kept = label_counts.get(leader, 0) - labels_removed
        names = removed_names[leader]
        report.cliques.append(
            CliqueReport(
                compendium=compendium,
                clique_leader=leader,
                biolink_type=biolink_type,
                preferred_name=preferred_name,
                outcome=clique_outcome(
                    bool(preferred_name) and removing_entry(biolink_type, preferred_name) is not None,
                    labels_removed,
                    labels_kept,
                ),
                entries=tuple(sorted(terms)),
                labels_removed=labels_removed,
                labels_kept=labels_kept,
                names_removed=len(names),
                names_kept=name_count - len(names),
            )
        )
        for name, term in names:
            report.names.append(RemovedName(compendium, leader, name, term, name in removed_labels[leader]))


def entry_summary(report: FilterReport, synonym_filter: SynonymFilter) -> list[dict]:
    """Return one row per filter entry: names removed, and cliques touched, renamed and hidden.

    A clique two entries touch counts under both, so the columns don't sum to the report's totals.
    Entries are in the file's order, including any that matched nothing.
    """
    names_removed = defaultdict(int)
    for name in report.names:
        names_removed[name.entry] += 1
    cliques = defaultdict(lambda: defaultdict(int))
    for clique in report.cliques:
        for term in clique.entries:
            cliques[term]["cliques"] += 1
            cliques[term][clique.outcome] += 1
    return [
        {
            "entry": entry.term,
            "reason": entry.reason,
            "names_removed": names_removed[entry.term],
            "cliques": cliques[entry.term]["cliques"],
            "renamed": cliques[entry.term]["renamed"],
            "hidden": cliques[entry.term]["hidden"],
        }
        for entry in synonym_filter.entries
    ]
